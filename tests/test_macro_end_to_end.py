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
