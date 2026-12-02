"""The school's 20-step demo (docs/plans/macro-scheduler/demo.md, steps 5-20) as one test on the
real API and stores: the principal's settings, the teacher's sign-off, a published exam scope, the
student's and parent's views, then a holiday arrives and the plan is laid again. Built on the cover
tests' synthetic school; nothing here is real school data. (MS-1 .. MS-18)"""
from __future__ import annotations

from test_cover_routes import BASE, w  # noqa: F401 - `w` is a fixture
from test_macro_plan_routes import MACRO, _save
from test_parent_notices import _items, _parent
from test_syllabus_routes import SYL, _book, _finish_chapter, _sign


def test_the_demo_from_settings_to_a_holiday_that_changes_nothing_published(w):
    book, chapters, subs = _book(w)
    sid, mum = _parent(w)
    mum_h = {"Authorization": f"Bearer {mum['token']}"}

    # Phase 1: the principal sets the year up (steps 5-10)
    assert _save(w).status_code == 200
    summary = w.c.get(f"{MACRO}/calendar-summary", params={"grade": 10}, headers=w.p).json()
    assert summary["teachingDays"] > 0 and len(summary["months"]) == 12
    blocks = w.c.post(f"{MACRO}/summative-blocks", json={"label": "SA1", "start": "2026-09-21", "grades": [10],
                                                         "apply": True}, headers=w.p)
    assert blocks.status_code == 200 and blocks.json()["applied"] is True
    plan = w.c.get(f"{MACRO}/plan", params={"bookId": book, "sectionId": w.a10}, headers=w.p).json()
    assert plan["bufferPeriods"] > 0 and plan["teachingPeriods"] + plan["bufferPeriods"] == plan["periods"]
    assert plan["months"][0]["lessons"][0]["name"] == "Chapter 1"

    # Phase 2: the teacher signs off, the notice goes out once (steps 11-14)
    _finish_chapter(w, w.a10, subs[0])
    _finish_chapter(w, w.b10, subs[0])
    assert len(_items(w, w.stu, "chapter_completed")) == 1
    progress = w.c.get(f"{SYL}/progress", params={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"]).json()
    assert progress["completedSubtopics"] == 3 and progress["chapters"][0]["status"] == "completed"
    pace = w.c.get(f"{MACRO}/plan", params={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"]).json()["pace"]
    assert pace["status"] in ("on_track", "using_buffer", "behind")

    # The exam scope: only what every section finished, then locked and published (steps 15-16)
    draft = w.c.post(f"{SYL}/locks", json={"label": "PA1", "bookId": book, "cutoffDate": "2026-07-01"},
                     headers=w.p).json()
    assert draft["chapterIds"] == [chapters[0]]
    locked = w.c.post(f"{SYL}/locks/{draft['id']}/lock", headers=w.p).json()
    assert locked["status"] == "locked" and len(locked["sha256"]) == 64

    # Phase 3: the student and the parent see the same class syllabus, and the locked scope (steps 19-20 of the plan)
    mine = w.c.get(f"{SYL}/class-tracker", headers=w.stu).json()
    kids = w.c.get(f"{SYL}/class-tracker", params={"studentId": sid}, headers=mum_h).json()
    for view in (mine, kids):
        assert [c["status"] for c in view["books"][0]["chapters"]] == ["completed", "not_started"]
        assert [l["label"] for l in view["lockedScopes"]] == ["PA1"]
    assert len(_items(w, w.stu, "exam_syllabus_published")) == 1

    # A holiday arrives; the plan is laid again (the mandate's step 20)
    closure = w.c.post(f"{BASE}/academic-years/{w.year}/closures",
                       json={"date": "2026-06-02", "reason": "heavy rain"}, headers=w.p)
    assert closure.status_code == 200 and closure.json()["holidayAdded"] is True
    again = w.c.post(f"{SYL}/recalculate", json={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"])
    assert again.status_code == 200, again.text

    planned = [l for l in w.store.scheduled_lessons_for_book(w.year, book, w.a10) if l.status == "planned"]
    assert all(l.date != "2026-06-02" for l in planned), "nothing is taught on the new holiday"
    assert not ({l.subtopic_id for l in planned} & set(subs[0])), "signed-off work is not planned again"
    after = w.c.get(f"{SYL}/progress", params={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"]).json()
    assert after["completedSubtopics"] == 3                                  # nothing completed was lost
    kept = w.c.get(f"{SYL}/locks/{locked['id']}", headers=w.t["ana"]).json()
    assert kept["status"] == "locked" and kept["sha256"] == locked["sha256"] and kept["chapterIds"] == [chapters[0]]
    assert [l["label"] for l in w.c.get(f"{SYL}/class-tracker", headers=w.stu).json()["lockedScopes"]] == ["PA1"]
    assert len(_items(w, w.stu, "exam_syllabus_published")) == 1             # and no second notice


def test_a_real_paper_and_answer_key_come_from_the_lock_not_from_a_stub(w, monkeypatch):
    """Step 15: the exam scope is locked, then the REAL paper planner builds a paper and an answer key
    from it. The bank is a fixture with questions in both chapters; only the locked chapter may print,
    every printed question carries a verified key, and a lock the bank cannot fill is refused, not
    narrowed. (MS-10; the stubbed route tests prove the scope reaches the planner, this proves what
    comes out.)"""
    from academicos.assessment import pool as pool_mod
    from test_paper_templates import _fixture_pool, _record
    from test_syllabus_routes import GEN, PRESET10, _locked

    ch1, ch2 = "chemical-reactions-equations", "acids-bases-salts"
    bank = ([_record(f"in1_{i}", 1, ch1) for i in range(12)] + [_record(f"in3_{i}", 3, ch1) for i in range(8)]
            + [_record(f"out1_{i}", 1, ch2) for i in range(12)] + [_record(f"out3_{i}", 3, ch2) for i in range(8)])
    monkeypatch.setitem(pool_mod._CACHE, ("Science", "X"), _fixture_pool(bank))
    book, chapters, subs = _book(w)
    _finish_chapter(w, w.a10, subs[0])
    _finish_chapter(w, w.b10, subs[0])
    _, locked = _locked(w, book, [chapters[0]])

    r = w.c.post(GEN, json={"templateId": PRESET10, "syllabusLockId": locked["id"]}, headers=w.t["ana"])
    assert r.status_code == 200, r.text
    paper = r.json()["paper"]
    printed = [q["questionId"] for s in paper["sections"] for q in s["questions"]]
    assert printed and all(i.startswith("in") for i in printed), f"a question from outside the lock printed: {printed}"
    key = paper["sets"][0]["answerKey"] if paper.get("sets") else paper["answerKey"]
    assert len(key) == len(printed) and all(str(v).strip() for v in key.values())
    assert sum(s["totalMarks"] for s in paper["sections"]) == paper["metadata"]["totalMarks"] > 0

    # A lock over the chapter the bank has too few questions for is refused (409/400), never narrowed to fit.
    monkeypatch.setitem(pool_mod._CACHE, ("Science", "X"), _fixture_pool(bank[:3]))
    thin = w.c.post(GEN, json={"templateId": PRESET10, "syllabusLockId": locked["id"]}, headers=w.t["ana"])
    assert thin.status_code in (400, 409), thin.text


def test_the_demo_steps_the_first_test_took_from_fixtures_sign_in_calendar_buffer_and_the_principals_view(w):
    """Steps 1, 2, 13 and 18 of the 20-step demo, which the test above does not run: the principal
    signs in with a password (not a fixture token), reads the calendar text and applies the reviewed
    entries, the buffer figures move when work is signed off, and the principal's overview shows the
    coverage, pace and capacity of every class. Synthetic school; nothing real. (MS-1, MS-12, MS-14)"""
    from test_calendar_import import READ, APPLY
    book, chapters, subs = _book(w)

    # Step 1: a real sign-in with the password, not the token the fixture was handed
    login = w.c.post("/api/v1/auth/login", json={"email": "p1@example.com", "password": "correct horse battery"})
    assert login.status_code == 200, login.text
    me = {"Authorization": f"Bearer {login.json()['token']}"}
    assert w.c.get(f"{MACRO}/settings", headers=me).status_code == 200
    assert w.c.post("/api/v1/auth/login", json={"email": "p1@example.com", "password": "wrong"}).status_code in (400, 401)
    assert w.c.get(f"{MACRO}/settings").status_code == 401

    # Step 2: the calendar is read into entries, reviewed, and only the ready ones are applied
    text = "Independence Day 15 Aug 2026\n2026-10-19 to 2026-10-23 Diwali break\nAnnual Day 12 Dec\n"
    read = w.c.post(READ, json={"text": text}, headers=me)
    assert read.status_code == 200, read.text
    ready = [p for p in read.json()["proposals"] if p["include"] and not p["issues"]]
    assert {p["label"] for p in ready} >= {"Independence Day", "Diwali break"}
    entries = [{"date": p["date"], "endDate": p.get("endDate"), "label": p["label"], "kind": p["kind"]} for p in ready]
    applied = w.c.post(APPLY, json={"entries": entries}, headers=me)
    assert applied.status_code == 200 and applied.json()["added"] == len(entries)
    holiday_labels = {h.label for h in w.store.holidays_for_calendar(w.store.get_calendar_for_year(w.year).id)}
    assert {"Independence Day", "Diwali break"} <= holiday_labels

    # Step 13: signing work off moves the plan's done-periods, and the principal sees it
    assert _save(w).status_code == 200
    def done_periods():
        return w.c.get(f"{MACRO}/plan", params={"bookId": book, "sectionId": w.a10}, headers=me).json()["pace"]["donePeriods"]
    before = done_periods()
    _finish_chapter(w, w.a10, subs[0])
    assert done_periods() > before

    # Step 18: the principal's one page
    ov = w.c.get(f"{SYL}/coverage-overview", headers=me)
    assert ov.status_code == 200, ov.text
    rows = {(r["sectionId"], r["bookId"]): r for r in ov.json()["rows"]}
    a, b = rows[(w.a10, book)], rows[(w.b10, book)]
    assert a["percent"] == 50 and b["percent"] == 0
    assert a["pace"] in ("on_track", "using_buffer", "behind") and "bufferRemaining" in a
    assert {"behind", "usingBuffer", "capacityAlerts"} <= set(ov.json())
