"""NET-1: usage across a network of schools, for an owner account. Counts only; small schools hidden; the
time saved is an estimate with its assumptions beside it."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from _auth_helpers import register_invited
from test_owner_multi_campus import _auth, w  # noqa: F401 - `w` is a fixture

from academicos.operations import network_usage as nu


def _evidence(sid, kind, n, when):
    from academicos.operations.routes import store
    for i in range(n):
        store()._exec(
            "INSERT INTO learning_evidence (student_id, source_kind, source_id, subject, grade, chapter_id, topic_id,"
            " question_id, outcome, occurred_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (sid, kind, f"{kind}:{sid}", "Science", 10, "light", None, f"q{i}", 1.0, when))
    store()._commit()


def test_usage_is_counts_only_with_small_schools_hidden_and_an_estimate_labelled(w):
    now = datetime.now(timezone.utc)
    recent, old = now.isoformat(), (now - timedelta(days=80)).isoformat()
    a = w.school("A")["id"]
    kids = [register_invited(w.c, a, f"kid{i}-{w.tag}@example.com", name=f"Kid{i}-{w.tag}", role="student")
            for i in range(6)]
    for k in kids[:5]:
        _evidence(k["user"]["id"], "practice", 3, recent)
    _evidence(kids[5]["user"]["id"], "practice", 4, old)     # outside the 30 days
    r = w.c.get("/api/v1/owner/usage", headers=w.oh)
    assert r.status_code == 200, r.text
    out = r.json()
    rows = {s["schoolId"]: s for s in out["schools"]}
    assert set(rows) == {a, w.school("B")["id"]} and out["days"] == 30
    f = rows[a]["figures"]
    assert rows[a]["suppressed"] is False and f["students"] == 6 and f["activeStudents"] == 5
    assert f["questionsAnswered"] == 15
    assert f["teacherMinutesSavedEstimated"] == round(15 * nu.SECONDS_PER_PRACTICE_ANSWER / 60) == 5
    assert rows[w.school("B")["id"]]["suppressed"] is True and rows[w.school("B")["id"]]["figures"] is None
    assert out["total"]["questionsAnswered"] == 15
    assert "estimate" in out["assumptions"]["note"] and out["assumptions"]["secondsPerPracticeAnswer"] == 20
    assert not any(n in r.text for n in (f"Kid0-{w.tag}", f"kid0-{w.tag}", kids[0]["user"]["id"]))
    assert w.c.get("/api/v1/owner/usage?days=90", headers=w.oh).json()["total"]["questionsAnswered"] == 19


def test_an_unlinked_school_is_never_shown(w):
    c = w.school("C")["id"]
    k = register_invited(w.c, c, f"solo-{w.tag}@example.com", name=f"Solo-{w.tag}", role="student")
    _evidence(k["user"]["id"], "practice", 7, datetime.now(timezone.utc).isoformat())
    out = w.c.get("/api/v1/owner/usage", headers=w.oh).json()
    assert all(s["schoolId"] != c for s in out["schools"]), "C is not linked to this owner"


def test_only_an_owner_reads_it_and_the_window_is_bounded(w):
    assert w.c.get("/api/v1/owner/usage", headers=w.school("A")["principal"]).status_code == 403
    assert w.c.get("/api/v1/owner/usage").status_code in (401, 403)
    for bad in ("0", "400", "x"):
        assert w.c.get(f"/api/v1/owner/usage?days={bad}", headers=w.oh).status_code == 422


def test_tutor_doubts_are_counted_without_their_text(w):
    from academicos.operations.routes import store
    now = datetime.now(timezone.utc).isoformat()
    a = w.school("A")["id"]
    kids = [register_invited(w.c, a, f"td{i}-{w.tag}@example.com", name=f"Td{i}-{w.tag}", role="student")
            for i in range(5)]
    for k in kids:
        _evidence(k["user"]["id"], "practice", 1, now)
    for i, outcome in enumerate(["answered", "answered", "declined"]):
        store()._exec(
            "INSERT INTO tutor_exchanges (id, school_id, student_id, section_id, subject, grade, question, answer,"
            " outcome, mode, sources_json, flagged, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"tx{i}-{w.tag}", a, kids[i]["user"]["id"], "s", "Science", 10, "SECRET QUESTION TEXT", "ans", outcome,
             "bank", "[]", 0, now))
    store()._commit()
    r = w.c.get("/api/v1/owner/usage", headers=w.oh)
    f = {s["schoolId"]: s for s in r.json()["schools"]}[a]["figures"]
    assert (f["doubtsAsked"], f["doubtsAnswered"], f["doubtsDeclined"]) == (3, 2, 1)
    assert r.json()["total"]["doubtsAsked"] == 3
    assert "SECRET QUESTION TEXT" not in r.text
