"""PAR-1: a parent's monthly progress message. Off unless switched on; one per child per month;
nothing for a child with no marked work; by SMS only with the parent's consent."""
from __future__ import annotations

from datetime import date

from test_cover_routes import w  # noqa: F401 - `w` is a fixture
from test_automations import _run
from test_parent_notices import _h, _items, _parent
from test_parent_reminders import _at, _sms_rows, _wants_sms

from academicos.operations import parent_summary as ps


def _evidence(sid, when, subject, outcome, n=1, chapter="light"):
    from academicos.operations.routes import store
    for i in range(n):
        store()._exec(
            "INSERT INTO learning_evidence (student_id, source_kind, source_id, subject, grade, chapter_id, topic_id,"
            " question_id, outcome, occurred_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (sid, "practice", f"practice:{when}{i}", subject, 10, chapter, None, f"q{i}", outcome, when))
    store()._commit()


def test_previous_month_and_the_facts():
    assert ps.previous_month(date(2026, 1, 2)) == ("2025-12", date(2025, 12, 1), date(2025, 12, 31))
    rows = [{"occurred_at": "2026-11-10T05:00:00+00:00", "subject": "Science", "outcome": 1.0},
            {"occurred_at": "2026-11-11T05:00:00+00:00", "subject": "Science", "outcome": 0.5},
            {"occurred_at": "2026-11-12T05:00:00+00:00", "subject": "Science", "outcome": 1.0},
            {"occurred_at": "2026-11-12T05:00:00+00:00", "subject": "Maths", "outcome": 0.0},
            {"occurred_at": "2026-10-31T05:00:00+00:00", "subject": "Maths", "outcome": 1.0},
            {"occurred_at": "2026-11-30T19:00:00+00:00", "subject": "Maths", "outcome": 1.0}]  # 1 Dec in IST
    facts = ps.summarize(rows, [{"chapter_name": "Light", "subject": "Science"}], date(2026, 11, 1), date(2026, 11, 30))
    assert facts["count"] == 4 and facts["pct"] == 63 and facts["strongest"] == "Science"
    assert facts["revise"] == "Light (Science)" and facts["subjects"] == ["Maths", "Science"]
    assert "4 questions answered, 63% right" in ps.words(facts, "en") and "प्रश्न हल किए" in ps.words(facts, "hi")
    assert ps.summarize(rows, [], date(2026, 9, 1), date(2026, 9, 30)) is None


def test_it_is_off_unless_switched_on(w, monkeypatch):
    sid, parent = _parent(w)
    _evidence(sid, "2026-11-10T05:00:00+00:00", "Science", 1.0, n=3)
    monkeypatch.delenv("ACOS_PARENT_MONTHLY_SUMMARY", raising=False)
    _run(_at("2026-12-01", 10, 30))
    assert _items(w, _h(parent), "child_monthly_summary") == []


def test_a_parent_gets_one_summary_a_month_and_may_get_it_by_sms(w, monkeypatch):
    monkeypatch.setenv("ACOS_PARENT_MONTHLY_SUMMARY", "1")
    sid, parent = _parent(w)
    _wants_sms(parent["user"]["id"])
    _evidence(sid, "2026-11-10T05:00:00+00:00", "Science", 1.0, n=3)
    _evidence(sid, "2026-11-20T05:00:00+00:00", "Science", 0.0, n=1)
    assert _run(_at("2026-12-01", 10, 30))["parent_monthly_summary"] >= 1
    [m] = _items(w, _h(parent), "child_monthly_summary")
    assert m["title"] == "Asha: progress for 2026-11" and "4 questions answered, 75% right" in m["body"]
    assert {"channel": "sms", "kind": "child_monthly_summary"} in _sms_rows(parent["user"]["id"])
    _run(_at("2026-12-02", 10, 30))
    assert len(_items(w, _h(parent), "child_monthly_summary")) == 1, "once a month"
    assert _items(w, w.stu, "child_monthly_summary") == [], "the student's own inbox is not the parent's copy"


def test_a_child_with_no_marked_work_is_not_reported_on(w, monkeypatch):
    monkeypatch.setenv("ACOS_PARENT_MONTHLY_SUMMARY", "1")
    sid, parent = _parent(w)
    _evidence(sid, "2026-10-10T05:00:00+00:00", "Science", 1.0, n=3)   # October only
    _run(_at("2026-12-01", 10, 30))
    assert _items(w, _h(parent), "child_monthly_summary") == []


def test_only_the_first_days_of_the_month(w, monkeypatch):
    monkeypatch.setenv("ACOS_PARENT_MONTHLY_SUMMARY", "1")
    sid, parent = _parent(w)
    _evidence(sid, "2026-11-10T05:00:00+00:00", "Science", 1.0, n=3)
    _run(_at("2026-12-15", 10, 30))
    assert _items(w, _h(parent), "child_monthly_summary") == []


def test_it_may_go_by_message():
    from academicos.operations.messaging import MESSAGE_KINDS
    assert "child_monthly_summary" in MESSAGE_KINDS
