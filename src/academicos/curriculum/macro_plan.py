"""The macro-scheduler (MS-1 .. MS-9, docs/plans/macro-scheduler/traceability.md):
the year of one class's subject, period by period, month by month.

Pure and deterministic: no store, no clock, no LLM. Every number it gives a
principal comes from the inputs by a rule written here, so it can be
explained and re-derived. The store-backed entry point (`plan_for_book`,
in macro_plan_store.py) hands it the one authoritative capacity the rest of
the product already uses -- calendar.teaching_slots_for_book(), which
already knows the timetable, the working days, exam windows, half days,
compensatory Saturdays and periods lost or made up -- so the macro plan and
the dated lesson plan (scheduling.schedule_book) cannot promise different
periods.

What this module adds on top of those slots:

- the school's norms and its grade-wise workload matrix, validated
  (`validate_workload`), with fractional weekly loads such as 0.5;
- sharing one timetable slot between alternating subjects over a cycle
  (`share_slots`), so 0.5 a week is one period every two weeks without
  losing or duplicating a period across holidays;
- periodic-assessment cushions (`reserve_pa_cushions`): revision and exam
  periods taken out of the subject's own periods, each slot at most once;
- the rolling buffer (`classify_slots`): N teaching periods then M buffer
  periods, the counter running across weeks, months and holidays because
  it counts the subject's real periods, not calendar weeks;
- laying the lessons and subtopics on the teaching periods in delivery
  order (`lay_lessons`), so a lesson that runs out of April's periods
  carries into June with its identity and its remaining subtopics;
- the month-by-month roll-up (`monthly_rollup`) and the pace status
  (`pace_status`).

Policies the school has not confirmed (the PA cushion's scope, the
alternation rule) are inputs with labelled provisional defaults
(docs/plans/macro-scheduler/open-questions.md); nothing here decides them.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date, timedelta
from fractions import Fraction
from typing import Iterable, Optional, Sequence

# --------------------------------------------------------------------- #
# Norms and the workload matrix (MS-2)
# --------------------------------------------------------------------- #

PERIOD_MINUTES = (30, 35, 40, 45)
MIN_DAYS, MAX_DAYS = 1, 6
MIN_PERIODS, MAX_PERIODS = 1, 22
# A fraction of a period a week must come round in a short cycle: 1/2 is one
# period every two weeks, 1/4 one every four. Longer cycles are refused: no
# school runs them and a mistyped 0.33 should be caught, not honoured.
MAX_CYCLE_WEEKS = 4


def as_load(value) -> Fraction:
    """A weekly load from what a principal types: 3, '3', 0.5, '1.5', '1/2'.
    ValueError for a negative load, or one that is not a whole number of
    periods over a cycle of at most MAX_CYCLE_WEEKS weeks."""
    try:
        f = Fraction(str(value).strip()) if not isinstance(value, Fraction) else value
    except (ValueError, ZeroDivisionError):
        raise ValueError(f"{value!r} is not a number of periods a week") from None
    if f < 0:
        raise ValueError(f"{value!r}: a weekly load cannot be negative")
    if f.denominator > MAX_CYCLE_WEEKS:
        raise ValueError(
            f"{value!r} periods a week does not come round in a cycle of {MAX_CYCLE_WEEKS} weeks or "
            f"fewer; use whole periods or halves, thirds or quarters (0.5 is one period every two weeks)")
    return f


@dataclass(frozen=True)
class Norms:
    """How a grade's week runs. School-wide defaults, overridable per grade."""
    working_days_per_week: int
    periods_per_day: int
    period_minutes: int

    @property
    def weekly_periods(self) -> int:
        return self.working_days_per_week * self.periods_per_day


@dataclass(frozen=True)
class SubjectLoad:
    """One row of the workload matrix: a subject or activity's weekly load
    in one grade. `share_group` names the alternating subjects that take
    turns in the same timetable periods (FL and RA at 0.5 each share one
    period a week); `daily_cap` is the most periods of it in one day."""
    key: str
    name: str
    periods_per_week: Fraction
    daily_cap: Optional[int] = None
    share_group: Optional[str] = None
    kind: str = "subject"            # subject | activity


@dataclass(frozen=True)
class Issue:
    level: str                       # error | warning
    code: str
    message: str
    subjects: tuple[str, ...] = ()


def _fmt(f: Fraction) -> str:
    return str(f.numerator) if f.denominator == 1 else f"{float(f):g}"


def validate_norms(n: Norms) -> list[Issue]:
    out = []
    if not MIN_DAYS <= n.working_days_per_week <= MAX_DAYS:
        out.append(Issue("error", "days_per_week",
                         f"working days a week must be {MIN_DAYS} to {MAX_DAYS}, not {n.working_days_per_week}"))
    if not MIN_PERIODS <= n.periods_per_day <= MAX_PERIODS:
        out.append(Issue("error", "periods_per_day",
                         f"periods a day must be {MIN_PERIODS} to {MAX_PERIODS}, not {n.periods_per_day}"))
    if n.period_minutes not in PERIOD_MINUTES:
        out.append(Issue("error", "period_minutes",
                         f"a period is {', '.join(map(str, PERIOD_MINUTES))} minutes, not {n.period_minutes}"))
    return out


def weekly_slots(loads: Sequence[SubjectLoad]) -> dict[str, int]:
    """The timetable periods a week each subject, or each share group, holds:
    a subject alone holds its load (rounded up: 1.5 needs two periods in the
    weeks it meets twice); a share group holds the sum of its members."""
    out: dict[str, Fraction] = {}
    for s in loads:
        k = f"group:{s.share_group}" if s.share_group else s.key
        out[k] = out.get(k, Fraction(0)) + s.periods_per_week
    return {k: -(-v.numerator // v.denominator) for k, v in out.items()}


def validate_workload(norms: Norms, loads: Sequence[SubjectLoad]) -> list[Issue]:
    """Everything that makes a grade's matrix impossible (errors) or worth a
    second look (warnings), each in words a principal can act on."""
    out = validate_norms(norms)
    seen: set[str] = set()
    for s in loads:
        if s.key in seen:
            out.append(Issue("error", "duplicate", f"{s.name} is listed twice", (s.key,)))
        seen.add(s.key)
    groups: dict[str, list[SubjectLoad]] = OrderedDict()
    for s in loads:
        if s.share_group:
            groups.setdefault(s.share_group, []).append(s)
        elif s.periods_per_week.denominator != 1:
            out.append(Issue(
                "error", "fraction_needs_partner",
                f"{s.name} has {_fmt(s.periods_per_week)} periods a week; a part period needs a partner "
                f"subject that takes the other turns (put both in the same alternating group)", (s.key,)))
        if s.daily_cap is not None:
            if s.daily_cap < 1:
                out.append(Issue("error", "daily_cap", f"{s.name}'s daily limit must be at least 1", (s.key,)))
            elif s.daily_cap > norms.periods_per_day:
                out.append(Issue("error", "daily_cap",
                                 f"{s.name}'s daily limit ({s.daily_cap}) is more than the "
                                 f"{norms.periods_per_day} periods in a day", (s.key,)))
            else:
                need = -(-s.periods_per_week.numerator // s.periods_per_week.denominator)
                most = s.daily_cap * norms.working_days_per_week
                if need > most:
                    out.append(Issue(
                        "error", "daily_cap_infeasible",
                        f"{s.name} needs {need} periods a week but at most {s.daily_cap} a day over "
                        f"{norms.working_days_per_week} days is {most}; raise the daily limit to "
                        f"{-(-need // norms.working_days_per_week)} or lower the weekly load", (s.key,)))
    for g, members in groups.items():
        total = sum((m.periods_per_week for m in members), Fraction(0))
        names = tuple(m.key for m in members)
        if len(members) < 2:
            out.append(Issue("warning", "group_of_one",
                             f"the alternating group {g} has only {members[0].name}", names))
        if total.denominator != 1:
            out.append(Issue(
                "error", "group_not_whole",
                f"the alternating group {g} adds up to {_fmt(total)} periods a week; its subjects take "
                f"turns in whole periods, so the group must add up to a whole number", names))
    total = sum((s.periods_per_week for s in loads), Fraction(0))
    cap = norms.weekly_periods
    if total > cap:
        out.append(Issue("error", "over_capacity",
                         f"the subjects need {_fmt(total)} periods a week but the week has {cap} "
                         f"({norms.working_days_per_week} days x {norms.periods_per_day} periods); "
                         f"remove {_fmt(total - cap)} or add periods"))
    elif total < cap:
        out.append(Issue("warning", "under_capacity",
                         f"{_fmt(cap - total)} of the week's {cap} periods have no subject"))
    return out


# --------------------------------------------------------------------- #
# Alternating subjects over a cycle (MS-3)
# --------------------------------------------------------------------- #

OCCURRENCE, CALENDAR_WEEK = "occurrence", "calendar_week"
ALTERNATION_RULES = (OCCURRENCE, CALENDAR_WEEK)


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _turns(members: Sequence[tuple[str, Fraction]], n: int) -> list[str]:
    """n turns between members in proportion to their loads, by largest
    credit (ties to the earlier member), so 0.5/0.5 runs A, B, A, B and
    1/0.5/0.5 runs A, B, A, C, ...; each member's count after any number of
    turns is within one of its exact share."""
    total = sum(f for _, f in members)
    if total <= 0:
        return []
    credit = [Fraction(0)] * len(members)
    out = []
    for _ in range(n):
        for i, (_, f) in enumerate(members):
            credit[i] += f / total
        best = max(range(len(members)), key=lambda i: (credit[i], -i))
        credit[best] -= 1
        out.append(members[best][0])
    return out


def share_slots(slots: Sequence[date], members: Sequence[tuple[str, Fraction]], *,
                rule: str = OCCURRENCE, anchor: Optional[date] = None) -> dict[str, list[int]]:
    """The indexes of `slots` (the shared timetable periods, in order) that
    each member takes.

    `occurrence` (the provisional default): members take turns period by
    period as the periods really happen, so a holiday week delays a turn and
    never loses one. `calendar_week`: the turn belongs to the calendar week
    counted from `anchor` (the first Monday of the cycle), so a week with no
    shared period loses that week's turn -- the rule some schools print on
    the timetable ("week A / week B")."""
    if rule not in ALTERNATION_RULES:
        raise ValueError(f"alternation rule must be one of {', '.join(ALTERNATION_RULES)}")
    out: dict[str, list[int]] = {k: [] for k, _ in members}
    if not slots or not members:
        return out
    if rule == OCCURRENCE:
        for i, who in enumerate(_turns(members, len(slots))):
            out[who].append(i)
        return out
    start = _monday(anchor or slots[0])
    weeks = [(_monday(d) - start).days // 7 for d in slots]
    if min(weeks) < 0:
        raise ValueError("the alternation anchor is after the first shared period")
    order = _turns(members, max(weeks) + 1)
    for i, w in enumerate(weeks):
        out[order[w]].append(i)
    return out


# --------------------------------------------------------------------- #
# Slots: PA cushions and the rolling buffer (MS-5, MS-8)
# --------------------------------------------------------------------- #

TEACH, BUFFER, PA_REVISION, PA_EXAM = "teach", "buffer", "pa_revision", "pa_exam"


@dataclass(frozen=True)
class BufferPolicy:
    """`teach` teaching periods, then `buffer` buffer periods, repeating."""
    teach: int = 5
    buffer: int = 1

    def __post_init__(self):
        if self.teach < 1 or self.buffer < 0:
            raise ValueError("a buffer rule is at least 1 teaching period then 0 or more buffer periods")


@dataclass(frozen=True)
class PaCushion:
    """Periods a periodic assessment takes from a subject's own periods:
    `revision` before the paper and `exam` for the paper itself."""
    revision: int = 1
    exam: int = 1


@dataclass(frozen=True)
class Assessment:
    label: str
    on: date          # the day the subject's paper is written
    # The paper's own period is already off the subject's periods (the
    # calendar's exam window, or the cover engine's "class sitting a paper",
    # took it): only the revision is reserved, so it is not counted twice.
    exam_already_out: bool = False


@dataclass
class SlotPlan:
    """One period of the subject's year, in order."""
    index: int
    on: date
    kind: str                       # teach | buffer | pa_revision | pa_exam
    label: Optional[str] = None     # the assessment, for pa_* periods
    subtopic_id: Optional[str] = None
    lesson_id: Optional[str] = None


def reserve_pa_cushions(slots: Sequence[date], assessments: Iterable[Assessment],
                        cushion: PaCushion) -> tuple[dict[int, tuple[str, str]], list[str]]:
    """{slot index: (pa_revision | pa_exam, label)} and warnings.

    The paper takes the subject's last period on or before its day; revision
    the periods just before that. A period is taken once: two assessments
    close together take different periods, never the same one twice. An
    assessment with too few periods before it is reported, not silently
    shortened."""
    taken: dict[int, tuple[str, str]] = {}
    warnings: list[str] = []
    for a in sorted(assessments, key=lambda a: (a.on, a.label)):
        exam = 0 if a.exam_already_out else cushion.exam
        free = [i for i, d in enumerate(slots) if (d < a.on if a.exam_already_out else d <= a.on)
                and i not in taken]
        want = exam + cushion.revision
        if len(free) < want:
            warnings.append(f"{a.label} on {a.on.isoformat()}: the subject has {counted(len(free), 'free period')} "
                            f"before it and the cushion needs {want}")
        chosen = free[-want:] if want else []
        n_rev = max(0, len(chosen) - exam)
        for j, i in enumerate(chosen):
            taken[i] = (PA_REVISION if j < n_rev else PA_EXAM, a.label)
    return taken, warnings


def classify_slots(slots: Sequence[date], buffer: Optional[BufferPolicy],
                   reserved: dict[int, tuple[str, str]]) -> list[SlotPlan]:
    """Every period of the year as teaching, buffer or assessment.

    The buffer counter counts the subject's own periods that are not
    reserved, from the year's first period to its last. It is never reset:
    not at a week, a month, a holiday or an exam, so 5 teaching + 1 buffer
    gives a buffer every sixth free period however the weeks fall."""
    out = []
    counter = 0
    cycle = (buffer.teach + buffer.buffer) if buffer else 0
    for i, d in enumerate(slots):
        if i in reserved:
            kind, label = reserved[i]
            out.append(SlotPlan(i, d, kind, label))
            continue
        kind = TEACH
        if buffer and buffer.buffer and counter % cycle >= buffer.teach:
            kind = BUFFER
        counter += 1
        out.append(SlotPlan(i, d, kind))
    return out


# --------------------------------------------------------------------- #
# Lessons on the teaching periods; carryover (MS-4, MS-7)
# --------------------------------------------------------------------- #

@dataclass(frozen=True)
class SubtopicNeed:
    subtopic_id: str
    name: str
    periods: int                    # estimated periods still to teach


@dataclass(frozen=True)
class LessonNeed:
    lesson_id: str                  # the chapter
    name: str
    subtopics: tuple[SubtopicNeed, ...]

    @property
    def periods(self) -> int:
        return sum(s.periods for s in self.subtopics)


def lay_lessons(plan: list[SlotPlan], lessons: Sequence[LessonNeed]) -> list[SubtopicNeed]:
    """Puts each subtopic's periods on the next teaching periods, in delivery
    order, writing into `plan`. Returns the subtopics (with the periods they
    still lack) that the year's teaching periods could not hold: nothing is
    dropped silently. A lesson that runs out of one month's periods simply
    continues on the next teaching period, whatever month that is, so its
    identity and order carry across a vacation."""
    teach = (p for p in plan if p.kind == TEACH)
    short: list[SubtopicNeed] = []
    for lesson in lessons:
        for st in lesson.subtopics:
            placed = 0
            for slot in teach:
                slot.subtopic_id, slot.lesson_id = st.subtopic_id, lesson.lesson_id
                placed += 1
                if placed == st.periods:
                    break
            if placed < st.periods:
                short.append(SubtopicNeed(st.subtopic_id, st.name, st.periods - placed))
    return short


@dataclass
class MonthLesson:
    lesson_id: str
    name: str
    periods: int                    # its periods in this month
    total_periods: int              # its periods in the whole plan
    first_subtopic: str
    last_subtopic: str
    continues_from: Optional[str] = None   # the month it began in, when not this one
    continues_into: Optional[str] = None   # the month it carries into


@dataclass
class MonthPlan:
    month: str                      # YYYY-MM
    periods: int = 0                # every period of the subject this month
    teaching: int = 0
    buffer: int = 0
    pa_revision: int = 0
    pa_exam: int = 0
    unused_teaching: int = 0        # teaching periods with nothing left to teach
    lessons: list[MonthLesson] = field(default_factory=list)


# Shown in place of an internal id when the book has no name for a chapter or part.
UNNAMED_LESSON, UNNAMED_PART = "Unnamed chapter", "Unnamed part"


def counted(count: int, noun: str) -> str:
    """'1 period', '2 periods': readable counts for the principal's screens."""
    return f"{count} {noun}{'' if count == 1 else 's'}"


def monthly_rollup(plan: Sequence[SlotPlan], names: dict[str, str],
                   lesson_names: dict[str, str]) -> list[MonthPlan]:
    """The plan month by month, with each lesson's periods in the month, its
    subtopic range there, and where it continues from or into."""
    months: "OrderedDict[str, MonthPlan]" = OrderedDict()
    spans: dict[str, list[str]] = {}
    total: dict[str, int] = {}
    per: "OrderedDict[tuple[str, str], list[SlotPlan]]" = OrderedDict()
    for p in plan:
        m = p.on.strftime("%Y-%m")
        mp = months.setdefault(m, MonthPlan(m))
        mp.periods += 1
        if p.kind == TEACH:
            mp.teaching += 1
            if p.lesson_id is None:
                mp.unused_teaching += 1
        elif p.kind == BUFFER:
            mp.buffer += 1
        elif p.kind == PA_REVISION:
            mp.pa_revision += 1
        else:
            mp.pa_exam += 1
        if p.lesson_id:
            per.setdefault((m, p.lesson_id), []).append(p)
            total[p.lesson_id] = total.get(p.lesson_id, 0) + 1
            ms = spans.setdefault(p.lesson_id, [])
            if not ms or ms[-1] != m:
                ms.append(m)
    for (m, lid), slots in per.items():
        ms = spans[lid]
        k = ms.index(m)
        months[m].lessons.append(MonthLesson(
            lesson_id=lid, name=lesson_names.get(lid) or UNNAMED_LESSON, periods=len(slots),
            total_periods=total[lid],
            first_subtopic=names.get(slots[0].subtopic_id) or UNNAMED_PART,
            last_subtopic=names.get(slots[-1].subtopic_id) or UNNAMED_PART,
            continues_from=ms[0] if k > 0 else None,
            continues_into=ms[k + 1] if k + 1 < len(ms) else None))
    return list(months.values())


# --------------------------------------------------------------------- #
# Pace (MS-14)
# --------------------------------------------------------------------- #

ON_TRACK, USING_BUFFER, BEHIND = "on_track", "using_buffer", "behind"


@dataclass(frozen=True)
class Pace:
    status: str
    expected_periods: int           # teaching the plan put before today
    done_periods: int               # teaching actually recorded, in estimate periods
    lag: int                        # expected - done; negative is ahead
    buffer_planned: int
    buffer_elapsed: int
    buffer_remaining: int
    explanation: str
    action: Optional[str] = None


def pace_status(plan: Sequence[SlotPlan], *, today: date, done_periods: int,
                until: Optional[date] = None) -> Pace:
    """On track, using buffer or behind, from the work done against the
    plan's teaching up to today, and the buffer periods left to absorb the
    difference (up to `until`, the next locked exam syllabus, when given;
    else the year's end).

    - on_track: the work done is at least what the plan expected by today.
    - using_buffer: it is behind, by no more than the buffer periods left;
      the buffers will absorb it if nothing else slips.
    - behind: it is behind by more than the buffers left can absorb; the
      remaining plan needs recalculating (or more periods)."""
    expected = sum(1 for p in plan if p.kind == TEACH and p.lesson_id and p.on < today)
    planned = sum(1 for p in plan if p.kind == BUFFER)
    elapsed = sum(1 for p in plan if p.kind == BUFFER and p.on < today)
    remaining = sum(1 for p in plan if p.kind == BUFFER and p.on >= today
                    and (until is None or p.on <= until))
    lag = expected - done_periods
    if lag <= 0:
        return Pace(ON_TRACK, expected, done_periods, lag, planned, elapsed, remaining,
                    f"{counted(done_periods, 'period')} of teaching done; the plan expected {expected} by today")
    if lag <= remaining:
        return Pace(USING_BUFFER, expected, done_periods, lag, planned, elapsed, remaining,
                    f"{counted(lag, 'period')} behind the plan; {counted(remaining, 'buffer period')} "
                    f"{'is' if remaining == 1 else 'are'} left to absorb it",
                    "Use the coming buffer periods to catch up.")
    return Pace(BEHIND, expected, done_periods, lag, planned, elapsed, remaining,
                f"{counted(lag, 'period')} behind the plan and only {counted(remaining, 'buffer period')} "
                f"{'is' if remaining == 1 else 'are'} left",
                "Recalculate the remaining plan, or find extra periods.")
