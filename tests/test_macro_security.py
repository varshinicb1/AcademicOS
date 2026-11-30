"""Security checks on the macro-scheduler, calendar-import and syllabus routes (the mandate's
security list): no route answers without a sign-in, a malformed body is refused rather than
crashing the server, another school's principal cannot reach this school's plan, locks or calendar
by naming their ids, a student or a teacher of another class cannot change what is not theirs, and
an error never carries a stack trace or a path. Built on the cover tests' synthetic school."""
from __future__ import annotations

import re

import pytest

from test_cover_routes import BASE, w  # noqa: F401 - `w` is a fixture
from test_route_inventory import API_ROUTES
from test_syllabus_routes import SYL, _book, _finish_chapter, _locked, _sign

PREFIXES = ("/api/v1/curriculum/macro", "/api/v1/curriculum/syllabus")
MACRO_AND_SYLLABUS = sorted((m, p) for m, p in API_ROUTES if p.startswith(PREFIXES))
WRITES = [(m, p) for m, p in MACRO_AND_SYLLABUS if m in ("POST", "PUT", "PATCH", "DELETE")]


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def test_the_inventory_has_routes_to_check():
    assert len(MACRO_AND_SYLLABUS) >= 15 and len(WRITES) >= 8


@pytest.mark.parametrize("method,path", MACRO_AND_SYLLABUS)
def test_no_route_answers_without_a_sign_in(w, method, path):
    r = w.c.request(method, _concrete(path), json={} if method != "GET" else None)
    assert r.status_code == 401, f"{method} {path} -> {r.status_code}"


@pytest.mark.parametrize("method,path", WRITES)
@pytest.mark.parametrize("body", [[], "text", 7, {"unexpectedField": True}])
def test_a_malformed_body_is_refused_not_a_crash(w, method, path, body):
    r = w.c.request(method, _concrete(path), json=body, headers=w.p)
    assert r.status_code < 500, f"{method} {path} with {body!r} -> {r.status_code} {r.text[:200]}"
    assert r.status_code != 200, f"{method} {path} accepted {body!r}"
    assert "Traceback" not in r.text and "site-packages" not in r.text and ".py" not in r.text


def test_an_oversized_or_out_of_range_value_is_refused(w):
    r = w.c.post(f"{BASE}/macro/calendar-import/read", json={"text": "15 Aug 2026 x\n" * 20_000}, headers=w.p)
    assert r.status_code == 422                                              # over the size limit
    long_label = "x" * 121
    r = w.c.post(f"{BASE}/macro/calendar-import/apply", headers=w.p,
                 json={"entries": [{"date": "2026-08-15", "label": long_label, "kind": "public"}]})
    assert r.status_code == 422
    r = w.c.post(f"{BASE}/macro/calendar-import/apply", headers=w.p, json={"entries": []})
    assert r.status_code == 422
    book, _, subs = _book(w)
    assert _sign(w, w.a10, subs[0][0], "finished").status_code == 422     # not a status
    assert _sign(w, w.a10, subs[0][0], op="x" * 500).status_code == 422   # an op id that long is not a tap


def test_another_schools_principal_cannot_reach_this_schools_plan_locks_or_calendar(w):
    book, chapters, subs = _book(w)
    _finish_chapter(w, w.a10, subs[0])
    lock, locked = _locked(w, book, [chapters[0]])
    year = {"academicYearId": w.year}
    attempts = [
        ("GET", f"{BASE}/macro/plan", {"bookId": book, "sectionId": w.a10, **year}, None),
        ("GET", f"{BASE}/macro/calendar-summary", year, None),
        ("GET", f"{BASE}/macro/settings", {"grade": 10, **year}, None),
        ("POST", f"{BASE}/macro/calendar-import/read", year, {"text": "15 Aug 2026 Independence Day"}),
        ("POST", f"{BASE}/macro/summative-blocks", year, {"label": "SA1", "start": "2026-09-21"}),
        ("POST", f"{SYL}/locks", year, {"label": "X", "bookId": book, "cutoffDate": "2026-07-01"}),
        ("GET", f"{SYL}/locks/{locked['id']}", None, None),
        ("POST", f"{SYL}/locks/{locked['id']}/unlock", None, {"reason": "to read it"}),
        ("PUT", f"{SYL}/progress", None, {"sectionId": w.a10, "subtopicId": subs[0][0], "status": "completed",
                                          "opId": "stranger-0001"}),
        ("POST", f"{SYL}/recalculate", None, {"bookId": book, "sectionId": w.a10}),
    ]
    for method, url, params, body in attempts:
        r = w.c.request(method, url, params=params, json=body, headers=w.p2)
        assert r.status_code in (403, 404), f"{method} {url} -> {r.status_code} {r.text[:160]}"
    kept = w.c.get(f"{SYL}/locks/{locked['id']}", headers=w.p).json()
    assert kept["status"] == "locked" and kept["sha256"] == locked["sha256"]       # untouched


def test_a_student_and_a_teacher_of_another_class_cannot_change_what_is_not_theirs(w):
    book, chapters, subs = _book(w)
    lock, locked = _locked(w, book, [chapters[0]])
    for who in (w.stu, w.t["bala"]):                                              # bala teaches Maths, not Science
        assert _sign(w, w.a10, subs[0][0], headers=who).status_code == 403
        assert w.c.post(f"{SYL}/recalculate", json={"bookId": book, "sectionId": w.a10}, headers=who).status_code == 403
        assert w.c.post(f"{SYL}/locks/{locked['id']}/unlock", json={"reason": "a reason"}, headers=who).status_code == 403
        assert w.c.post(f"{SYL}/locks", json={"label": "X", "bookId": book, "cutoffDate": "2026-07-01"},
                        headers=who).status_code == 403
        assert w.c.put(f"{BASE}/macro/settings", json={"grade": 10, "expectedVersion": 0, "config": {}},
                       headers=who).status_code in (403, 422)
    kept = w.c.get(f"{SYL}/locks/{locked['id']}", headers=w.p).json()
    assert kept["status"] == "locked"
    got = w.c.get(f"{SYL}/progress", params={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"]).json()
    assert got["completedSubtopics"] == 0


def test_a_student_never_receives_a_draft_scope_or_another_section(w):
    book, chapters, subs = _book(w)
    draft = w.c.post(f"{SYL}/locks", json={"label": "Draft", "bookId": book, "cutoffDate": "2026-07-01",
                                           "chapterIds": [chapters[0]]}, headers=w.p).json()
    body = w.c.get(f"{SYL}/class-tracker", headers=w.stu).json()
    assert body["lockedScopes"] == [] and draft["id"] not in str(body)
    assert w.c.get(f"{SYL}/locks/{draft['id']}", headers=w.stu).status_code == 403
    named = w.c.get(f"{SYL}/class-tracker", params={"sectionId": w.a10}, headers=w.stu)
    assert named.status_code == 200 and named.json()["sectionId"] == w.b10      # naming another section changes nothing


def test_two_taps_at_once_change_a_subtopic_once(w):
    """Concurrent completion updates (the mandate's list): the same tap sent twice at once is recorded
    once, and two different taps that both started from the same version cannot both win."""
    from concurrent.futures import ThreadPoolExecutor
    book, _, subs = _book(w)
    sub = subs[0][0]

    def tap(op, expected=None):
        extra = {} if expected is None else {"expectedVersion": expected}
        return _sign(w, w.a10, sub, "completed", op=op, **extra)

    with ThreadPoolExecutor(max_workers=6) as pool:
        same = list(pool.map(lambda _: tap("one-tap-0001"), range(6)))
    assert {r.status_code for r in same} == {200}
    assert sum(1 for r in same if r.json()["applied"]) == 1                        # recorded once
    with ThreadPoolExecutor(max_workers=2) as pool:
        racing = list(pool.map(lambda op: _sign(w, w.a10, sub, "partial", op=op, expectedVersion=1),
                               ["race-a-0001", "race-b-0001"]))
    assert sorted(r.status_code for r in racing) == [200, 409]                      # one wins; the other reloads
    got = w.c.get(f"{SYL}/progress", params={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"]).json()
    row = next(r for r in got["subtopics"] if r["subtopicId"] == sub)
    assert row["version"] == 2
