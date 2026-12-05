"""Routes for school notices (NOTICE-1); the record is operations/notices.py.

  POST /notices   send a notice to parents, students, staff or everyone, or to one class (principal; audited)
  GET  /notices   the school's notices, newest first (principal)
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel

from ..assessment.auth_routes import require_principal
from ..assessment.users import User
from ..curriculum.schemas import Camel
from .notices import BODY_MAX, TITLE_MAX
from .routes import notify_parents_safely, notify_safely, store

router = APIRouter(prefix="/api/v1/notices")


class NoticeIn(Camel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")
    op_id: str = Field(min_length=8, max_length=64)       # one per send, so a retry notifies once
    title: str = Field(min_length=1, max_length=TITLE_MAX)
    body: str = Field(min_length=1, max_length=BODY_MAX)
    title_hi: str = Field(default="", max_length=TITLE_MAX)
    body_hi: str = Field(default="", max_length=BODY_MAX)
    audience: Literal["parents", "students", "staff", "everyone"]
    section_id: Optional[str] = None                      # one class; not for staff


class NoticeOut(Camel):
    id: str
    title: str
    body: str
    title_hi: str
    body_hi: str
    audience: str
    section_id: str
    created_at: str
    recipients: int


def _out(r: dict) -> NoticeOut:
    return NoticeOut(id=r["id"], title=r["title"], body=r["body"], title_hi=r["title_hi"], body_hi=r["body_hi"],
                     audience=r["audience"], section_id=r["section_id"], created_at=r["created_at"],
                     recipients=r["recipients"])


def _audit(principal: User, details: dict) -> None:
    from ..curriculum.school_model_routes import _audit as audit
    audit("school_notice_sent", principal, details)


@router.get("", response_model=list[NoticeOut])
def list_notices(principal: User = Depends(require_principal)) -> list[NoticeOut]:
    return [_out(r) for r in store().notices_for_school(principal.school_id)]


@router.post("", response_model=NoticeOut)
def send_notice(req: NoticeIn, principal: User = Depends(require_principal)) -> NoticeOut:
    from ..curriculum import routes as cr
    from ..curriculum.store import new_id
    ops = store()
    school = principal.school_id
    earlier = ops.notice_by_op(school, req.op_id)
    if earlier is not None:
        return _out(earlier)
    section_id = (req.section_id or "").strip()
    if section_id and req.audience in ("staff", "everyone"):
        raise HTTPException(422, "a class can be chosen for parents or students only; clear the class or "
                                 "choose parents or students")
    users = cr._require_users()
    student_ids: list[str] = []
    if section_id:
        cr._require_school_owns_section(section_id, principal)
        student_ids = [e.student_id for e in cr._require().enrollments_for_section(section_id)]
    elif req.audience != "staff":
        student_ids = [u.id for u in users.users_for_school(school, role="student")]
    staff = ([u.id for u in users.users_for_school(school) if u.role in ("teacher", "principal")
              and u.id != principal.id] if req.audience in ("staff", "everyone") else [])
    nid = new_id("ntc")
    if not ops.claim_notice(notice_id=nid, school_id=school, op_id=req.op_id, title=req.title.strip(),
                            body=req.body.strip(), title_hi=req.title_hi.strip(), body_hi=req.body_hi.strip(),
                            audience=req.audience, section_id=section_id, created_by=principal.id):
        return _out(ops.notice_by_op(school, req.op_id))      # a second writer got there first
    params = {"title": req.title.strip(), "body": req.body.strip(),
              "title_hi": req.title_hi.strip() or req.title.strip(), "body_hi": req.body_hi.strip() or req.body.strip()}
    told: set[str] = set()
    if req.audience in ("students", "everyone") and student_ids:
        told |= {n.user_id for n in notify_safely(school_id=school, user_ids=student_ids, kind="school_notice",
                                                  params=params, link="/school/inbox", dedupe_key=f"notice:{nid}")}
    if req.audience in ("parents", "everyone") and student_ids:
        told |= set(notify_parents_safely(school_id=school, student_ids=student_ids, kind="school_notice",
                                          params=params, dedupe_key=f"notice:{nid}"))
    if staff:
        told |= {n.user_id for n in notify_safely(school_id=school, user_ids=staff, kind="school_notice",
                                                  params=params, link="/school/inbox", dedupe_key=f"notice:{nid}")}
    ops.set_notice_recipients(nid, len(told))
    _audit(principal, {"noticeId": nid, "audience": req.audience, "sectionId": section_id, "recipients": len(told)})
    return _out(next(r for r in ops.notices_for_school(school) if r["id"] == nid))
