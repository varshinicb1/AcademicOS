"""HTTP routes for subtopic sign-off, pace recalculation, the class syllabus
tracker and the examination syllabus lock (MS-9, MS-10, MS-13, MS-15 .. MS-17).

Sign-off and recalculation are the class's own teacher's (or a reports admin's
for the class, or the principal's). A syllabus scope is drafted, locked and
reopened by the principal or an exams admin; every one of those actions is
audited. Students and parents see their class's completion (what was taught,
not what a child has mastered) and only the scopes that are locked. Every
read and write is scoped to the caller's school, from the signed-in user."""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from ..assessment.auth_routes import get_current_user, require_admin, require_staff
from ..assessment.users import User
from . import macro_plan_routes as mr
from . import routes as cr
from . import syllabus_progress as sp
from .schemas import Camel, CamelRequest

router = APIRouter(prefix="/api/v1/curriculum/syllabus")


# ----------------------------------------------------------- shapes

class ProgressResponse(Camel):
    subtopic_id: str
    name: str
    chapter_id: str
    status: str
    periods_used: int = 0
    periods_estimated: Optional[int] = None
    taught_on: Optional[str] = None
    reason: Optional[str] = None
    version: int = 0
    updated_by: Optional[str] = None
    updated_at: Optional[str] = None


class ChapterProgressResponse(Camel):
    chapter_id: str
    name: str
    subtopics: int
    completed: int
    status: str                       # not_started | in_progress | completed


class BookProgressResponse(Camel):
    book_id: str
    section_id: str
    subtopics: list[ProgressResponse]
    chapters: list[ChapterProgressResponse]
    completed_subtopics: int
    total_subtopics: int


class SetProgressRequest(CamelRequest):
    section_id: str
    subtopic_id: str
    status: Literal["not_started", "in_progress", "partial", "completed", "deferred"]
    periods_used: int = Field(default=0, ge=0, le=200)
    taught_on: Optional[str] = None
    reason: Optional[str] = Field(default=None, max_length=300)
    expected_version: Optional[int] = Field(default=None, ge=0)
    op_id: str = Field(min_length=8, max_length=80)


class SetProgressResponse(Camel):
    progress: ProgressResponse
    applied: bool                     # false: this operation id was already applied; nothing changed
    chapter_completed: Optional[str] = None


class RecalculateRequest(CamelRequest):
    book_id: str
    section_id: str
    fit_to_periods_left: bool = False


class RecalculateResponse(Camel):
    lessons_created: int
    lessons_kept: int
    subtopics_unscheduled: list[str]
    subtopics_compressed: int
    last_scheduled_date: Optional[str] = None
    warning: Optional[str] = None
    pace: mr.PaceResponse


class LockChapterResponse(Camel):
    chapter_id: str
    name: str
    bank_chapter_id: Optional[str] = None
    subtopics: int
    completed: int
    planned_by_cutoff: int
    in_scope: bool


class LockResponse(Camel):
    id: str
    lineage_id: str
    version: int
    label: str
    grade: int
    subject_id: str
    subject: str
    book_id: str
    section_id: Optional[str] = None
    exam_id: Optional[str] = None
    cutoff_date: str
    basis: str
    status: str
    chapter_ids: list[str]
    chapters: list[LockChapterResponse] = []
    partial_chapters: list[str] = []  # partly taught by the cutoff: listed, never in the scope
    sha256: Optional[str] = None
    created_by: str
    created_at: str
    locked_by: Optional[str] = None
    locked_at: Optional[str] = None
    unlocked_by: Optional[str] = None
    unlocked_at: Optional[str] = None
    unlock_reason: Optional[str] = None


class CreateLockRequest(CamelRequest):
    label: str = Field(min_length=1, max_length=80)
    book_id: str
    section_id: Optional[str] = None  # none: every section of the class must have done it
    exam_id: Optional[str] = Field(default=None, max_length=80)
    cutoff_date: str
    basis: Literal["completed", "planned"] = "completed"
    chapter_ids: Optional[list[str]] = Field(default=None, max_length=60)


class EditLockRequest(CamelRequest):
    chapter_ids: list[str] = Field(max_length=60)


class UnlockRequest(CamelRequest):
    reason: str = Field(min_length=3, max_length=300)


class TrackerBookResponse(Camel):
    book_id: str
    subject: str
    chapters: list[ChapterProgressResponse]
    completed_subtopics: int
    total_subtopics: int
    percent: int


class TrackerResponse(Camel):
    section_id: str
    section: str
    grade: Optional[int]
    measure: str = "class completion: what the class has been taught, not what a student has mastered"
    books: list[TrackerBookResponse]
    locked_scopes: list[LockResponse]


class BatchSignOffRequest(CamelRequest):
    """Sign-offs a teacher made without a connection, sent together when it returns (MS-13).
    Each item is its own operation: it keeps the `opId` it was made with, so a batch sent twice, or
    half-sent and sent again, changes each record once."""
    items: list[SetProgressRequest] = Field(min_length=1, max_length=100)


class BatchItemResult(Camel):
    op_id: str
    # applied | already_applied | conflict (someone saved a newer version: re-read and decide)
    # | rejected (the sign-off itself is not allowed: `detail` says why)
    outcome: Literal["applied", "already_applied", "conflict", "rejected"]
    http_status: int = 200
    detail: Optional[str] = None
    progress: Optional[ProgressResponse] = None


class BatchSignOffResponse(Camel):
    results: list[BatchItemResult]
    applied: int
    already_applied: int
    conflicts: int
    rejected: int


class CoverageRow(Camel):
    section_id: str
    section: str
    grade: Optional[int]
    book_id: str
    subject: str
    teacher_id: Optional[str] = None
    percent: int
    completed_subtopics: int
    total_subtopics: int
    pace: Optional[str] = None            # on_track | using_buffer | behind (none: no plan could be made)
    lag_periods: int = 0
    buffer_remaining: int = 0
    capacity_short_periods: int = 0       # periods the year cannot hold for this book (0: it fits)
    alerts: list[str] = []


class CoverageOverviewResponse(Camel):
    academic_year_id: str
    measure: str = "class completion against the plan: what was taught, not what a student has mastered"
    rows: list[CoverageRow]
    behind: int
    using_buffer: int
    capacity_alerts: int


# ----------------------------------------------------------- helpers

def _section(store, user: User, section_id: str):
    section = store.get_section(section_id)
    if section is None:
        raise HTTPException(404, "section not found")
    if section.school_id != user.school_id:
        raise HTTPException(403, "this section belongs to a different school")
    return section


def _book(store, user: User, book_id: str, section=None):
    book = store.get_book(book_id)
    if book is None:
        raise HTTPException(404, "book not found")
    if store.school_id_for_book(book_id) != user.school_id:
        raise HTTPException(403, "this book belongs to a different school")
    if section is not None and store.get_subject(book.subject_id).grade_id != section.grade_id:
        raise HTTPException(422, "this book is not taught in that section's class")
    return book


def _class_teacher(store, user: User, section_id: str, book) -> None:
    if not mr._may_plan(store, user, section_id, book):
        raise HTTPException(403, "only this class's teacher, a reports admin or the principal can do this")


def _chapter_status(c: sp.ChapterState) -> str:
    return sp.COMPLETED if c.done else (sp.IN_PROGRESS if c.completed or c.started else sp.NOT_STARTED)


def _chapters_out(states: list[sp.ChapterState]) -> list[ChapterProgressResponse]:
    return [ChapterProgressResponse(chapter_id=c.chapter_id, name=c.name, subtopics=c.subtopics,
                                    completed=c.completed, status=_chapter_status(c)) for c in states]


def _estimates(store, year_id: str, book_id: str) -> dict[str, int]:
    """Subtopic id -> its estimated periods this year (none: no estimate yet)."""
    out = {}
    for _, subs in store.book_chapters(book_id):
        for s in subs:
            e = store.teaching_time_estimate_for_subtopic(s.id, year_id)
            if e is not None and e.estimated_periods:
                out[s.id] = max(1, e.estimated_periods)
    return out


def _book_progress(store, year_id: str, book_id: str, section_id: str) -> BookProgressResponse:
    progress = store.subtopic_progress(section_id, book_id)
    done = store.completed_subtopic_ids(section_id, book_id)
    est = _estimates(store, year_id, book_id)
    rows = []
    for chapter, subs in store.book_chapters(book_id):
        for s in subs:
            p = progress.get(s.id)
            status = p.status if p else (sp.COMPLETED if s.id in done else sp.NOT_STARTED)
            rows.append(ProgressResponse(
                subtopic_id=s.id, name=s.name, chapter_id=chapter.id, status=status,
                periods_used=p.periods_used if p else 0, periods_estimated=est.get(s.id),
                taught_on=p.taught_on if p else None, reason=p.reason if p else None,
                version=p.version if p else 0, updated_by=p.updated_by if p else None,
                updated_at=p.updated_at if p else None))
    states = store.chapter_states(book_id, [section_id])
    return BookProgressResponse(book_id=book_id, section_id=section_id, subtopics=rows, chapters=_chapters_out(states),
                                completed_subtopics=sum(c.completed for c in states),
                                total_subtopics=sum(c.subtopics for c in states))


def _lock_sections(store, lock_like) -> list[str]:
    if lock_like.section_id:
        return [lock_like.section_id]
    grade = store.get_subject(lock_like.subject_id).grade_id
    return [s.id for s in store.sections_for_grade(grade)]


def _lock_out(store, lock: sp.SyllabusLock, *, detail: bool = True) -> LockResponse:
    subject = store.get_subject(lock.subject_id)
    chapters: list[LockChapterResponse] = []
    partial: list[str] = []
    if detail:
        by_id = {c.id: c for c, _ in store.book_chapters(lock.book_id)}
        states = store.chapter_states(lock.book_id, _lock_sections(store, lock), cutoff=lock.cutoff_date,
                                      academic_year_id=lock.academic_year_id)
        for c in states:
            chapters.append(LockChapterResponse(
                chapter_id=c.chapter_id, name=c.name, bank_chapter_id=sp.bank_chapter_slug(by_id.get(c.chapter_id)),
                subtopics=c.subtopics, completed=c.completed, planned_by_cutoff=c.planned_by_cutoff,
                in_scope=c.chapter_id in lock.chapter_ids))
            counted = c.completed if lock.basis == "completed" else c.planned_by_cutoff
            if 0 < counted < c.subtopics:
                partial.append(c.chapter_id)
    return LockResponse(
        id=lock.id, lineage_id=lock.lineage_id, version=lock.version, label=lock.label, grade=lock.grade,
        subject_id=lock.subject_id, subject=subject.name if subject else "", book_id=lock.book_id,
        section_id=lock.section_id, exam_id=lock.exam_id, cutoff_date=lock.cutoff_date, basis=lock.basis,
        status=lock.status, chapter_ids=lock.chapter_ids, chapters=chapters, partial_chapters=partial,
        sha256=lock.sha256, created_by=lock.created_by, created_at=lock.created_at, locked_by=lock.locked_by,
        locked_at=lock.locked_at, unlocked_by=lock.unlocked_by, unlocked_at=lock.unlocked_at,
        unlock_reason=lock.unlock_reason)


def _own_lock(store, user: User, lock_id: str) -> sp.SyllabusLock:
    lock = store.get_syllabus_lock(lock_id)
    if lock is None:
        raise HTTPException(404, "syllabus scope not found")
    if lock.school_id != user.school_id:
        raise HTTPException(403, "this syllabus scope belongs to a different school")
    return lock


def _check_chapters(store, book_id: str, chapter_ids: list[str]) -> list[str]:
    known = [c.id for c, _ in store.book_chapters(book_id)]
    unknown = [c for c in chapter_ids if c not in known]
    if unknown:
        raise HTTPException(422, f"{len(unknown)} chapter(s) are not in this book")
    wanted = set(chapter_ids)
    return [c for c in known if c in wanted]          # the book's order, without repeats


def _audit(kind: str, actor: str, details: dict) -> None:
    from ..assessment.audit_log import get_audit_log
    get_audit_log(cr._cfg.data_root).append(kind, actor=actor, details=details)


def _students(store, section_ids: list[str]) -> list[str]:
    return [e.student_id for s in section_ids for e in store.enrollments_for_section(s)]


def _notify_class(school_id: str, students: list[str], kind: str, params: dict, link: str, dedupe: str) -> None:
    from ..operations.routes import notify_parents_safely, notify_safely
    if not students:
        return
    notify_safely(school_id=school_id, user_ids=students, kind=kind, params=params, link=link, dedupe_key=dedupe)
    notify_parents_safely(school_id=school_id, student_ids=students, kind=kind, params=params, dedupe_key=dedupe)


# ----------------------------------------------------------- sign-off

@router.get("/progress", response_model=BookProgressResponse)
def get_progress(book_id: str = Query(alias="bookId"), section_id: str = Query(alias="sectionId"),
                 academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                 current: User = Depends(require_staff)) -> BookProgressResponse:
    """Every subtopic of one class's book with its sign-off, and each
    chapter's completion (MS-13)."""
    store, year = mr._year(current, academic_year_id)
    section = _section(store, current, section_id)
    book = _book(store, current, book_id, section)
    _class_teacher(store, current, section_id, book)
    return _book_progress(store, year.id, book_id, section_id)


@router.put("/progress", response_model=SetProgressResponse)
def set_progress(req: SetProgressRequest, academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                 current: User = Depends(require_staff)) -> SetProgressResponse:
    """Sign a subtopic off as not started, in progress, partly done, done, or
    deferred (with a reason). `opId` makes a retry harmless: the same id
    changes the record once. With `expectedVersion`, a save over someone
    else's newer change is refused (409). Audited; when it completes a
    chapter, the class's students and parents are told once."""
    store, year = mr._year(current, academic_year_id)
    section = _section(store, current, req.section_id)
    sub = store.get_subtopic(req.subtopic_id)
    if sub is None:
        raise HTTPException(404, "subtopic not found")
    book_id = next((b for b, ids in ((b, {s.id for _, subs in store.book_chapters(b) for s in subs})
                                     for b in store.selected_book_ids_for_grade(section.grade_id))
                    if req.subtopic_id in ids), None)
    if book_id is None:
        raise HTTPException(422, "this subtopic is not in a book this section's class uses")
    book = _book(store, current, book_id, section)
    _class_teacher(store, current, req.section_id, book)
    if req.taught_on is not None:
        try:
            from datetime import date
            date.fromisoformat(req.taught_on)
        except ValueError:
            raise HTTPException(422, "taughtOn must be a date, YYYY-MM-DD")
    chapter_before = {c.chapter_id: c.done for c in store.chapter_states(book_id, [req.section_id])}
    try:
        now, before, applied = store.set_subtopic_progress(
            school_id=current.school_id, academic_year_id=year.id, section_id=req.section_id,
            subtopic_id=req.subtopic_id, book_id=book_id, status=req.status, periods_used=req.periods_used,
            taught_on=req.taught_on, reason=(req.reason or "").strip() or None, op_id=req.op_id,
            expected_version=req.expected_version, updated_by=current.id)
    except sp.ProgressConflict as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))
    finished = None
    if applied:
        _audit("subtopic_progress_set", current.id, {
            "schoolId": current.school_id, "sectionId": req.section_id, "subtopicId": req.subtopic_id,
            "from": before.status if before else sp.NOT_STARTED, "to": now.status, "version": now.version,
            "opId": req.op_id})
        for c in store.chapter_states(book_id, [req.section_id]):
            if c.done and not chapter_before.get(c.chapter_id):
                finished = c.chapter_id
                subject = store.get_subject(book.subject_id)
                _notify_class(current.school_id, _students(store, [req.section_id]), "chapter_completed",
                              {"chapter": c.name, "subject": subject.name if subject else "", "section": section.name},
                              "/my-syllabus", f"chapter_done:{req.section_id}:{c.chapter_id}")
    est = _estimates(store, year.id, book_id)
    chapter_id = next((ch.id for ch, subs in store.book_chapters(book_id) if any(s.id == req.subtopic_id for s in subs)),
                      "")
    return SetProgressResponse(
        progress=ProgressResponse(subtopic_id=now.subtopic_id, name=sub.name, chapter_id=chapter_id,
                                  status=now.status, periods_used=now.periods_used,
                                  periods_estimated=est.get(now.subtopic_id), taught_on=now.taught_on,
                                  reason=now.reason, version=now.version, updated_by=now.updated_by,
                                  updated_at=now.updated_at),
        applied=applied, chapter_completed=finished)


@router.post("/progress/batch", response_model=BatchSignOffResponse)
def set_progress_batch(req: BatchSignOffRequest,
                       academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                       current: User = Depends(require_staff)) -> BatchSignOffResponse:
    """Replay sign-offs made offline, in the order they were made (MS-13). Each item goes through the
    same checks as `PUT /progress` (class teacher, school, book, version, audit, the chapter notice),
    so a batch can do nothing a single save could not. One bad item never stops the rest: its result
    says `conflict` (a newer version exists) or `rejected` (and why), and the app keeps it to show the
    teacher. Replaying the same batch changes nothing the second time."""
    results: list[BatchItemResult] = []
    for item in req.items:
        try:
            out = set_progress(item, academic_year_id, current)
        except HTTPException as e:
            results.append(BatchItemResult(op_id=item.op_id, outcome="conflict" if e.status_code == 409 else "rejected",
                                           http_status=e.status_code, detail=str(e.detail)))
            continue
        results.append(BatchItemResult(op_id=item.op_id, outcome="applied" if out.applied else "already_applied",
                                       progress=out.progress))
    count = lambda k: sum(1 for r in results if r.outcome == k)  # noqa: E731
    return BatchSignOffResponse(results=results, applied=count("applied"), already_applied=count("already_applied"),
                                conflicts=count("conflict"), rejected=count("rejected"))


@router.get("/coverage-overview", response_model=CoverageOverviewResponse)
def coverage_overview(academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                      current: User = Depends(require_admin("reports"))) -> CoverageOverviewResponse:
    """The principal's one page: for every class and subject, how much is taught, whether the pace is on
    track, how many buffer periods are left, and whether the year can still hold what remains (MS-12,
    demo step 18). Built from the same plan and sign-offs the teachers and the class tracker use, so the
    three never disagree. Worst first."""
    store, year = mr._year(current, academic_year_id)
    rows: list[CoverageRow] = []
    for grade in store.grades_for_year(year.id):
        for section in store.sections_for_grade(grade.id):
            if section.school_id != current.school_id:
                continue
            for book_id in store.selected_book_ids_for_grade(grade.id):
                book = store.get_book(book_id)
                if book is None:
                    continue
                subject = store.get_subject(book.subject_id)
                states = store.chapter_states(book_id, [section.id])
                total = sum(c.subtopics for c in states)
                done = sum(c.completed for c in states)
                alloc = store.allocation_for(section.id, book.subject_id)
                row = CoverageRow(
                    section_id=section.id, section=section.name, grade=grade.number, book_id=book_id,
                    subject=subject.name if subject else "", teacher_id=alloc.teacher_id if alloc else None,
                    percent=round(100 * done / total) if total else 0, completed_subtopics=done, total_subtopics=total)
                try:
                    plan = mr.plan_response(store, current, year, book_id, section.id)
                except HTTPException as e:
                    row.alerts.append(f"No plan could be made: {e.detail}")
                else:
                    row.pace, row.lag_periods = plan.pace.status, plan.pace.lag
                    row.buffer_remaining = plan.pace.buffer_remaining
                    row.capacity_short_periods = sum(x.periods for x in plan.shortfall)
                    if plan.pace.status == "behind":
                        row.alerts.append(f"Behind by {plan.pace.lag} period(s). {plan.pace.explanation}")
                    elif plan.pace.status == "using_buffer":
                        row.alerts.append(f"Using its buffer; {plan.pace.buffer_remaining} period(s) left.")
                    if row.capacity_short_periods:
                        row.alerts.append(f"The year cannot hold {row.capacity_short_periods} period(s) of this book.")
                if alloc is None:
                    row.alerts.append("No teacher is assigned to this subject for this class.")
                rows.append(row)
    rank = {"behind": 0, "using_buffer": 1, "on_track": 2}
    rows.sort(key=lambda r: (not r.capacity_short_periods, rank.get(r.pace or "", 3), -r.lag_periods,
                             r.grade or 0, r.section, r.subject))
    return CoverageOverviewResponse(
        academic_year_id=year.id, rows=rows, behind=sum(r.pace == "behind" for r in rows),
        using_buffer=sum(r.pace == "using_buffer" for r in rows),
        capacity_alerts=sum(bool(r.capacity_short_periods) for r in rows))


@router.post("/recalculate", response_model=RecalculateResponse)
def recalculate(req: RecalculateRequest, academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                current: User = Depends(require_staff)) -> RecalculateResponse:
    """One-click re-plan of the rest of the year for one class's book (MS-15):
    taught and signed-off work stays, the rest is laid from today on the
    periods left, skipping the school's buffer and assessment periods.
    Audited."""
    from . import scheduling
    store, year = mr._year(current, academic_year_id)
    section = _section(store, current, req.section_id)
    book = _book(store, current, req.book_id, section)
    _class_teacher(store, current, req.section_id, book)
    try:
        periods = scheduling._resolve_cadence(store, year.id, req.book_id, None, req.section_id)
        result = scheduling.schedule_book(
            store, school_id=current.school_id, academic_year_id=year.id, book_id=req.book_id,
            periods_per_week=periods, force=True, from_date=cr._school_today().isoformat(),
            section_id=req.section_id, fit_to_periods_left=req.fit_to_periods_left)
    except ValueError as e:
        raise HTTPException(409, str(e))
    _audit("syllabus_recalculated", current.id, {
        "schoolId": current.school_id, "sectionId": req.section_id, "bookId": req.book_id,
        "lessonsCreated": result.lessons_created, "fitToPeriodsLeft": req.fit_to_periods_left})
    plan = mr.plan_response(store, current, year, req.book_id, req.section_id)
    return RecalculateResponse(
        lessons_created=result.lessons_created, lessons_kept=result.lessons_kept,
        subtopics_unscheduled=list(result.subtopics_unscheduled),
        subtopics_compressed=len(result.subtopics_compressed), last_scheduled_date=result.last_scheduled_date,
        warning=result.warning, pace=plan.pace)


# ----------------------------------------------------------- the class tracker

@router.get("/class-tracker", response_model=TrackerResponse)
def class_tracker(student_id: Optional[str] = Query(default=None, alias="studentId"),
                  section_id: Optional[str] = Query(default=None, alias="sectionId"),
                  current: User = Depends(get_current_user)) -> TrackerResponse:
    """A class's syllabus completion, book by book, and the exam scopes that
    are locked for it (MS-16, MS-17). A student sees their own class; a
    parent, a linked child's (`studentId`); staff, any section of the school
    (`sectionId`). Drafts are never shown to students or parents."""
    store = cr._require()
    if current.role == "student":
        if student_id not in (None, current.id):
            raise HTTPException(403, "a student can see only their own class")
        student_id = current.id
    elif current.role == "parent":
        from ..operations import guardian_routes as gr
        if not student_id:
            raise HTTPException(422, "say which child: studentId")
        gr._my_child(student_id, current)
    elif current.role in ("teacher", "principal", "owner"):
        if not section_id and not student_id:
            raise HTTPException(422, "say which class: sectionId")
    else:
        raise HTTPException(403, "this account cannot see class progress")
    if student_id:
        enrollment = store.enrollment_for_student(student_id)
        if enrollment is None or not enrollment.section_id:
            raise HTTPException(404, "this student is not in a class this year")
        section_id = enrollment.section_id
    section = _section(store, current, section_id)
    grade = store.get_grade(section.grade_id)
    books = []
    for book_id in store.selected_book_ids_for_grade(section.grade_id):
        book = store.get_book(book_id)
        subject = store.get_subject(book.subject_id) if book else None
        states = store.chapter_states(book_id, [section.id])
        total = sum(c.subtopics for c in states)
        done = sum(c.completed for c in states)
        books.append(TrackerBookResponse(
            book_id=book_id, subject=subject.name if subject else "", chapters=_chapters_out(states),
            completed_subtopics=done, total_subtopics=total, percent=round(100 * done / total) if total else 0))
    locks = [l for l in store.syllabus_locks(current.school_id, section.academic_year_id,
                                             grade=grade.number if grade else None, status=sp.LOCKED)
             if l.section_id in (None, section.id)]
    return TrackerResponse(section_id=section.id, section=section.name, grade=grade.number if grade else None,
                           books=books, locked_scopes=[_lock_out(store, l, detail=False) for l in locks])


# ----------------------------------------------------------- syllabus locks

@router.get("/locks", response_model=list[LockResponse])
def list_locks(grade: Optional[int] = Query(default=None, ge=1, le=12),
               subject_id: Optional[str] = Query(default=None, alias="subjectId"),
               academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
               current: User = Depends(require_staff)) -> list[LockResponse]:
    """The year's exam syllabus scopes, every version, drafts included."""
    store, year = mr._year(current, academic_year_id)
    return [_lock_out(store, l, detail=False)
            for l in store.syllabus_locks(current.school_id, year.id, grade=grade, subject_id=subject_id)]


@router.get("/locks/{lock_id}", response_model=LockResponse)
def get_lock(lock_id: str, current: User = Depends(require_staff)) -> LockResponse:
    """One scope with each chapter's completion by its cutoff and which
    chapters are only partly taught (listed, never in the scope)."""
    store = cr._require()
    return _lock_out(store, _own_lock(store, current, lock_id))


@router.post("/locks", response_model=LockResponse)
def create_lock(req: CreateLockRequest, academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                principal: User = Depends(require_admin("exams"))) -> LockResponse:
    """A draft scope for an exam (MS-9). Without `chapterIds` it proposes the
    chapters fully completed (basis `completed`), or fully planned (basis
    `planned`), by the cutoff, in every section it covers. Audited."""
    from datetime import date
    store, year = mr._year(principal, academic_year_id)
    section = _section(store, principal, req.section_id) if req.section_id else None
    book = _book(store, principal, req.book_id, section)
    subject = store.get_subject(book.subject_id)
    grade = store.get_grade(subject.grade_id)
    try:
        date.fromisoformat(req.cutoff_date)
    except ValueError:
        raise HTTPException(422, "cutoffDate must be a date, YYYY-MM-DD")
    if req.chapter_ids is not None:
        chapters = _check_chapters(store, req.book_id, req.chapter_ids)
    else:
        sections = [req.section_id] if req.section_id else [s.id for s in store.sections_for_grade(grade.id)]
        states = store.chapter_states(req.book_id, sections, cutoff=req.cutoff_date, academic_year_id=year.id)
        chapters = [c.chapter_id for c in states if c.subtopics and
                    (c.completed if req.basis == "completed" else c.planned_by_cutoff) == c.subtopics]
    lock = store.create_syllabus_lock(
        school_id=principal.school_id, academic_year_id=year.id, label=req.label.strip(), grade=grade.number,
        subject_id=subject.id, book_id=req.book_id, section_id=req.section_id, exam_id=req.exam_id,
        cutoff_date=req.cutoff_date, basis=req.basis, chapter_ids=chapters, created_by=principal.id)
    _audit("syllabus_scope_drafted", principal.id, {
        "schoolId": principal.school_id, "lockId": lock.id, "label": lock.label, "grade": lock.grade,
        "subjectId": lock.subject_id, "chapters": len(chapters)})
    return _lock_out(store, lock)


@router.put("/locks/{lock_id}", response_model=LockResponse)
def edit_lock(lock_id: str, req: EditLockRequest, principal: User = Depends(require_admin("exams"))) -> LockResponse:
    """Change a draft scope's chapters. A locked scope is refused (409):
    reopen it, which keeps the locked version. Audited."""
    store = cr._require()
    lock = _own_lock(store, principal, lock_id)
    chapters = _check_chapters(store, lock.book_id, req.chapter_ids)
    try:
        lock = store.edit_syllabus_lock(lock_id, chapters)
    except sp.LockError as e:
        raise HTTPException(409, str(e))
    _audit("syllabus_scope_edited", principal.id, {"schoolId": principal.school_id, "lockId": lock_id,
                                                    "chapters": len(chapters)})
    return _lock_out(store, lock)


@router.post("/locks/{lock_id}/lock", response_model=LockResponse)
def lock_scope(lock_id: str, principal: User = Depends(require_admin("exams"))) -> LockResponse:
    """Lock a draft scope. From then papers made from it draw only on its
    chapters, and the class's students and parents are told the scope once.
    Audited with the scope's SHA-256."""
    store = cr._require()
    _own_lock(store, principal, lock_id)
    try:
        lock = store.lock_syllabus(lock_id, locked_by=principal.id)
    except sp.LockError as e:
        raise HTTPException(409, str(e))
    _audit("syllabus_scope_locked", principal.id, {"schoolId": principal.school_id, "lockId": lock_id,
                                                    "version": lock.version, "sha256": lock.sha256})
    subject = store.get_subject(lock.subject_id)
    names = {c.id: c.name for c, _ in store.book_chapters(lock.book_id)}
    _notify_class(principal.school_id, _students(store, _lock_sections(store, lock)), "exam_syllabus_published",
                  {"label": lock.label, "subject": subject.name if subject else "",
                   "chapters": ", ".join(names.get(c, "") for c in lock.chapter_ids)},
                  "/my-syllabus", f"syllabus_lock:{lock.id}")
    return _lock_out(store, lock)


@router.post("/locks/{lock_id}/unlock", response_model=LockResponse)
def unlock_scope(lock_id: str, req: UnlockRequest, principal: User = Depends(require_admin("exams"))) -> LockResponse:
    """Reopen a locked scope, with a reason. The locked version is kept as
    superseded; the response is the new draft version to edit and lock.
    Audited."""
    store = cr._require()
    _own_lock(store, principal, lock_id)
    try:
        draft = store.unlock_syllabus(lock_id, unlocked_by=principal.id, reason=req.reason)
    except sp.LockError as e:
        raise HTTPException(409, str(e))
    _audit("syllabus_scope_unlocked", principal.id, {"schoolId": principal.school_id, "lockId": lock_id,
                                                      "newLockId": draft.id, "reason": req.reason.strip()})
    return _lock_out(store, draft)


# ----------------------------------------------------------- papers

def locked_paper_scope(school_id: str, lock_id: str, *, grade: int, subject: str) -> tuple[list[str], str]:
    """(the bank chapter ids a paper may use, the scope's label) for a paper
    made from a locked scope. Refused when the scope is another school's, not
    locked, for another class or subject, or names a chapter the bank cannot
    match (a paper must not quietly drop part of a locked syllabus)."""
    store = cr._require()
    lock = store.get_syllabus_lock(lock_id)
    if lock is None:
        raise HTTPException(404, "syllabus scope not found")
    if lock.school_id != school_id:
        raise HTTPException(403, "this syllabus scope belongs to a different school")
    if lock.status != sp.LOCKED:
        raise HTTPException(409, "this syllabus scope is not locked; lock it before making its paper")
    subj = store.get_subject(lock.subject_id)
    if int(grade) != lock.grade or (subj and subj.name.strip().lower() != str(subject).strip().lower()):
        raise HTTPException(422, f"this template is for class {grade} {subject}; the scope is for class "
                                 f"{lock.grade} {subj.name if subj else ''}")
    by_id = {c.id: c for c, _ in store.book_chapters(lock.book_id)}
    slugs, missing = [], []
    for cid in lock.chapter_ids:
        slug = sp.bank_chapter_slug(by_id.get(cid))
        (slugs if slug else missing).append(slug or (by_id[cid].name if cid in by_id else cid))
    if missing:
        raise HTTPException(409, "the question bank cannot match these chapters of the scope: " + ", ".join(missing))
    return slugs, lock.label
