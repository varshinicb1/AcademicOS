"""SA-4 revision plan: dated sittings to an exam from a student's own progress."""
from __future__ import annotations

from datetime import date

import pytest

from academicos.operations.revision_plan import build_plan

TODAY = date(2026, 12, 3)         # a Thursday


def _subjects(*pairs):
    return [{"subject": "Mathematics", "grade": 10, "chapters": [
        {"chapter_id": f"m/{i}", "chapter_name": f"Chapter {i}", "status": st, "mastery": m}
        for i, (st, m) in enumerate(pairs)]}]


MIX = _subjects(("needs_work", 0.3), ("developing", 0.7), ("mastered", 0.9), ("not_started", None), ("early", 0.5))


def test_weak_chapters_come_first_and_come_back():
    p = build_plan(MIX, today=TODAY, exam_date=date(2027, 1, 5))
    first = p["days"][0]["sessions"]
    assert first[0]["chapterId"] == "m/0" and first[0]["kind"] == "first"      # needs_work leads
    kinds = [(s["chapterId"], s["kind"]) for d in p["days"] for s in d["sessions"]]
    assert kinds.count(("m/0", "revisit")) == 2          # needs_work: two revisits
    assert kinds.count(("m/2", "first")) == 0            # mastered: no full sitting
    assert ("m/2", "final") in kinds                     # but one quick look at the end
    assert p["leftOut"] == 0


def test_no_sunday_and_never_over_the_daily_budget():
    p = build_plan(MIX, today=TODAY, exam_date=date(2027, 1, 5), minutes_per_day=60)
    for d in p["days"]:
        assert date.fromisoformat(d["date"]).weekday() != 6
        assert d["minutes"] <= 60
        assert d["minutes"] == sum(s["minutes"] for s in d["sessions"])
        assert date.fromisoformat(d["date"]) < date(2027, 1, 5)


def test_a_chapter_appears_once_per_day_and_final_days_are_last():
    p = build_plan(MIX, today=TODAY, exam_date=date(2027, 1, 5))
    for d in p["days"]:
        ids = [s["chapterId"] for s in d["sessions"]]
        assert len(ids) == len(set(ids))
    finals = [d["date"] for d in p["days"] if any(s["kind"] == "final" for s in d["sessions"])]
    others = [d["date"] for d in p["days"] if any(s["kind"] != "final" for s in d["sessions"])]
    assert min(finals) > min(others)


def test_too_little_time_is_reported_not_hidden():
    many = _subjects(*[("needs_work", 0.2)] * 30)
    p = build_plan(many, today=TODAY, exam_date=date(2026, 12, 8), minutes_per_day=30)
    assert p["leftOut"] > 0 and "did not fit" in p["note"]


def test_no_progress_gives_an_empty_plan_with_a_reason():
    p = build_plan([], today=TODAY, exam_date=date(2027, 1, 5))
    assert p["days"] == [] and "practice" in p["note"]


@pytest.mark.parametrize("kw", [
    {"exam_date": TODAY}, {"exam_date": date(2028, 1, 1)},
    {"exam_date": date(2027, 1, 5), "minutes_per_day": 5},
    {"exam_date": date(2027, 1, 5), "days_per_week": 3},
])
def test_bad_inputs_are_refused(kw):
    with pytest.raises(ValueError):
        build_plan(MIX, today=TODAY, **kw)


def test_the_route_serves_a_student_only(monkeypatch):
    from fastapi import HTTPException
    from types import SimpleNamespace
    from academicos.operations import learning_routes as lr
    with pytest.raises(HTTPException) as e:
        lr.my_revision_plan(exam_date=date(2027, 1, 5), minutes_per_day=90, days_per_week=6,
                            current=SimpleNamespace(role="teacher", id="t1"))
    assert e.value.status_code == 403
    prog = lr.LearningProgressResponse(student_id="s1", as_of="2026-12-03T00:00:00+00:00", subjects=[
        lr.SubjectProgress(subject="Mathematics", grade=10, evidence_count=3, status="needs_work", chapters=[
            lr.ChapterProgress(chapter_id="m/0", chapter_name="Circles", evidence_count=3, status="needs_work",
                               mastery=0.3, topics=[])])], revise_next=[], weekly=[], sources={})
    monkeypatch.setattr(lr, "progress_for", lambda sid: prog)
    out = lr.my_revision_plan(exam_date=date(2027, 1, 5), minutes_per_day=90, days_per_week=6,
                              current=SimpleNamespace(role="student", id="s1"))
    assert out.sessions >= 2 and out.days[0].sessions[0].chapter_name == "Circles"
    with pytest.raises(HTTPException) as e:
        lr.my_revision_plan(exam_date=date(2020, 1, 1), minutes_per_day=90, days_per_week=6,
                            current=SimpleNamespace(role="student", id="s1"))
    assert e.value.status_code == 422
