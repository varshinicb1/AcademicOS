"""HTTP routes for the macro-scheduler (MS-1 .. MS-9, MS-14).

Settings are read by staff and saved by the principal or a calendar admin;
every save is audited with the version it replaced. The plan of a class's
subject is the principal's, a reports admin's for the class, or the class's
own teacher's. Every read and write is scoped to the caller's school, taken
from the signed-in user, never from the request."""
from __future__ import annotations

import json
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from ..assessment.auth_routes import holds, require_admin, require_staff
from ..assessment.users import User
from . import macro_plan as mp
from . import macro_plan_store as ms
from . import routes as cr
from .schemas import Camel, CamelRequest

router = APIRouter(prefix="/api/v1/curriculum/macro")


# ----------------------------------------------------------- shapes

class NormsBody(CamelRequest):
    working_days_per_week: int = Field(ge=mp.MIN_DAYS, le=mp.MAX_DAYS)
    periods_per_day: int = Field(ge=mp.MIN_PERIODS, le=mp.MAX_PERIODS)
    period_minutes: int


class SubjectBody(CamelRequest):
    name: str = Field(min_length=1, max_length=60)
    periods_per_week: str = Field(min_length=1, max_length=8)     # "3", "0.5", "1/2"
    daily_cap: Optional[int] = Field(default=None, ge=1, le=mp.MAX_PERIODS)
    share_group: Optional[str] = Field(default=None, max_length=30)
    kind: Literal["subject", "activity"] = "subject"


class BufferBody(CamelRequest):
    teach: int = Field(ge=1, le=50)
    buffer: int = Field(ge=0, le=10)


class PaCushionBody(CamelRequest):
    revision: int = Field(ge=0, le=10)
    exam: int = Field(ge=0, le=5)


class SummativeBody(CamelRequest):
    revision_days: int = Field(ge=0, le=30)
    exam_days: int = Field(ge=1, le=30)


class AlternationBody(CamelRequest):
    rule: Literal["occurrence", "calendar_week"] = "occurrence"
    anchor: Optional[str] = None


class MacroConfigBody(CamelRequest):
    """Leave a policy out (null) to use its provisional default, which the
    response names in `provisional` until the school confirms its own."""
    norms: NormsBody
    subjects: list[SubjectBody] = Field(default_factory=list, max_length=40)
    share_hosts: dict[str, str] = Field(default_factory=dict)
    buffer: Optional[BufferBody] = None
    pa_cushion: Optional[PaCushionBody] = None
    summative: Optional[SummativeBody] = None
    alternation: Optional[AlternationBody] = None


class SaveSettingsRequest(CamelRequest):
    grade: int = Field(ge=0, le=12)            # 0: the school's default for every grade
    expected_version: int = Field(ge=0)
    config: MacroConfigBody


class CheckSettingsRequest(CamelRequest):
    config: MacroConfigBody


class IssueResponse(Camel):
    level: str
    code: str
    message: str
    subjects: list[str] = []


class VersionResponse(Camel):
    version: int
    created_by: str
    created_at: str
    sha256: str


class SettingsResponse(Camel):
    grade: int
    inherited_from: Optional[int] = None       # the grade whose settings apply (0: the school default)
    version: int = 0                           # this grade's own version; 0 when it has none
    config: Optional[dict] = None
    provisional: list[str] = []
    provisional_defaults: dict
    issues: list[IssueResponse] = []
    weekly_periods: Optional[int] = None
    allocated_periods: Optional[str] = None
    versions: list[VersionResponse] = []


class CheckResponse(Camel):
    ok: bool
    issues: list[IssueResponse]
    weekly_periods: int
    allocated_periods: str
    slots: dict[str, int]


class MonthDaysResponse(Camel):
    month: str
    calendar_days: int
    weekly_offs: int
    holidays: int
    exam_days: int
    working_days: int
    teaching_days: int
    half_days: int
    compensatory_days: int
    events: int


class CalendarSummaryResponse(Camel):
    academic_year_id: str
    grade: Optional[int]
    months: list[MonthDaysResponse]
    calendar_days: int
    working_days: int
    teaching_days: int
    working_days_per_week: Optional[int] = None
    effective_weeks: Optional[float] = None    # teaching days / the grade's working days a week


class MonthLessonResponse(Camel):
    lesson_id: str
    name: str
    periods: int
    total_periods: int
    first_subtopic: str
    last_subtopic: str
    continues_from: Optional[str] = None
    continues_into: Optional[str] = None


class MonthPlanResponse(Camel):
    month: str
    periods: int
    teaching: int
    buffer: int
    pa_revision: int
    pa_exam: int
    unused_teaching: int
    lessons: list[MonthLessonResponse]


class ShortfallResponse(Camel):
    subtopic_id: str
    name: str
    periods: int


class PaceResponse(Camel):
    status: str
    expected_periods: int
    done_periods: int
    lag: int
    buffer_planned: int
    buffer_elapsed: int
    buffer_remaining: int
    explanation: str
    action: Optional[str] = None


class PlanResponse(Camel):
    book_id: str
    section_id: Optional[str]
    grade: Optional[int]
    config_version: int
    provisional: list[str]
    periods: int
    teaching_periods: int
    buffer_periods: int
    pa_periods: int
    periods_needed: int
    months: list[MonthPlanResponse]
    shortfall: list[ShortfallResponse]
    warnings: list[str]
    pace: PaceResponse


class SummativeRequest(CamelRequest):
    label: str = Field(min_length=1, max_length=60)
    start: str
    grades: Optional[list[int]] = None
    revision_days: Optional[int] = Field(default=None, ge=0, le=30)
    exam_days: Optional[int] = Field(default=None, ge=1, le=30)
    apply: bool = False


class BlockResponse(Camel):
    label: str
    start: str
    end: str


class SummativeResponse(Camel):
    revision: Optional[BlockResponse]
    exam: BlockResponse
    applied: bool
    revision_days: int
    exam_days: int


# ----------------------------------------------------------- helpers

def _year(user: User, academic_year_id: Optional[str]):
    store = cr._require()
    if academic_year_id:
        year = store.get_academic_year(academic_year_id)
        if year is None:
            raise HTTPException(404, "academic year not found")
        if year.school_id != user.school_id:
            raise HTTPException(403, "this academic year belongs to a different school")
        return store, year
    today = cr._school_today().isoformat()
    year = next((y for y in store.academic_years_for_school(user.school_id)
                 if y.start_date <= today <= y.end_date), None)
    if year is None:
        raise HTTPException(404, "no academic year covers today; set up this year's classes first")
    return store, year


def _issues(config_json: dict) -> tuple[list[mp.Issue], Optional[ms.MacroConfig]]:
    try:
        c = ms.from_json(config_json)
    except (ValueError, KeyError) as e:
        return [mp.Issue("error", "invalid", str(e))], None
    return mp.validate_workload(c.norms, c.subjects), c


def _issue_out(i: mp.Issue) -> IssueResponse:
    return IssueResponse(level=i.level, code=i.code, message=i.message, subjects=list(i.subjects))


def _config_json(body: MacroConfigBody) -> dict:
    return json.loads(body.model_dump_json(by_alias=True, exclude_none=True))


def _settings(store, school_id: str, year_id: str, grade: int) -> SettingsResponse:
    own = store.macro_config_row(school_id, year_id, grade)
    applied = store.macro_config(school_id, year_id, grade)
    raw = json.loads(own["config_json"]) if own else None
    if raw is None and applied is not None:
        r = store.macro_config_row(school_id, year_id, applied.grade_number)
        raw = json.loads(r["config_json"]) if r else None
    issues, c = _issues(raw) if raw else ([], None)
    total = sum((s.periods_per_week for s in c.subjects), mp.Fraction(0)) if c else None
    return SettingsResponse(
        grade=grade, inherited_from=applied.grade_number if applied else None,
        version=int(own["version"]) if own else 0, config=raw,
        provisional=list(applied.provisional) if applied else [],
        provisional_defaults=ms.PROVISIONAL_DEFAULTS, issues=[_issue_out(i) for i in issues],
        weekly_periods=c.norms.weekly_periods if c else None,
        allocated_periods=mp._fmt(total) if total is not None else None,
        versions=[VersionResponse(version=v["version"], created_by=v["created_by"], created_at=v["created_at"],
                                  sha256=v["sha256"])
                  for v in store.macro_config_versions(school_id, year_id, grade)])


def _may_plan(store, user: User, section_id: Optional[str], book) -> bool:
    if user.role == "principal":
        return True
    subject = store.get_subject(book.subject_id)
    grade = store.get_grade(subject.grade_id) if subject else None
    if holds(user, "reports", grade=grade.number if grade else None, section_id=section_id,
             subject_id=book.subject_id):
        return True
    if section_id is None:
        return book.id in {a.book_id for a in store.assignments_for_teacher(user.id)}
    alloc = store.allocation_for(section_id, book.subject_id)
    return alloc is not None and (alloc.teacher_id == user.id or alloc.co_teacher_id == user.id)


def done_periods(store, academic_year_id: str, book_id: str, section_id: Optional[str],
                 estimates: dict[str, int]) -> int:
    """Teaching actually recorded, in estimate periods. Per subtopic: its
    whole estimate when signed off as done (MS-13); otherwise the larger of
    the periods the teacher reported and its completed lessons; never more
    than its estimate (a re-taught period covers no new ground)."""
    from collections import Counter
    lessons = Counter(l.subtopic_id for l in store.scheduled_lessons_for_book(academic_year_id, book_id, section_id)
                      if l.status == "completed")
    progress = store.subtopic_progress(section_id, book_id) if section_id else {}
    total = 0
    for sid in set(lessons) | set(progress):
        est = estimates.get(sid)
        if est is None:
            continue
        p = progress.get(sid)
        if p is not None and p.status == "completed":
            total += est
        elif p is not None and p.status == "deferred":
            continue
        else:
            total += min(est, max(lessons[sid], p.periods_used if p else 0))
    return total


def plan_response(store, user: User, year, book_id: str, section_id: Optional[str]) -> PlanResponse:
    book = store.get_book(book_id)
    if book is None:
        raise HTTPException(404, "book not found")
    if store.school_id_for_book(book_id) != user.school_id:
        raise HTTPException(403, "this book belongs to a different school")
    if section_id is not None:
        section = store.get_section(section_id)
        if section is None:
            raise HTTPException(404, "section not found")
        if section.school_id != user.school_id:
            raise HTTPException(403, "this section belongs to a different school")
        if store.get_subject(book.subject_id).grade_id != section.grade_id:
            raise HTTPException(422, "this book is not taught in that section's class")
    if not _may_plan(store, user, section_id, book):
        raise HTTPException(403, "only this class's teacher, a reports admin or the principal can see its plan")
    try:
        plan = ms.plan_for_book(store, school_id=user.school_id, academic_year_id=year.id, book_id=book_id,
                                section_id=section_id)
    except ValueError as e:
        raise HTTPException(422, str(e))
    pace = mp.pace_status(plan.slots, today=cr._school_today(),
                          done_periods=done_periods(store, year.id, book_id, section_id, plan.estimates))
    counts = plan.counts
    return PlanResponse(
        book_id=book_id, section_id=section_id, grade=plan.grade_number, config_version=plan.config_version,
        provisional=list(plan.provisional), periods=len(plan.slots), teaching_periods=counts[mp.TEACH],
        buffer_periods=counts[mp.BUFFER], pa_periods=counts[mp.PA_REVISION] + counts[mp.PA_EXAM],
        periods_needed=plan.periods_needed,
        months=[MonthPlanResponse(month=m.month, periods=m.periods, teaching=m.teaching, buffer=m.buffer,
                                  pa_revision=m.pa_revision, pa_exam=m.pa_exam, unused_teaching=m.unused_teaching,
                                  lessons=[MonthLessonResponse(**vars(l)) for l in m.lessons])
                for m in plan.months],
        shortfall=[ShortfallResponse(subtopic_id=s.subtopic_id, name=s.name, periods=s.periods)
                   for s in plan.shortfall],
        warnings=plan.warnings, pace=PaceResponse(**vars(pace)))


# ----------------------------------------------------------- routes

@router.get("/settings", response_model=SettingsResponse)
def get_settings(grade: int = Query(default=0, ge=0, le=12), academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                 current: User = Depends(require_staff)) -> SettingsResponse:
    """A grade's planning settings (its own, else the school default it
    inherits), their check, and their version history."""
    store, year = _year(current, academic_year_id)
    return _settings(store, current.school_id, year.id, grade)


@router.post("/settings/check", response_model=CheckResponse)
def check_settings(req: CheckSettingsRequest, principal: User = Depends(require_admin("calendar"))) -> CheckResponse:
    """The preview: every issue with the settings, without saving them."""
    raw = _config_json(req.config)
    issues, c = _issues(raw)
    return CheckResponse(ok=not any(i.level == "error" for i in issues), issues=[_issue_out(i) for i in issues],
                         weekly_periods=c.norms.weekly_periods if c else 0,
                         allocated_periods=mp._fmt(sum((s.periods_per_week for s in c.subjects), mp.Fraction(0)))
                         if c else "0",
                         slots=mp.weekly_slots(c.subjects) if c else {})


@router.put("/settings", response_model=SettingsResponse)
def save_settings(req: SaveSettingsRequest, academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                  principal: User = Depends(require_admin("calendar"))) -> SettingsResponse:
    """Save a grade's settings as a new version. Refused (422) with the
    reasons when they cannot work, and (409) when someone saved after the
    version this edit started from. Audited with the old and new version."""
    from ..assessment.audit_log import get_audit_log
    store, year = _year(principal, academic_year_id)
    if req.grade and req.grade not in {g.number for g in store.grades_for_year(year.id)}:
        raise HTTPException(422, f"class {req.grade} is not set up this year")
    raw = _config_json(req.config)
    issues, _ = _issues(raw)
    errors = [i.message for i in issues if i.level == "error"]
    if errors:
        raise HTTPException(422, "; ".join(errors))
    try:
        version = store.save_macro_config(principal.school_id, year.id, req.grade, raw,
                                          expected_version=req.expected_version, updated_by=principal.id)
    except ms.ConfigConflict as e:
        raise HTTPException(409, str(e))
    get_audit_log(cr._cfg.data_root).append(
        "macro_settings_saved", actor=principal.id,
        details={"schoolId": principal.school_id, "academicYearId": year.id, "grade": req.grade,
                 "fromVersion": req.expected_version, "toVersion": version})
    return _settings(store, principal.school_id, year.id, req.grade)


@router.get("/calendar-summary", response_model=CalendarSummaryResponse)
def calendar_summary(grade: Optional[int] = Query(default=None, ge=1, le=12), academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                     current: User = Depends(require_staff)) -> CalendarSummaryResponse:
    """The year month by month: calendar days, offs, holidays, exam days,
    working and teaching days, each day counted once."""
    store, year = _year(current, academic_year_id)
    try:
        months = ms.monthly_days(store, year.id, grade)
    except ValueError as e:
        raise HTTPException(404, str(e))
    config = store.macro_config(current.school_id, year.id, grade or ms.SCHOOL_DEFAULT)
    teaching = sum(m.teaching_days for m in months)
    per_week = config.norms.working_days_per_week if config else None
    return CalendarSummaryResponse(
        academic_year_id=year.id, grade=grade, months=[MonthDaysResponse(**vars(m)) for m in months],
        calendar_days=sum(m.calendar_days for m in months), working_days=sum(m.working_days for m in months),
        teaching_days=teaching, working_days_per_week=per_week,
        effective_weeks=round(teaching / per_week, 1) if per_week else None)


@router.get("/plan", response_model=PlanResponse)
def get_plan(book_id: str = Query(alias="bookId"),
             section_id: Optional[str] = Query(default=None, alias="sectionId"), academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
             current: User = Depends(require_staff)) -> PlanResponse:
    """The year of one class's subject, month by month: teaching, buffer and
    assessment periods, each lesson's periods and where it carries over, what
    does not fit, and the pace against it."""
    store, year = _year(current, academic_year_id)
    return plan_response(store, current, year, book_id, section_id)


@router.post("/summative-blocks", response_model=SummativeResponse)
def summative_blocks(req: SummativeRequest, academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                     principal: User = Depends(require_admin("calendar"))) -> SummativeResponse:
    """The revision and exam days of a summative, counted on working days
    from its first exam day (MS-8). `apply` false is the preview; true writes
    them to the calendar as exam windows, which stop the classes' teaching
    and re-lay the plans they touch. Audited."""
    from ..assessment.audit_log import get_audit_log
    store, year = _year(principal, academic_year_id)
    config = store.macro_config(principal.school_id, year.id, (req.grades or [0])[0] if req.grades and
                                len(req.grades) == 1 else ms.SCHOOL_DEFAULT)
    rev_days = req.revision_days if req.revision_days is not None else (
        config.summative_revision_days if config else ms.PROVISIONAL_DEFAULTS["summative"]["revisionDays"])
    exam_days = req.exam_days if req.exam_days is not None else (
        config.summative_exam_days if config else ms.PROVISIONAL_DEFAULTS["summative"]["examDays"])
    try:
        date.fromisoformat(req.start)
        revision, exam = ms.summative_blocks(store, year.id, start=req.start, revision_days=rev_days,
                                             exam_days=exam_days)
    except ValueError as e:
        raise HTTPException(422, str(e))
    year_grades = {g.number for g in store.grades_for_year(year.id)}
    if req.grades and not set(req.grades) <= year_grades:
        raise HTTPException(422, "some of those classes are not set up this year")
    blocks = ([(f"{req.label} revision", revision)] if revision else []) + [(req.label, exam)]
    if req.apply:
        cal = store.get_calendar_for_year(year.id)
        for label, (start, end) in blocks:
            cr.declare_holiday(store, year, cal, date=start, label=label, kind="exam_window",
                               end_date=end if end != start else None, principal=principal,
                               grades=sorted(req.grades) if req.grades else None)
        get_audit_log(cr._cfg.data_root).append(
            "macro_summative_blocked", actor=principal.id,
            details={"schoolId": principal.school_id, "academicYearId": year.id, "label": req.label,
                     "grades": req.grades, "blocks": [[l, s, e] for l, (s, e) in blocks]})
    return SummativeResponse(
        revision=BlockResponse(label=f"{req.label} revision", start=revision[0], end=revision[1]) if revision else None,
        exam=BlockResponse(label=req.label, start=exam[0], end=exam[1]), applied=req.apply,
        revision_days=rev_days, exam_days=exam_days)


# ----------------------------------------------------------- calendar import (MS-1)

class CalendarReadRequest(CamelRequest):
    """The calendar as text (pasted, or a CSV), an Excel workbook (.xlsx, base64: its first sheet, a row a line),
    or a PDF (base64: a month-grid calendar's lists are read with their months, any other PDF as plain text)."""
    text: Optional[str] = Field(default=None, max_length=200_000)
    xlsx: Optional[str] = Field(default=None, max_length=3_000_000)
    pdf: Optional[str] = Field(default=None, max_length=8_000_000)


class CalendarProposalOut(Camel):
    line: int
    source: str
    date: Optional[str] = None
    end_date: Optional[str] = None
    label: str
    kind: Optional[str] = None
    last_period: Optional[int] = None
    timetable_weekday: Optional[int] = None
    grades: Optional[list[int]] = None
    confidence: str
    include: bool
    issues: list[str]
    notes: list[str]


class CalendarReadResponse(Camel):
    academic_year_id: str
    year_start: str
    year_end: str
    proposals: list[CalendarProposalOut]
    ready: int            # entries the reader would add as they stand
    need_a_fix: int       # entries with something to fix first
    left_out: int         # already there, or not a calendar block


class CalendarEntryBody(CamelRequest):
    date: str = Field(max_length=10)
    end_date: Optional[str] = Field(default=None, max_length=10)
    label: str = Field(min_length=1, max_length=120)
    kind: str = Field(max_length=30)
    last_period: Optional[int] = Field(default=None, ge=1, le=20)
    timetable_weekday: Optional[int] = Field(default=None, ge=0, le=6)
    grades: Optional[list[int]] = Field(default=None, max_length=12)


class CalendarApplyRequest(CamelRequest):
    entries: list[CalendarEntryBody] = Field(min_length=1, max_length=400)


class CalendarApplyResponse(Camel):
    added: int
    already_there: int
    labels: list[str]


def _calendar_lines(req: CalendarReadRequest) -> tuple[str, bool]:
    """The calendar as lines, and whether it was read from a scan."""
    if sum(x is not None for x in (req.text, req.xlsx, req.pdf)) != 1:
        raise HTTPException(422, "send the calendar as text, an Excel file or a PDF, one of the three")
    if req.text is not None:
        return req.text, False
    import base64
    import binascii
    if req.pdf is not None:
        from .calendar_pdf import PdfReadError, read_pdf
        try:
            return read_pdf(base64.b64decode(req.pdf, validate=True))
        except binascii.Error:
            raise HTTPException(422, "the PDF did not arrive whole; choose it again")
        except PdfReadError as e:
            raise HTTPException(422, str(e))
    from ..operations.xlsx import XlsxError, read_rows
    try:
        data = base64.b64decode(req.xlsx, validate=True)
        rows = read_rows(data)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "the Excel file did not arrive whole; choose it again")
    except XlsxError as e:
        raise HTTPException(422, str(e))
    return "\n".join("  ".join(c.strip() for c in row if c and c.strip()) for row in rows), False


@router.post("/calendar-import/read", response_model=CalendarReadResponse)
def read_calendar(req: CalendarReadRequest,
                  academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                  principal: User = Depends(require_admin("calendar"))) -> CalendarReadResponse:
    """Read the school's calendar into entries to review (MS-1). Writes nothing: each entry says what it
    looks like, what is unsure and what to fix, and the calendar changes only when the reviewed entries
    are sent to `calendar-import/apply`."""
    from . import calendar_ingest as ci
    store, year = _year(principal, academic_year_id)
    cal = store.get_calendar_for_year(year.id)
    if cal is None:
        raise HTTPException(409, "this academic year has no calendar yet; set up its weekly offs first")
    lines, scanned = _calendar_lines(req)
    proposals = ci.read_calendar(lines, year_start=year.start_date, year_end=year.end_date)
    if scanned:
        for p in proposals:
            p.notes.append("Read from a scan, which can misread a digit or a letter. Check the date and the name.")
    existing = store.holidays_for_calendar(cal.id)
    year_grades = {g.number for g in store.grades_for_year(year.id)}
    for p in proposals:
        ci.check(p, year_start=year.start_date, year_end=year.end_date, calendar=cal,
                 year_grades=year_grades, existing=existing)
    fixes = sum(1 for p in proposals if p.issues)
    ready = sum(1 for p in proposals if p.include and not p.issues)
    return CalendarReadResponse(
        academic_year_id=year.id, year_start=year.start_date, year_end=year.end_date,
        proposals=[CalendarProposalOut(**{k: getattr(p, k) for k in CalendarProposalOut.model_fields}) for p in proposals],
        ready=ready, need_a_fix=fixes, left_out=len(proposals) - ready - fixes)


@router.post("/calendar-import/apply", response_model=CalendarApplyResponse)
def apply_calendar(req: CalendarApplyRequest,
                   academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                   principal: User = Depends(require_admin("calendar"))) -> CalendarApplyResponse:
    """Put the reviewed entries on the calendar (MS-1). Each is checked again here as the calendar's own
    holiday route checks it, and nothing is written unless every entry passes. An entry already on the
    calendar is skipped. Lessons on a new closed day move, and the people affected are told, as for any
    holiday. Audited."""
    from ..assessment.audit_log import get_audit_log
    from . import calendar as calendar_mod
    store, year = _year(principal, academic_year_id)
    cal = store.get_calendar_for_year(year.id)
    if cal is None:
        raise HTTPException(409, "this academic year has no calendar yet; set up its weekly offs first")
    existing = store.holidays_for_calendar(cal.id)
    year_grades = {g.number for g in store.grades_for_year(year.id)}
    todo, skipped, errors = [], 0, []
    for i, e in enumerate(req.entries, start=1):
        try:
            calendar_mod.validate_holiday(
                date_=e.date, end_date=e.end_date or None, kind=e.kind, year_start=year.start_date,
                year_end=year.end_date, last_period=e.last_period, grades=e.grades,
                timetable_weekday=e.timetable_weekday, calendar=cal, year_grades=year_grades)
        except ValueError as err:
            errors.append(f"Entry {i} ({e.label}): {err}")
            continue
        end = e.end_date or e.date
        if any(h.date == e.date and (h.end_date or h.date) == end and h.kind == e.kind
               and h.label.strip().lower() == e.label.strip().lower() for h in existing) \
                or any(t.date == e.date and (t.end_date or t.date) == end and t.kind == e.kind
                       and t.label.strip().lower() == e.label.strip().lower() for t in todo):
            skipped += 1
            continue
        todo.append(e)
    if errors:
        raise HTTPException(422, "Nothing was added. " + " ".join(errors))
    for e in todo:
        cr.declare_holiday(store, year, cal, date=e.date, label=e.label.strip(), kind=e.kind,
                           end_date=e.end_date or None, principal=principal, last_period=e.last_period,
                           grades=sorted(e.grades) if e.grades else None, timetable_weekday=e.timetable_weekday)
    get_audit_log(cr._cfg.data_root).append(
        "macro_calendar_imported", actor=principal.id,
        details={"schoolId": principal.school_id, "academicYearId": year.id, "added": len(todo),
                 "skipped": skipped, "entries": [[e.date, e.end_date, e.label, e.kind] for e in todo][:100]})
    return CalendarApplyResponse(added=len(todo), already_there=skipped, labels=[e.label for e in todo])
