"""HTTP routes for the grounded AI tutor (TUT-1; operations/tutor.py).

A student asks and reads their own history; a teacher reads the doubts of the
sections they teach and the principal reads the school's. Nothing here lists
another school's, and a student never reads another student's.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel

from ..assessment.auth_routes import get_current_user, require_staff
from ..assessment.users import User
from ..curriculum import routes as cr
from ..curriculum.schemas import Camel
from ..llm.budget import LLMBudgetExceeded, llm_budget
from ..llm.governor import llm_scope
from . import homework_routes as hr
from .routes import notify_safely, store
from .tutor import (
    DAILY_LIMIT, MAX_QUESTION_CHARS, SAFETY, TutorReply, answer_doubt, redact, school_day_start,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")


def get_llm() -> Any:
    """The AI provider, or None when no key is configured (the tutor then
    shows bank answers as they stand). Tests replace this."""
    from ..llm.factory import build_llm
    return build_llm("small")


class _Req(Camel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class AskRequest(_Req):
    subject: str = Field(min_length=2, max_length=60)
    question: str = Field(min_length=3, max_length=MAX_QUESTION_CHARS)


class SourceItem(Camel):
    id: str
    stem: str


class ExchangeView(Camel):
    id: str
    subject: str
    grade: int
    question: str
    answer: str
    outcome: str
    mode: str
    sources: list[SourceItem] = Field(default_factory=list)
    flagged: bool
    created_at: str


class StaffExchangeView(ExchangeView):
    student_id: str
    student_name: str
    section_id: str
    section_name: str


def _view(e: dict) -> dict:
    return dict(id=e["id"], subject=e["subject"], grade=e["grade"], question=e["question"], answer=e["answer"],
                outcome=e["outcome"], mode=e["mode"], sources=e["sources"], flagged=e["flagged"],
                created_at=e["created_at"])


def _enrolled(current: User):
    if current.role != "student":
        raise HTTPException(403, "the tutor is for students")
    cs = cr._require()
    e = cs.enrollment_for_student(current.id)
    section = cs.get_section(e.section_id) if e and e.section_id else None
    if section is None:
        raise HTTPException(409, "you are not placed in a class yet -- ask your school")
    return section, cs.get_grade(section.grade_id).number


def _withheld(current: User, section_id: str) -> frozenset[str]:
    """Questions of homework the student's class was set that the student has
    not had marked: the tutor must not be a way round the teacher's marking."""
    s = store()
    out: set[str] = set()
    for hw in s.homework_for_section(section_id):
        sub = s.get_submission(hw.id, current.id)
        if sub is None or sub.status != "graded":
            out.update(q["id"] for q in hw.questions)
    return frozenset(out)


def _tell_the_principals(current: User, exchange_id: str) -> None:
    principals = [u.id for u in cr._require_users().users_for_school(current.school_id, role="principal")]
    if principals:
        notify_safely(school_id=current.school_id, user_ids=principals, kind="tutor_safety_flag",
                      params={"student": current.name}, link="/tutor-doubts?flagged=1",
                      dedupe_key=f"tutorflag:{exchange_id}")


@router.post("/my-tutor/ask", response_model=ExchangeView)
def ask(req: AskRequest, current: User = Depends(get_current_user)) -> dict:
    """A doubt answered from the class's reviewed question bank, or declined
    (and shown to the teacher) when the bank does not cover it."""
    section, grade = _enrolled(current)
    hr._consent(current.school_id, current.id, own=True)
    s = store()
    if s.exchanges_today(current.id, school_day_start(cr._school_today().isoformat())) >= DAILY_LIMIT:
        raise HTTPException(429, f"you have asked {DAILY_LIMIT} doubts today -- take a break and ask your teacher "
                                 "tomorrow's doubts in class")
    doubt = redact(req.question.strip())
    try:
        bank = hr._usable(hr._bank_questions(req.subject, grade), current)
    except HTTPException:
        bank = []
    try:
        with llm_budget(2, label="tutor"), llm_scope(school_id=current.school_id, user_id=current.id,
                                                       feature="tutor"):
            reply = answer_doubt(doubt, subject=hr.bank_subject(req.subject), grade=grade, bank=bank,
                                 withheld=_withheld(current, section.id), llm=get_llm())
    except LLMBudgetExceeded:
        raise HTTPException(503, "the tutor is busy -- please try again in a minute")
    e = s.record_exchange(school_id=current.school_id, student_id=current.id, section_id=section.id,
                          subject=hr.bank_subject(req.subject), grade=grade, question=doubt, reply=reply)
    if reply.outcome == SAFETY:
        _tell_the_principals(current, e["id"])
    return _view(e)


@router.get("/my-tutor", response_model=list[ExchangeView])
def my_doubts(current: User = Depends(get_current_user)) -> list[dict]:
    _enrolled(current)
    return [_view(e) for e in store().exchanges_for_student(current.id)]


def _staff_scope(current: User) -> Optional[list[str]]:
    """None (the whole school) for a principal; a teacher's own sections."""
    if current.role == "principal":
        return None
    cs = cr._require()
    return sorted({a.section_id for a in cs.allocations_for_teacher(current.id)})


@router.get("/tutor/exchanges", response_model=list[StaffExchangeView])
def staff_exchanges(flagged: bool = Query(default=False), limit: int = Query(default=100, ge=1, le=200),
                    current: User = Depends(require_staff)) -> list[dict]:
    """The doubts students asked, newest first: a principal's whole school, a
    teacher's own sections. `flagged` keeps those the tutor declined or that
    raised a safeguarding concern. Reading is logged (docs/compliance.md)."""
    rows = store().exchanges_for_school(current.school_id, section_ids=_staff_scope(current), flagged_only=flagged,
                                        limit=limit)
    cs = cr._require()
    users = cr._require_users()
    names = {u.id: u.name for u in users.users_for_school(current.school_id, role="student")}
    sections: dict[str, str] = {}
    for sid in {r["section_id"] for r in rows}:
        sec = cs.get_section(sid)
        sections[sid] = cs._section_label(sec) if sec else sid
    hr._log_read(current, "tutor_exchanges", count=len(rows), flagged=flagged)
    return [{**_view(r), "student_id": r["student_id"], "student_name": names.get(r["student_id"], "a student"),
             "section_id": r["section_id"], "section_name": sections[r["section_id"]]} for r in rows]
