"""curriculum/macro_plan.py: the macro-scheduler's pure rules (MS-2 .. MS-8, MS-14).

Synthetic inputs only. The principal's real allocations are not known yet
(docs/plans/macro-scheduler/open-questions.md), so the 17-row matrix below is
a shape test, not the school's numbers."""
from __future__ import annotations

import sys
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from academicos.curriculum import macro_plan as mp  # noqa: E402

F = Fraction
NORMS = mp.Norms(working_days_per_week=5, periods_per_day=10, period_minutes=40)


def _load(key, ppw, **kw):
    return mp.SubjectLoad(key=key, name=key.upper(), periods_per_week=mp.as_load(ppw), **kw)


def _days(start: str, n: int, skip: set[str] = frozenset(), weekdays=(0, 1, 2, 3, 4)) -> list[date]:
    out, d = [], date.fromisoformat(start)
    while len(out) < n:
        if d.weekday() in weekdays and d.isoformat() not in skip:
            out.append(d)
        d += timedelta(days=1)
    return out


# ----------------------------------------------------------- loads and norms

@pytest.mark.parametrize("raw,want", [(3, F(3)), ("0.5", F(1, 2)), ("1/2", F(1, 2)), ("1.5", F(3, 2)),
                                      (0.25, F(1, 4)), ("0", F(0))])
def test_as_load_reads_what_a_principal_types(raw, want):
    assert mp.as_load(raw) == want


@pytest.mark.parametrize("raw", ["-1", "0.33", "abc", "1/5"])
def test_as_load_refuses_loads_that_never_come_round(raw):
    with pytest.raises(ValueError):
        mp.as_load(raw)


@pytest.mark.parametrize("days,periods,minutes,code", [(0, 8, 40, "days_per_week"), (7, 8, 40, "days_per_week"),
                                                       (5, 0, 40, "periods_per_day"), (5, 23, 40, "periods_per_day"),
                                                       (5, 8, 50, "period_minutes")])
def test_norms_outside_the_school_ranges_are_errors(days, periods, minutes, code):
    issues = mp.validate_norms(mp.Norms(days, periods, minutes))
    assert [i.code for i in issues] == [code]


@pytest.mark.parametrize("days,periods", [(1, 1), (6, 22), (4, 8), (5, 10), (6, 8)])
def test_norms_inside_the_ranges_are_accepted(days, periods):
    for minutes in mp.PERIOD_MINUTES:
        assert mp.validate_norms(mp.Norms(days, periods, minutes)) == []


def _seventeen():
    """17 rows adding up to 50, two alternating pairs at 0.5 each (the plan's
    FL/RA and GK/ME shape). Synthetic numbers."""
    rows = [_load("english", 5, daily_cap=1), _load("maths", 8, daily_cap=2), _load("evs", 5),
            _load("hindi", 6), _load("kannada", 5), _load("computer", 3), _load("art", 2),
            _load("music", 2), _load("dance", 2), _load("pe", 4), _load("library", 2),
            _load("value_ed", 2), _load("yoga", 2),
            _load("fl", "0.5", share_group="fl_ra"), _load("ra", "0.5", share_group="fl_ra"),
            _load("gk", "0.5", share_group="gk_me"), _load("me", "0.5", share_group="gk_me")]
    assert len(rows) == 17
    return rows


def test_a_17_row_matrix_that_fills_the_week_has_no_issue():
    rows = _seventeen()
    assert sum(r.periods_per_week for r in rows) == 50
    issues = mp.validate_workload(NORMS, rows)
    assert issues == []
    slots = mp.weekly_slots(rows)
    assert slots["group:fl_ra"] == 1 and slots["group:gk_me"] == 1 and sum(slots.values()) == 50


def test_more_periods_than_the_week_has_is_an_error_naming_the_excess():
    rows = _seventeen() + [_load("extra", 3)]
    errs = [i for i in mp.validate_workload(NORMS, rows) if i.level == "error"]
    assert [e.code for e in errs] == ["over_capacity"]
    assert "remove 3" in errs[0].message


def test_spare_periods_are_a_warning_not_an_error():
    issues = mp.validate_workload(NORMS, _seventeen()[1:])
    assert [(i.level, i.code) for i in issues] == [("warning", "under_capacity")]


def test_a_half_period_without_a_partner_is_refused():
    issues = mp.validate_workload(NORMS, [_load("fl", "0.5")])
    assert "fraction_needs_partner" in {i.code for i in issues}


def test_an_alternating_group_that_is_not_whole_is_refused():
    rows = [_load("fl", "0.5", share_group="g"), _load("ra", "0.25", share_group="g")]
    assert "group_not_whole" in {i.code for i in mp.validate_workload(NORMS, rows)}


def test_a_daily_cap_too_low_for_the_weekly_load_says_what_to_raise_it_to():
    issues = mp.validate_workload(NORMS, [_load("maths", 8, daily_cap=1)])
    bad = [i for i in issues if i.code == "daily_cap_infeasible"]
    assert bad and "raise the daily limit to 2" in bad[0].message


def test_a_daily_cap_above_the_day_is_refused():
    issues = mp.validate_workload(mp.Norms(5, 6, 40), [_load("maths", 6, daily_cap=7)])
    assert "daily_cap" in {i.code for i in issues}


def test_duplicate_rows_are_refused():
    assert "duplicate" in {i.code for i in mp.validate_workload(NORMS, [_load("a", 1), _load("a", 1)])}


def test_the_50_period_week_is_a_default_not_a_constant():
    six_day = mp.Norms(6, 8, 35)
    assert six_day.weekly_periods == 48
    issues = mp.validate_workload(six_day, _seventeen())
    assert [i.code for i in issues if i.level == "error"] == ["over_capacity"]


# ----------------------------------------------------------- alternation (MS-3)

def test_two_half_period_subjects_alternate_and_neither_loses_a_period():
    slots = _days("2026-04-06", 20, weekdays=(0,))           # one shared period every Monday
    got = mp.share_slots(slots, [("fl", F(1, 2)), ("ra", F(1, 2))])
    assert got["fl"] == list(range(0, 20, 2)) and got["ra"] == list(range(1, 20, 2))


def test_occurrence_alternation_carries_across_a_holiday_week():
    mondays = _days("2026-04-06", 21, weekdays=(0,))
    holiday = mondays[3]
    slots = [d for d in mondays if d != holiday]
    got = mp.share_slots(slots, [("fl", F(1, 2)), ("ra", F(1, 2))])
    assert len(got["fl"]) == 10 and len(got["ra"]) == 10      # 20 periods, 10 each, none lost
    assert sorted(got["fl"] + got["ra"]) == list(range(20))   # none duplicated


def test_calendar_week_alternation_loses_the_turn_of_a_week_with_no_period():
    mondays = _days("2026-04-06", 4, weekdays=(0,))
    slots = [mondays[0], mondays[2], mondays[3]]               # week 2 is a holiday
    got = mp.share_slots(slots, [("fl", F(1, 2)), ("ra", F(1, 2))], rule=mp.CALENDAR_WEEK,
                         anchor=mondays[0])
    # week 0 fl, week 1 ra (lost), week 2 fl, week 3 ra
    assert got == {"fl": [0, 1], "ra": [2]}


def test_alternation_with_unequal_loads_stays_within_one_of_its_share():
    slots = _days("2026-04-06", 40)
    got = mp.share_slots(slots, [("a", F(1)), ("b", F(1, 2)), ("c", F(1, 2))])
    assert (len(got["a"]), len(got["b"]), len(got["c"])) == (20, 10, 10)
    for n in range(1, 41):
        seen_a = sum(1 for i in got["a"] if i < n)
        assert abs(seen_a - n / 2) <= 1


def test_a_mid_year_start_alternates_from_its_own_first_period():
    slots = _days("2026-10-05", 6, weekdays=(0,))
    assert mp.share_slots(slots, [("fl", F(1, 2)), ("ra", F(1, 2))])["fl"] == [0, 2, 4]


def test_an_anchor_after_the_first_period_is_refused():
    slots = _days("2026-04-06", 3, weekdays=(0,))
    with pytest.raises(ValueError):
        mp.share_slots(slots, [("a", F(1, 2)), ("b", F(1, 2))], rule=mp.CALENDAR_WEEK,
                       anchor=date(2026, 5, 1))


# ----------------------------------------------------------- buffers (MS-5)

def test_five_teaching_then_one_buffer():
    slots = _days("2026-04-01", 18)
    kinds = [p.kind for p in mp.classify_slots(slots, mp.BufferPolicy(5, 1), {})]
    assert kinds == (["teach"] * 5 + ["buffer"]) * 3


def test_the_buffer_counter_runs_across_a_four_day_week_and_a_vacation():
    # A 4-day holiday week, then a vacation, then June: the counter never resets.
    skip = {"2026-04-14", "2026-04-15", "2026-04-16", "2026-04-17"}
    april = _days("2026-04-01", 13, skip=skip)
    june = _days("2026-06-01", 11)
    plan = mp.classify_slots(april + june, mp.BufferPolicy(5, 1), {})
    buffers = [p.index for p in plan if p.kind == "buffer"]
    assert buffers == [5, 11, 17, 23]
    assert plan[17].on.month == 6          # the third buffer falls in June, counted on from April


def test_reserved_periods_do_not_advance_the_buffer_counter():
    slots = _days("2026-04-01", 8)
    plan = mp.classify_slots(slots, mp.BufferPolicy(5, 1), {2: ("pa_exam", "PA1")})
    assert [p.kind for p in plan] == ["teach", "teach", "pa_exam", "teach", "teach", "teach", "buffer", "teach"]


def test_no_buffer_policy_is_all_teaching():
    assert {p.kind for p in mp.classify_slots(_days("2026-04-01", 9), None, {})} == {"teach"}


def test_a_buffer_rule_must_teach_something():
    with pytest.raises(ValueError):
        mp.BufferPolicy(0, 1)


# ----------------------------------------------------------- PA cushions (MS-8)

def test_a_pa_takes_one_revision_and_one_exam_period_from_the_subjects_own_periods():
    slots = _days("2026-04-01", 10)
    taken, warnings = mp.reserve_pa_cushions(slots, [mp.Assessment("PA1", slots[6])], mp.PaCushion(1, 1))
    assert taken == {5: ("pa_revision", "PA1"), 6: ("pa_exam", "PA1")} and warnings == []


def test_a_pa_on_a_day_the_subject_does_not_meet_takes_its_last_period_before():
    slots = _days("2026-04-01", 10, weekdays=(0, 2, 4))
    tuesday = slots[3] + timedelta(days=1) if slots[3].weekday() == 0 else slots[3] + timedelta(days=4)
    taken, _ = mp.reserve_pa_cushions(slots, [mp.Assessment("PA1", tuesday)], mp.PaCushion(1, 1))
    exam = [i for i, (k, _) in taken.items() if k == "pa_exam"][0]
    assert slots[exam] < tuesday and slots[exam + 1] > tuesday


def test_two_assessments_close_together_never_share_a_period():
    slots = _days("2026-04-01", 10)
    taken, _ = mp.reserve_pa_cushions(slots, [mp.Assessment("PA1", slots[4]), mp.Assessment("PA2", slots[4])],
                                      mp.PaCushion(1, 1))
    assert len(taken) == 4 and {v[1] for v in taken.values()} == {"PA1", "PA2"}


def test_a_pa_whose_paper_period_is_already_off_reserves_only_the_revision():
    slots = _days("2026-04-01", 10)
    pa = mp.Assessment("PA1", slots[6], exam_already_out=True)
    taken, _ = mp.reserve_pa_cushions(slots, [pa], mp.PaCushion(1, 1))
    assert taken == {5: ("pa_revision", "PA1")}


def test_a_pa_with_too_few_periods_before_it_is_reported():
    slots = _days("2026-04-01", 5)
    _, warnings = mp.reserve_pa_cushions(slots, [mp.Assessment("PA1", slots[0])], mp.PaCushion(1, 1))
    assert warnings and "PA1" in warnings[0]


# ----------------------------------------------------------- lessons and carryover (MS-4, MS-7)

def _lessons(splits, per_subtopic=2):
    out = []
    for n, periods in enumerate(splits, 1):
        subs, left, k = [], periods, 0
        while left:
            take = min(per_subtopic, left)
            subs.append(mp.SubtopicNeed(f"L{n}.{k}", f"L{n} part {chr(65 + k)}", take))
            left -= take
            k += 1
        out.append(mp.LessonNeed(f"L{n}", f"Lesson {n}", tuple(subs)))
    return out


def test_a_22_period_lesson_splits_16_in_april_and_6_in_june():
    april = _days("2026-04-01", 16)
    june = _days("2026-06-01", 22)
    plan = mp.classify_slots(april + june, None, {})
    lessons = _lessons([22, 16])
    assert mp.lay_lessons(plan, lessons) == []
    months = mp.monthly_rollup(plan, {s.subtopic_id: s.name for l in lessons for s in l.subtopics},
                               {l.lesson_id: l.name for l in lessons})
    apr, jun = months
    l1_apr = apr.lessons[0]
    assert (l1_apr.lesson_id, l1_apr.periods, l1_apr.total_periods, l1_apr.continues_into) == ("L1", 16, 22, "2026-06")
    assert l1_apr.first_subtopic == "L1 part A" and l1_apr.last_subtopic == "L1 part H"
    l1_jun = jun.lessons[0]
    assert (l1_jun.periods, l1_jun.continues_from, l1_jun.first_subtopic) == (6, "2026-04", "L1 part I")
    assert jun.lessons[1].lesson_id == "L2" and jun.lessons[1].continues_from is None


def test_the_principals_example_split_lays_in_order_and_reports_no_shortfall():
    # 22/16/20/12/20 = 90 periods (the plan's Grade 1 English example; whether it is a
    # term or the year is open question OQ-2).
    lessons = _lessons([22, 16, 20, 12, 20])
    slots = _days("2026-04-01", 108)
    plan = mp.classify_slots(slots, mp.BufferPolicy(5, 1), {})
    assert sum(1 for p in plan if p.kind == "teach") == 90
    assert mp.lay_lessons(plan, lessons) == []
    order = [p.lesson_id for p in plan if p.lesson_id]
    assert order == sorted(order, key=lambda x: int(x[1:]))      # never out of order
    assert [order.count(f"L{i}") for i in range(1, 6)] == [22, 16, 20, 12, 20]


def test_insufficient_capacity_names_what_does_not_fit():
    lessons = _lessons([6, 6])
    plan = mp.classify_slots(_days("2026-04-01", 9), None, {})
    short = mp.lay_lessons(plan, lessons)
    assert [(s.subtopic_id, s.periods) for s in short] == [("L2.1", 1), ("L2.2", 2)]


def test_buffer_and_exam_periods_are_never_given_a_lesson():
    slots = _days("2026-04-01", 20)
    taken, _ = mp.reserve_pa_cushions(slots, [mp.Assessment("PA1", slots[15])], mp.PaCushion(1, 1))
    plan = mp.classify_slots(slots, mp.BufferPolicy(5, 1), taken)
    mp.lay_lessons(plan, _lessons([40]))
    assert all(p.lesson_id is None for p in plan if p.kind != "teach")
    month = mp.monthly_rollup(plan, {}, {})[0]
    assert month.pa_exam == 1 and month.pa_revision == 1 and month.periods == 20
    assert month.teaching + month.buffer + month.pa_exam + month.pa_revision == month.periods


# ----------------------------------------------------------- pace (MS-14)

def _plan_with_buffers():
    plan = mp.classify_slots(_days("2026-04-01", 24), mp.BufferPolicy(5, 1), {})
    mp.lay_lessons(plan, _lessons([20]))
    return plan


def test_pace_on_track_when_work_done_meets_the_plan():
    plan = _plan_with_buffers()
    today = plan[12].on                         # 10 teaching periods before it
    p = mp.pace_status(plan, today=today, done_periods=10)
    assert (p.status, p.expected_periods, p.lag) == ("on_track", 10, 0)


def test_pace_using_buffer_when_the_lag_fits_the_buffers_left():
    plan = _plan_with_buffers()
    p = mp.pace_status(plan, today=plan[12].on, done_periods=9)
    assert (p.status, p.lag, p.buffer_remaining) == ("using_buffer", 1, 2)
    assert p.action


def test_pace_behind_when_the_buffers_left_cannot_absorb_it():
    plan = _plan_with_buffers()
    p = mp.pace_status(plan, today=plan[12].on, done_periods=5)
    assert p.status == "behind" and "recalculate" in p.action.lower()


def test_pace_counts_only_the_buffers_before_the_next_locked_exam():
    plan = _plan_with_buffers()
    p = mp.pace_status(plan, today=plan[12].on, done_periods=9, until=plan[17].on)
    assert p.buffer_remaining == 1 and p.status == "using_buffer"
    p = mp.pace_status(plan, today=plan[12].on, done_periods=8, until=plan[17].on)
    assert p.status == "behind"


def test_pace_texts_read_as_sentences_with_the_right_plurals():
    plan = _plan_with_buffers()
    p = mp.pace_status(plan, today=plan[12].on, done_periods=9)
    assert p.explanation == "1 period behind the plan; 2 buffer periods are left to absorb it"
    assert p.action == "Use the coming buffer periods to catch up."
    p = mp.pace_status(plan, today=plan[12].on, done_periods=1)
    assert p.explanation == "9 periods behind the plan and only 2 buffer periods are left"
    assert p.action == "Recalculate the remaining plan, or find extra periods."
    p = mp.pace_status(plan, today=plan[1].on, done_periods=1)
    assert p.explanation == "1 period of teaching done; the plan expected 1 by today"
    assert "(s)" not in p.explanation


def test_a_month_names_a_lesson_or_part_with_no_name_without_showing_its_id():
    slots = _days("2026-04-01", 6)
    plan = mp.classify_slots(slots, mp.BufferPolicy(5, 1), {})
    mp.lay_lessons(plan, _lessons([5]))
    lesson = mp.monthly_rollup(plan, {}, {})[0].lessons[0]
    assert lesson.name == "Unnamed chapter"
    assert lesson.first_subtopic == "Unnamed part" and lesson.last_subtopic == "Unnamed part"


def test_counted_says_one_or_many():
    assert mp.counted(1, "period") == "1 period" and mp.counted(0, "period") == "0 periods"
    assert mp.counted(3, "buffer period") == "3 buffer periods"
