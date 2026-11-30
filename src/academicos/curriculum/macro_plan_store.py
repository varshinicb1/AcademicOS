"""Persistence and the store-backed macro plan (MS-1 .. MS-9).

The school's planning configuration -- norms, the workload matrix, the
buffer rule, the PA cushion, the summative blocking rule and the
alternation rule -- is one versioned JSON document per (school, year,
grade); grade 0 is the school-wide default a grade inherits until it has
its own. Every save is a new version with its SHA-256, kept, so "what did
the plan assume in April" has an answer; a save names the version it
edits and is refused when someone saved in between (optimistic
concurrency, no lost update with two instances).

`plan_for_book` builds the macro plan of one class's subject from the one
authoritative capacity (calendar.teaching_slots_for_book) and the config,
through the pure rules in macro_plan.py. `reserved_slot_indexes` is what
scheduling.schedule_book asks so the dated lesson plan never puts a lesson
on a buffer or PA period the macro plan reserved.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from . import macro_plan as mp


class _LazyCalendar:
    # calendar.py imports store.py, which imports this module for its mixin:
    # read calendar on first use, not at import.
    def __getattr__(self, name):
        from . import calendar
        return getattr(calendar, name)


calendar_mod = _LazyCalendar()

MACRO_SCHEMA = """
CREATE TABLE IF NOT EXISTS macro_configs (
  school_id        TEXT NOT NULL,
  academic_year_id TEXT NOT NULL,
  grade_number     INTEGER NOT NULL,
  config_json      TEXT NOT NULL,
  version          INTEGER NOT NULL,
  updated_by       TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  PRIMARY KEY (school_id, academic_year_id, grade_number)
);
CREATE TABLE IF NOT EXISTS macro_config_versions (
  school_id        TEXT NOT NULL,
  academic_year_id TEXT NOT NULL,
  grade_number     INTEGER NOT NULL,
  version          INTEGER NOT NULL,
  config_json      TEXT NOT NULL,
  sha256           TEXT NOT NULL,
  created_by       TEXT NOT NULL,
  created_at       TEXT NOT NULL,
  PRIMARY KEY (school_id, academic_year_id, grade_number, version)
);
"""

SCHOOL_DEFAULT = 0

# The values the school has not confirmed (docs/plans/macro-scheduler/
# open-questions.md). A config that still uses one says so in `provisional`,
# and the screens label it; nothing treats them as the school's rule.
PROVISIONAL_DEFAULTS: dict[str, Any] = {
    "buffer": {"teach": 5, "buffer": 1},             # OQ-6: the plan's example
    "paCushion": {"revision": 1, "exam": 1},         # OQ-7: scope of the PA cushion
    "summative": {"revisionDays": 6, "examDays": 6},  # OQ-8: the plan's example
    "alternation": {"rule": mp.OCCURRENCE, "anchor": None},   # OQ-5
}


class ConfigConflict(ValueError):
    """Someone saved the config after the version this edit started from."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical(config: dict) -> str:
    return json.dumps(config, sort_keys=True, separators=(",", ":"))


@dataclass
class MacroConfig:
    norms: mp.Norms
    subjects: list[mp.SubjectLoad]
    buffer: Optional[mp.BufferPolicy]
    pa_cushion: mp.PaCushion
    summative_revision_days: int
    summative_exam_days: int
    alternation_rule: str
    alternation_anchor: Optional[date]
    # share group -> the timetable subject whose periods its members take turns in
    share_hosts: dict[str, str] = field(default_factory=dict)
    provisional: tuple[str, ...] = ()
    version: int = 0
    grade_number: int = SCHOOL_DEFAULT
    updated_at: Optional[str] = None

    def load_for(self, subject_name: str) -> Optional[mp.SubjectLoad]:
        key = subject_key(subject_name)
        return next((s for s in self.subjects if s.key == key), None)


def subject_key(name: str) -> str:
    return " ".join(name.lower().split())


def from_json(raw: dict, *, version: int = 0, grade_number: int = SCHOOL_DEFAULT,
              updated_at: Optional[str] = None) -> MacroConfig:
    """A MacroConfig from the stored document (camelCase, the API's shape).
    Missing policy blocks take the provisional defaults, named in
    `provisional`. ValueError for a value the engine refuses."""
    provisional = list(raw.get("provisional") or [])
    def block(name):
        if raw.get(name) is None:
            if name not in provisional:
                provisional.append(name)
            return PROVISIONAL_DEFAULTS[name]
        return raw[name]
    n = raw["norms"]
    norms = mp.Norms(int(n["workingDaysPerWeek"]), int(n["periodsPerDay"]), int(n["periodMinutes"]))
    subjects = [mp.SubjectLoad(key=subject_key(s["name"]), name=s["name"].strip(),
                               periods_per_week=mp.as_load(s["periodsPerWeek"]),
                               daily_cap=s.get("dailyCap"), share_group=s.get("shareGroup") or None,
                               kind=s.get("kind") or "subject")
                for s in raw.get("subjects") or []]
    b = block("buffer")
    buffer = mp.BufferPolicy(int(b["teach"]), int(b["buffer"])) if b and b.get("buffer") else None
    pa = block("paCushion")
    sa = block("summative")
    alt = block("alternation")
    if alt.get("rule") not in mp.ALTERNATION_RULES:
        raise ValueError(f"alternation rule must be one of {', '.join(mp.ALTERNATION_RULES)}")
    return MacroConfig(
        norms=norms, subjects=subjects, buffer=buffer,
        pa_cushion=mp.PaCushion(int(pa["revision"]), int(pa["exam"])),
        summative_revision_days=int(sa["revisionDays"]), summative_exam_days=int(sa["examDays"]),
        alternation_rule=alt["rule"],
        alternation_anchor=date.fromisoformat(alt["anchor"]) if alt.get("anchor") else None,
        share_hosts={k: v for k, v in (raw.get("shareHosts") or {}).items() if v},
        provisional=tuple(provisional), version=version, grade_number=grade_number, updated_at=updated_at)


class MacroPlanMixin:
    """Added to CurriculumStore."""

    def macro_config_row(self, school_id: str, academic_year_id: str, grade_number: int) -> Optional[dict]:
        return self._fetchone(
            "SELECT * FROM macro_configs WHERE school_id=? AND academic_year_id=? AND grade_number=?",
            (school_id, academic_year_id, grade_number))

    def macro_config(self, school_id: str, academic_year_id: str, grade_number: int) -> Optional[MacroConfig]:
        """The grade's own config, else the school's default, else None."""
        for g in ((grade_number, SCHOOL_DEFAULT) if grade_number != SCHOOL_DEFAULT else (SCHOOL_DEFAULT,)):
            r = self.macro_config_row(school_id, academic_year_id, g)
            if r is not None:
                return from_json(json.loads(r["config_json"]), version=int(r["version"]), grade_number=g,
                                 updated_at=r["updated_at"])
        return None

    def save_macro_config(self, school_id: str, academic_year_id: str, grade_number: int, config: dict, *,
                          expected_version: int, updated_by: str) -> int:
        """Saves `config` as the next version and returns it. `expected_version`
        is the version the editor loaded (0 for none): a save over a newer one
        raises ConfigConflict instead of overwriting it."""
        from_json(config)        # refuse what the engine would refuse, before writing
        text = canonical(config)
        now = _now()
        new = expected_version + 1
        with self._conn_lock:
            if expected_version == 0:
                cur = self.conn.execute(
                    "INSERT INTO macro_configs (school_id, academic_year_id, grade_number, config_json, version, "
                    "updated_by, updated_at) VALUES (?,?,?,?,?,?,?) "
                    "ON CONFLICT (school_id, academic_year_id, grade_number) DO NOTHING",
                    (school_id, academic_year_id, grade_number, text, new, updated_by, now))
            else:
                cur = self.conn.execute(
                    "UPDATE macro_configs SET config_json=?, version=?, updated_by=?, updated_at=? "
                    "WHERE school_id=? AND academic_year_id=? AND grade_number=? AND version=?",
                    (text, new, updated_by, now, school_id, academic_year_id, grade_number, expected_version))
            if cur.rowcount != 1:
                raise ConfigConflict(
                    "someone saved this plan's settings after you opened them; reload to see their "
                    "changes, then make yours again")
            self._exec(
                "INSERT INTO macro_config_versions (school_id, academic_year_id, grade_number, version, "
                "config_json, sha256, created_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (school_id, academic_year_id, grade_number, new, text,
                 hashlib.sha256(text.encode()).hexdigest(), updated_by, now))
            self._commit()
        return new

    def macro_config_versions(self, school_id: str, academic_year_id: str, grade_number: int) -> list[dict]:
        return self._fetchall(
            "SELECT version, sha256, created_by, created_at, config_json FROM macro_config_versions "
            "WHERE school_id=? AND academic_year_id=? AND grade_number=? ORDER BY version DESC",
            (school_id, academic_year_id, grade_number))


# --------------------------------------------------------------------- #
# The calendar month by month (MS-1)
# --------------------------------------------------------------------- #

@dataclass
class MonthDays:
    month: str
    calendar_days: int = 0
    weekly_offs: int = 0
    holidays: int = 0              # closures that fell on a day that was not already off
    exam_days: int = 0             # working days an exam window stops this grade's teaching
    working_days: int = 0          # the school is open
    teaching_days: int = 0         # open and this grade is taught
    half_days: int = 0
    compensatory_days: int = 0
    events: int = 0                # open days with an event (not deducted)


def monthly_days(store, academic_year_id: str, grade: Optional[int] = None) -> list[MonthDays]:
    """Each month of the year, every day counted once by one precedence:
    weekly or alternate-Saturday off, then a closure, then open. An exam
    window (for `grade`; any grade's when None is given... only the windows
    for every class) takes an open day out of teaching without closing the
    school. Overlapping holidays cannot count a day twice: a day is one of
    these, never two."""
    year, cal, holidays = calendar_mod._calendar_rows(store, academic_year_id)
    days = calendar_mod.school_days(store, academic_year_id)
    working = days.working
    closures: set[str] = set()
    events: set[str] = set()
    compensatory = {h.date for h in holidays if h.kind == calendar_mod.WORKING_DAY}
    for h in holidays:
        if h.kind in calendar_mod.CLOSURE_KINDS:
            closures.update(calendar_mod._days_of(h))
        elif h.kind == "event":
            events.update(calendar_mod._days_of(h))
    out: dict[str, MonthDays] = {}
    d = date.fromisoformat(year.start_date)
    end = date.fromisoformat(year.end_date)
    while d <= end:
        s = d.isoformat()
        m = out.setdefault(s[:7], MonthDays(s[:7]))
        m.calendar_days += 1
        if s in working:
            m.working_days += 1
            m.compensatory_days += s in compensatory
            m.events += s in events
            m.half_days += s in days.last_period
            if days.exam_window(s, grade) is not None:
                m.exam_days += 1
            else:
                m.teaching_days += 1
        elif s in closures and not calendar_mod.is_off_day(d, cal.weekly_off_days, cal.alternate_saturday_rule):
            m.holidays += 1
        else:
            m.weekly_offs += 1
        d += timedelta(days=1)
    return list(out.values())


# --------------------------------------------------------------------- #
# The plan of one class's subject (MS-4)
# --------------------------------------------------------------------- #

@dataclass
class BookPlan:
    book_id: str
    section_id: Optional[str]
    grade_number: Optional[int]
    config_version: int
    provisional: tuple[str, ...]
    slots: list[mp.SlotPlan]
    months: list[mp.MonthPlan]
    shortfall: list[mp.SubtopicNeed]
    periods_needed: int
    warnings: list[str]
    lesson_names: dict[str, str]
    subtopic_names: dict[str, str]
    estimates: dict[str, int]          # subtopic id -> estimated periods
    order: list[str]                   # subtopic ids in delivery order

    @property
    def counts(self) -> Counter:
        return Counter(p.kind for p in self.slots)


def _lessons_of(store, academic_year_id: str, book_id: str):
    lessons, names, lnames, est, order, missing = [], {}, {}, {}, [], []
    for unit in store.units_for_book(book_id):
        for chapter in store.chapters_for_unit(unit.id):
            lnames[chapter.id] = chapter.name
            subs = []
            for topic in store.topics_for_chapter(chapter.id):
                for st in store.subtopics_for_topic(topic.id):
                    names[st.id] = st.name
                    e = store.teaching_time_estimate_for_subtopic(st.id, academic_year_id)
                    if e is None or not e.estimated_periods:
                        missing.append(st.name)
                        continue
                    est[st.id] = max(1, e.estimated_periods)
                    order.append(st.id)
                    subs.append(mp.SubtopicNeed(st.id, st.name, est[st.id]))
            if subs:
                lessons.append(mp.LessonNeed(chapter.id, chapter.name, tuple(subs)))
    return lessons, names, lnames, est, order, missing


def _cadence(store, academic_year_id, book, section_id, config: Optional[MacroConfig]) -> int:
    if section_id is not None:
        a = store.allocation_for(section_id, book.subject_id)
        if a is not None and a.periods_per_week > 0:
            return a.periods_per_week
    recorded = store.book_schedule_cadence(academic_year_id, book.id, section_id)
    if recorded:
        return recorded
    subject = store.get_subject(book.subject_id)
    load = config.load_for(subject.name) if (config and subject) else None
    if load is not None and load.periods_per_week > 0:
        return max(1, -(-load.periods_per_week.numerator // load.periods_per_week.denominator))
    alloc = store.subject_period_allocation(academic_year_id, subject.name) if subject else None
    return alloc.periods_per_week if alloc else 1


def _shared_slots(store, academic_year_id, book, section_id, config: MacroConfig, grade) -> Optional[list[date]]:
    """For a subject in an alternating group: its turns of the group's host
    subject's periods in the section's week; None when it is not shared."""
    subject = store.get_subject(book.subject_id)
    load = config.load_for(subject.name) if subject else None
    if load is None or not load.share_group or section_id is None:
        return None
    host_name = config.share_hosts.get(load.share_group)
    host = next((s for s in store.subjects_for_grade(subject.grade_id)
                 if host_name and subject_key(s.name) == subject_key(host_name)), None)
    if host is None:
        return None
    days = calendar_mod.school_days(store, academic_year_id)
    week = [(e.day_of_week, e.period) for e in store.timetable_for_section(section_id) if e.subject_id == host.id]
    slots = [date.fromisoformat(s) for s in days.dates if days.exam_window(s, grade) is None
             for w, p in week if days.weekday(s) == w and days.keeps(s, p)]
    members = [(s.key, s.periods_per_week) for s in config.subjects if s.share_group == load.share_group]
    mine = mp.share_slots(slots, members, rule=config.alternation_rule, anchor=config.alternation_anchor)[load.key]
    return [slots[i] for i in mine]


def _year_slots(store, academic_year_id, book, section_id, config, grade) -> list[date]:
    shared = _shared_slots(store, academic_year_id, book, section_id, config, grade) if config else None
    if shared is not None:
        return shared
    return calendar_mod.teaching_slots_for_book(
        store, academic_year_id, book.id, _cadence(store, academic_year_id, book, section_id, config), section_id)


def assessments_for(store, *, school_id: str, academic_year_id: str, book_id: str,
                    section_id: Optional[str]) -> tuple[mp.Assessment, ...]:
    """The periodic assessments of a book's subject: its class's published
    papers that fall on a day the class is still taught. A paper inside an
    exam window (a summative) needs no cushion: teaching has stopped. When
    the cover engine already takes the paper's period off this section's
    subject (store.periods_held), only the revision is reserved."""
    reader = getattr(store, "exam_source", None)     # the published papers, as the cover engine reads them
    if reader is None:
        return ()
    book = store.get_book(book_id)
    grade = calendar_mod.grade_number_for_book(store, book_id)
    if book is None or grade is None:
        return ()
    days = calendar_mod.school_days(store, academic_year_id)
    away = store.periods_held(academic_year_id, section_id, book.subject_id)[0] if section_id else Counter()
    out = []
    for p in reader(school_id, academic_year_id):
        if p.get("grade") != grade or p.get("subject_id") != book.subject_id:
            continue
        if days.exam_window(p["date"], grade) is not None:
            continue
        out.append(mp.Assessment(p.get("exam_name") or "Assessment", date.fromisoformat(p["date"]),
                                 exam_already_out=away.get(p["date"], 0) > 0))
    return tuple(out)


def _reserved(slots, config: Optional[MacroConfig], assessments) -> tuple[dict, list[str]]:
    if config is None:
        return {}, []
    return mp.reserve_pa_cushions(slots, assessments, config.pa_cushion)


def reserved_slot_indexes(store, *, school_id: str, academic_year_id: str, book_id: str,
                          section_id: Optional[str], slots: list[date]) -> set[int]:
    """The indexes of `slots` (the year's periods of the subject, as
    calendar.teaching_slots_for_book gives them) that the macro plan keeps
    from lessons: buffers and PA cushions. Empty when the school has set no
    macro config for the grade, so a school that has not started using the
    macro-scheduler plans exactly as before."""
    grade = calendar_mod.grade_number_for_book(store, book_id)
    config = store.macro_config(school_id, academic_year_id, grade or SCHOOL_DEFAULT)
    if config is None:
        return set()
    assessments = assessments_for(store, school_id=school_id, academic_year_id=academic_year_id,
                                  book_id=book_id, section_id=section_id)
    reserved, _ = _reserved(slots, config, assessments)
    return {p.index for p in mp.classify_slots(slots, config.buffer, reserved) if p.kind != mp.TEACH}


def year_slots_for_book(store, *, school_id: str, academic_year_id: str, book_id: str,
                        section_id: Optional[str], periods_per_week: int) -> list[date]:
    """The subject's periods of the year, as schedule_book lays lessons on
    them: calendar.teaching_slots_for_book, except that a subject in an
    alternating group gets its turns of the group's host periods."""
    grade = calendar_mod.grade_number_for_book(store, book_id)
    config = store.macro_config(school_id, academic_year_id, grade or SCHOOL_DEFAULT)
    book = store.get_book(book_id)
    shared = _shared_slots(store, academic_year_id, book, section_id, config, grade) if (config and book) else None
    if shared is not None:
        return shared
    return calendar_mod.teaching_slots_for_book(store, academic_year_id, book_id, periods_per_week, section_id)


def plan_for_book(store, *, school_id: str, academic_year_id: str, book_id: str,
                  section_id: Optional[str]) -> BookPlan:
    """The year of one class's subject: every real period classified,
    the book's lessons laid on the teaching ones in delivery order, month
    by month. The baseline plan: it lays the whole syllabus from the year's
    first period, so pace can compare what was done with what this plan
    expected by any day. The dated lesson plan (schedule_book) is the live,
    replanned one, laid on the same teaching periods."""
    book = store.get_book(book_id)
    if book is None:
        raise ValueError("no such book")
    grade = calendar_mod.grade_number_for_book(store, book_id)
    config = store.macro_config(school_id, academic_year_id, grade or SCHOOL_DEFAULT)
    slots = _year_slots(store, academic_year_id, book, section_id, config, grade)
    assessments = assessments_for(store, school_id=school_id, academic_year_id=academic_year_id,
                                  book_id=book_id, section_id=section_id)
    reserved, warnings = _reserved(slots, config, assessments)
    plan = mp.classify_slots(slots, config.buffer if config else None, reserved)
    lessons, names, lnames, est, order, missing = _lessons_of(store, academic_year_id, book_id)
    if missing:
        verb = "has" if len(missing) == 1 else "have"
        warnings.append(f"{mp.counted(len(missing), 'part')} of the book {verb} no teaching-time estimate, "
                        "so they are not in the plan")
    shortfall = mp.lay_lessons(plan, lessons)
    if shortfall:
        lacking = sum(s.periods for s in shortfall)
        verb = "does" if len(shortfall) == 1 else "do"
        warnings.append(f"The year is {mp.counted(lacking, 'teaching period')} short of the syllabus's "
                        f"estimates; {mp.counted(len(shortfall), 'part')} of the book {verb} not fit")
    if config is None:
        warnings.append("No planning settings for this class yet, so no buffer or assessment periods are kept free")
    return BookPlan(book_id=book_id, section_id=section_id, grade_number=grade,
                    config_version=config.version if config else 0,
                    provisional=config.provisional if config else (), slots=plan,
                    months=mp.monthly_rollup(plan, names, lnames), shortfall=shortfall,
                    periods_needed=sum(est.values()), warnings=warnings, lesson_names=lnames,
                    subtopic_names=names, estimates=est, order=order)


def summative_blocks(store, academic_year_id: str, *, start: str, revision_days: int,
                     exam_days: int) -> tuple[Optional[tuple[str, str]], tuple[str, str]]:
    """((revision first day, last day) or None, (exam first day, last day)):
    `revision_days` working days just before `start` and `exam_days` working
    days from it, counted on the year's real working days (MS-8). A preview:
    the route writes them as exam windows only when the principal applies."""
    days = calendar_mod.school_days(store, academic_year_id).dates
    if start not in days:
        raise ValueError(f"{start} is not a working day in this year's calendar")
    i = days.index(start)
    if i + exam_days > len(days):
        raise ValueError("the exam runs past the year's last working day")
    if revision_days > i:
        raise ValueError(f"there are only {i} working days before {start} for {revision_days} revision days")
    exam = (days[i], days[i + exam_days - 1])
    revision = (days[i - revision_days], days[i - 1]) if revision_days else None
    return revision, exam
