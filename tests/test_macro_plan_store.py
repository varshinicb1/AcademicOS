"""The macro plan against a real CurriculumStore (MS-1, MS-2, MS-3, MS-4, MS-5, MS-8).

A synthetic school: one class 3 section, English every weekday, an
alternating pair (FL/RA) sharing one Monday period. No real school data."""
from __future__ import annotations

from collections import Counter
from datetime import date
from types import SimpleNamespace

import pytest

from academicos.curriculum import calendar as calendar_mod
from academicos.curriculum import macro_plan as mp
from academicos.curriculum import macro_plan_store as ms
from academicos.curriculum import scheduling
from academicos.curriculum.store import CurriculumStore

BELL = [{"start": f"{8 + i}:00".zfill(5), "end": f"{8 + i}:40".zfill(5)} for i in range(6)]


@pytest.fixture
def store(tmp_path):
    s = CurriculumStore(tmp_path / "curriculum.sqlite")
    yield s
    s.close()


def _config(**over):
    c = {"norms": {"workingDaysPerWeek": 5, "periodsPerDay": 6, "periodMinutes": 40},
         "subjects": [{"name": "English", "periodsPerWeek": "5", "dailyCap": 1},
                      {"name": "FL", "periodsPerWeek": "0.5", "shareGroup": "flra"},
                      {"name": "RA", "periodsPerWeek": "0.5", "shareGroup": "flra"}],
         "shareHosts": {"flra": "FL/RA"},
         "buffer": {"teach": 5, "buffer": 1}}
    c.update(over)
    return c


def _seed(store, school="school_1", holidays=()):
    board = store.create_board(name="CBSE", code="CBSE")
    year = store.create_academic_year(school_id=school, label="2026-27", start_date="2026-04-01",
                                      end_date="2027-03-31")
    grade = store.create_grade(academic_year_id=year.id, number=3)
    subj = {n: store.create_subject(grade_id=grade.id, name=n) for n in ("English", "FL", "RA", "FL/RA")}
    books = {n: store.create_book(subject_id=subj[n].id, board_id=board.id, title=n) for n in ("English", "FL", "RA")}
    for n, book in books.items():
        unit = store.create_unit(canonical_id=f"u:{n}", book_id=book.id, unit_no="1", name="U", marks=10, seq=0)
        for c in range(3):
            ch = store.create_chapter(canonical_id=f"c:{n}:{c}", unit_id=unit.id, name=f"{n} lesson {c + 1}", seq=c)
            t = store.create_topic(canonical_id=f"t:{n}:{c}", chapter_id=ch.id, name="T", seq=0)
            for k in range(3):
                store.create_subtopic(canonical_id=f"s:{n}:{c}:{k}", topic_id=t.id, name=f"{n} {c + 1}.{k}", seq=k)
    cal = store.create_calendar(academic_year_id=year.id, weekly_off_days=["saturday", "sunday"],
                                alternate_saturday_rule="none")
    for h in holidays:
        store.add_holiday(calendar_id=cal.id, **h)
    store.create_period_configuration(school_id=school, academic_year_id=year.id, period_minutes=40)
    [sec] = store.sections_for_grade(grade.id)
    store.create_bell_schedule(academic_year_id=year.id, name="Main", slots=BELL)
    store.set_allocation(section_id=sec.id, subject_id=subj["English"].id, teacher_id="t1", periods_per_week=5)
    store.set_allocation(section_id=sec.id, subject_id=subj["FL/RA"].id, teacher_id="t2", periods_per_week=1)
    store.replace_section_timetable(sec.id, [{"day_of_week": d, "period": 1, "subject_id": subj["English"].id}
                                             for d in range(5)]
                                    + [{"day_of_week": 0, "period": 2, "subject_id": subj["FL/RA"].id}])
    for b in books.values():
        calendar_mod.compute_teaching_time_estimates(store, academic_year_id=year.id, book_id=b.id, periods_per_week=5)
    return SimpleNamespace(school=school, year=year.id, grade=grade, sec=sec.id, books={n: b.id for n, b in books.items()},
                           subj={n: s.id for n, s in subj.items()}, cal=cal.id)


# ----------------------------------------------------------- versioned config (MS-2)

def test_a_config_saves_as_versions_and_a_stale_save_is_refused(store):
    w = _seed(store)
    v1 = store.save_macro_config(w.school, w.year, 3, _config(), expected_version=0, updated_by="p1")
    v2 = store.save_macro_config(w.school, w.year, 3, _config(buffer={"teach": 4, "buffer": 1}),
                                 expected_version=v1, updated_by="p1")
    assert (v1, v2) == (1, 2)
    with pytest.raises(ms.ConfigConflict):
        store.save_macro_config(w.school, w.year, 3, _config(), expected_version=1, updated_by="p2")
    with pytest.raises(ms.ConfigConflict):          # a second "first save" loses too
        store.save_macro_config(w.school, w.year, 3, _config(), expected_version=0, updated_by="p2")
    versions = store.macro_config_versions(w.school, w.year, 3)
    assert [v["version"] for v in versions] == [2, 1] and all(len(v["sha256"]) == 64 for v in versions)
    assert store.macro_config(w.school, w.year, 3).buffer == mp.BufferPolicy(4, 1)


def test_a_grade_inherits_the_school_default_until_it_has_its_own(store):
    w = _seed(store)
    store.save_macro_config(w.school, w.year, ms.SCHOOL_DEFAULT, _config(), expected_version=0, updated_by="p")
    assert store.macro_config(w.school, w.year, 3).grade_number == ms.SCHOOL_DEFAULT
    store.save_macro_config(w.school, w.year, 3, _config(buffer=None), expected_version=0, updated_by="p")
    c = store.macro_config(w.school, w.year, 3)
    assert c.grade_number == 3 and "buffer" in c.provisional      # the default is labelled provisional
    assert store.macro_config("school_2", w.year, 3) is None      # another school sees none of it


def test_a_config_the_engine_refuses_is_never_written(store):
    w = _seed(store)
    with pytest.raises(ValueError):
        store.save_macro_config(w.school, w.year, 3, _config(subjects=[{"name": "X", "periodsPerWeek": "0.3"}]),
                                expected_version=0, updated_by="p")
    assert store.macro_config(w.school, w.year, 3) is None


# ----------------------------------------------------------- the calendar by month (MS-1)

def test_monthly_days_count_each_day_once_with_overlapping_holidays(store):
    w = _seed(store, holidays=[
        {"date": "2026-04-14", "label": "Ambedkar Jayanti", "kind": "public"},
        {"date": "2026-04-13", "end_date": "2026-04-17", "label": "Spring break", "kind": "school"},  # overlaps
        {"date": "2026-04-18", "label": "On a Saturday", "kind": "public"},     # already off
        {"date": "2026-04-25", "label": "Compensatory", "kind": "working_day", "timetable_weekday": 0},
        {"date": "2026-04-28", "label": "Half day", "kind": "half_day", "last_period": 3},
        {"date": "2026-04-29", "end_date": "2026-04-30", "label": "PA window", "kind": "exam_window",
         "grades": [3]},
        {"date": "2026-04-22", "label": "Annual day", "kind": "event"},
    ])
    april = ms.monthly_days(store, w.year, grade=3)[0]
    assert april.month == "2026-04" and april.calendar_days == 30
    # 22 weekdays; Apr 13-17 closed (5, the overlap counted once); +1 compensatory Saturday
    assert (april.holidays, april.working_days, april.compensatory_days) == (5, 18, 1)
    assert april.weekly_offs == 30 - 18 - 5
    assert (april.exam_days, april.teaching_days, april.half_days, april.events) == (2, 16, 1, 1)
    other_grade = ms.monthly_days(store, w.year, grade=4)[0]
    assert other_grade.teaching_days == 18                 # the window stops class 3 only
    year_days = ms.monthly_days(store, w.year, grade=3)
    assert len(year_days) == 12
    assert sum(m.working_days for m in year_days) == calendar_mod.working_days_for_year(store, w.year).working_days


def test_summative_blocks_count_working_days_not_calendar_days(store):
    w = _seed(store, holidays=[{"date": "2026-09-16", "label": "Holiday", "kind": "public"}])
    revision, exam = ms.summative_blocks(store, w.year, start="2026-09-21", revision_days=6, exam_days=6)
    # 6 working days before Mon 21 Sep skip the weekend and the 16th: 11,14,15,17,18 and the 10th
    assert revision == ("2026-09-10", "2026-09-18")
    assert exam == ("2026-09-21", "2026-09-28")
    with pytest.raises(ValueError):
        ms.summative_blocks(store, w.year, start="2026-09-19", revision_days=6, exam_days=6)   # a Saturday


# ----------------------------------------------------------- the plan of a subject (MS-4, MS-5)

def test_no_config_means_the_dated_plan_is_laid_exactly_as_before(store):
    w = _seed(store)
    slots = calendar_mod.teaching_slots_for_book(store, w.year, w.books["English"], 5, w.sec)
    assert ms.reserved_slot_indexes(store, school_id=w.school, academic_year_id=w.year,
                                    book_id=w.books["English"], section_id=w.sec, slots=slots) == set()


def test_the_dated_plan_leaves_every_buffer_period_free(store):
    w = _seed(store)
    store.save_macro_config(w.school, w.year, 3, _config(), expected_version=0, updated_by="p")
    plan = ms.plan_for_book(store, school_id=w.school, academic_year_id=w.year, book_id=w.books["English"],
                            section_id=w.sec)
    buffers = [p.on.isoformat() for p in plan.slots if p.kind == mp.BUFFER]
    assert buffers and len(buffers) == len(plan.slots) // 6
    scheduling.schedule_book(store, school_id=w.school, academic_year_id=w.year, book_id=w.books["English"],
                             periods_per_week=5, section_id=w.sec)
    dated = Counter(l.date for l in store.scheduled_lessons_for_book(w.year, w.books["English"], w.sec))
    assert not set(buffers) & set(dated)            # English meets once a day: a buffer day takes no lesson
    # and the dated plan's lessons sit exactly on the macro plan's taught periods, in the same order
    taught = [p.on.isoformat() for p in plan.slots if p.lesson_id]
    assert sorted(dated.elements()) == taught


def test_a_published_pa_paper_takes_its_cushion_and_the_dated_plan_honours_it(store):
    w = _seed(store)
    store.save_macro_config(w.school, w.year, 3, _config(buffer={"teach": 5, "buffer": 0}),
                            expected_version=0, updated_by="p")
    paper = _paper(w, "2026-07-15", "09:00", "10:00", "PA 1")
    store.exam_source = lambda school, year: [paper] if school == w.school else []
    plan = ms.plan_for_book(store, school_id=w.school, academic_year_id=w.year, book_id=w.books["English"],
                            section_id=w.sec)
    pa = [(p.on.isoformat(), p.kind) for p in plan.slots if p.kind in (mp.PA_REVISION, mp.PA_EXAM)]
    assert pa == [("2026-07-14", "pa_revision"), ("2026-07-15", "pa_exam")]
    scheduling.schedule_book(store, school_id=w.school, academic_year_id=w.year, book_id=w.books["English"],
                             periods_per_week=5, section_id=w.sec)
    dated = {l.date for l in store.scheduled_lessons_for_book(w.year, w.books["English"], w.sec)}
    assert "2026-07-14" not in dated and "2026-07-15" not in dated and "2026-07-16" in dated


def _paper(w, on, start, end, name):
    return {"id": f"paper_{on}", "exam_id": "exam_1", "grade": 3, "subject_id": w.subj["English"],
            "subject_name": "English", "date": on, "start_time": start, "end_time": end,
            "exam_name": name, "duties": []}


def test_a_pa_written_in_the_subjects_own_period_is_not_counted_twice(store):
    """The cover engine already takes the period the class sits the paper in;
    the cushion adds only the revision period before it (MS-8)."""
    w = _seed(store)
    store.save_macro_config(w.school, w.year, 3, _config(buffer={"teach": 5, "buffer": 0}),
                            expected_version=0, updated_by="p")
    store.exam_source = lambda s, y: [_paper(w, "2026-07-15", "08:00", "08:40", "PA 1")]
    plan = ms.plan_for_book(store, school_id=w.school, academic_year_id=w.year, book_id=w.books["English"],
                            section_id=w.sec)
    assert "2026-07-15" not in {p.on.isoformat() for p in plan.slots}      # the paper's period is gone
    pa = [(p.on.isoformat(), p.kind) for p in plan.slots if p.kind in (mp.PA_REVISION, mp.PA_EXAM)]
    assert pa == [("2026-07-14", "pa_revision")]


def test_a_paper_inside_a_summative_window_needs_no_cushion(store):
    w = _seed(store, holidays=[{"date": "2026-09-21", "end_date": "2026-09-28", "label": "SA1",
                                "kind": "exam_window", "grades": [3]}])
    store.save_macro_config(w.school, w.year, 3, _config(), expected_version=0, updated_by="p")
    store.exam_source = lambda s, y: [_paper(w, "2026-09-22", "09:00", "10:00", "SA1")]
    plan = ms.plan_for_book(store, school_id=w.school, academic_year_id=w.year, book_id=w.books["English"],
                            section_id=w.sec)
    assert not [p for p in plan.slots if p.kind in (mp.PA_REVISION, mp.PA_EXAM)]
    assert not [p for p in plan.slots if "2026-09-21" <= p.on.isoformat() <= "2026-09-28"]   # no teaching


def test_alternating_subjects_split_the_shared_period_without_losing_one(store):
    w = _seed(store, holidays=[{"date": "2026-04-13", "label": "A Monday off", "kind": "public"}])
    store.save_macro_config(w.school, w.year, 3, _config(), expected_version=0, updated_by="p")
    fl = ms.year_slots_for_book(store, school_id=w.school, academic_year_id=w.year, book_id=w.books["FL"],
                                section_id=w.sec, periods_per_week=1)
    ra = ms.year_slots_for_book(store, school_id=w.school, academic_year_id=w.year, book_id=w.books["RA"],
                                section_id=w.sec, periods_per_week=1)
    mondays = [d for d in calendar_mod.school_days(store, w.year).dates if date.fromisoformat(d).weekday() == 0]
    assert not set(fl) & set(ra)
    assert sorted(d.isoformat() for d in fl + ra) == mondays
    assert abs(len(fl) - len(ra)) <= 1
    assert fl[0].isoformat() == mondays[0] and ra[0].isoformat() == mondays[1]


def test_months_carry_a_lesson_across_the_summer_vacation(store):
    w = _seed(store, holidays=[{"date": "2026-05-01", "end_date": "2026-05-31", "label": "Summer vacation",
                                "kind": "school"}])
    store.save_macro_config(w.school, w.year, 3, _config(buffer={"teach": 5, "buffer": 0}),
                            expected_version=0, updated_by="p")
    for st_id in [s.id for t in store.topics_for_chapter(store.chapters_for_book(w.books["English"])[0].id)
                  for s in store.subtopics_for_topic(t.id)]:
        est = store.teaching_time_estimate_for_subtopic(st_id, w.year)
        store.update_teaching_time_estimate(est.id, estimated_minutes=400, estimated_periods=10,
                                            method="admin_override", approved_by="p")
    plan = ms.plan_for_book(store, school_id=w.school, academic_year_id=w.year, book_id=w.books["English"],
                            section_id=w.sec)
    months = {m.month: m for m in plan.months}
    assert "2026-05" not in months                       # no periods in the vacation
    first = months["2026-04"].lessons[0]
    assert first.total_periods == 30 and first.continues_into == "2026-06"
    june = months["2026-06"].lessons[0]
    assert june.lesson_id == first.lesson_id and june.continues_from == "2026-04"
    assert first.periods + june.periods == 30


def test_a_holiday_reflow_keeps_lessons_off_the_buffer_periods(store):
    """A declared holiday pushes the plan on; the moved lessons still never
    land on a buffer period, and the buffer counter runs on over the gap."""
    from academicos.assessment.audit_log import AuditLog
    import tempfile, pathlib
    w = _seed(store)
    store.save_macro_config(w.school, w.year, 3, _config(), expected_version=0, updated_by="p")
    book = w.books["English"]
    scheduling.schedule_book(store, school_id=w.school, academic_year_id=w.year, book_id=book,
                             periods_per_week=5, section_id=w.sec)
    store.add_holiday(calendar_id=w.cal, date="2026-06-10", label="Rain day", kind="emergency")
    audit = AuditLog(pathlib.Path(tempfile.mkdtemp()) / "audit.sqlite")
    scheduling.reflow_plan(store, audit, academic_year_id=w.year, book_id=book, section_id=w.sec,
                           from_date="2026-06-10", reason="rain", changed_by="p")
    plan = ms.plan_for_book(store, school_id=w.school, academic_year_id=w.year, book_id=book, section_id=w.sec)
    buffers = {p.on.isoformat() for p in plan.slots if p.kind == mp.BUFFER}
    dated = {l.date for l in store.scheduled_lessons_for_book(w.year, book, w.sec) if l.status == "scheduled"}
    assert buffers and not buffers & dated and "2026-06-10" not in dated
