"""Routes for a student's office record (ONB-4); the record itself is operations/student_profile.py.

  GET  /admin/students/profiles               every profile in the school
  GET  /admin/students/{student_id}/profile   one
  PUT  /admin/students/{student_id}/profile   change it (audited)
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel

from ..assessment.auth_routes import require_principal
from ..assessment.users import User
from ..curriculum.schemas import Camel
from .routes import store
from .student_profile import clean_apaar_id, clean_dob, clean_phone

router = APIRouter(prefix="/api/v1/admin/students")


class ProfileOut(Camel):
    student_id: str
    name: str = ""
    login: str = ""           # the sign-in name of a student with a PIN login; empty for an emailed student
    section: str = ""
    admission_no: str
    gender: str
    dob: str
    father_name: str
    mother_name: str
    parent_phone: str
    status: str
    transport: bool
    apaar_id: str = ""
    apaar_status: str = "not_started"
    updated_at: str


class ProfileIn(Camel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")
    admission_no: Optional[str] = Field(default=None, max_length=40)
    gender: Optional[Literal["", "male", "female", "other"]] = None
    dob: Optional[str] = Field(default=None, max_length=10)
    father_name: Optional[str] = Field(default=None, max_length=80)
    mother_name: Optional[str] = Field(default=None, max_length=80)
    parent_phone: Optional[str] = Field(default=None, max_length=20)
    status: Optional[Literal["active", "left", "transferred", "passed_out"]] = None
    transport: Optional[bool] = None
    apaar_id: Optional[str] = Field(default=None, max_length=20)
    apaar_status: Optional[Literal["not_started", "consent_pending", "applied", "created", "declined"]] = None


def _out(r: dict, who: Optional[dict] = None) -> ProfileOut:
    who = who or {}
    return ProfileOut(student_id=r["student_id"], name=who.get("name", ""), login=who.get("login", ""),
                      section=who.get("section", ""), admission_no=r["admission_no"], gender=r["gender"], dob=r["dob"],
                      father_name=r["father_name"], mother_name=r["mother_name"], parent_phone=r["parent_phone"],
                      status=r["status"], transport=bool(r["transport"]), apaar_id=r.get("apaar_id", ""),
                      apaar_status=r.get("apaar_status", "not_started"), updated_at=r["updated_at"])


def _audit(action: str, principal: User, details: dict) -> None:
    from ..curriculum.school_model_routes import _audit as audit
    audit(action, principal, details)


def _who(users, cs, school_id: str, student_id: str) -> dict:
    """The name, PIN-login name and class of a student, for the screen."""
    u = users.get(student_id)
    if u is None or u.school_id != school_id:
        return {}
    e = cs.enrollment_for_student(student_id)
    section = ""
    if e is not None and e.section_id:
        sec = cs.get_section(e.section_id)
        section = cs._section_label(sec) if sec else ""
    return {"name": u.name, "login": u.email if u.email.endswith(f"@students.{school_id}") else "",
            "section": section}


def _student_of(principal: User, student_id: str) -> User:
    from ..curriculum import routes as cr
    u = cr._require_users().get(student_id)
    if u is None or u.school_id != principal.school_id or u.role != "student":
        raise HTTPException(404, "no student of your school with that id")
    return u


@router.get("/profiles", response_model=list[ProfileOut])
def list_profiles(principal: User = Depends(require_principal)) -> list[ProfileOut]:
    from ..curriculum import routes as cr
    users, cs = cr._require_users(), cr._require()
    out = []
    for r in store().student_profiles(principal.school_id):
        out.append(_out(r, _who(users, cs, principal.school_id, r["student_id"])))
    return out


@router.get("/{student_id}/profile", response_model=ProfileOut)
def get_profile(student_id: str, principal: User = Depends(require_principal)) -> ProfileOut:
    _student_of(principal, student_id)
    r = store().student_profile(principal.school_id, student_id)
    if r is None:
        raise HTTPException(404, "this student has no profile yet; save one")
    from ..curriculum import routes as cr
    return _out(r, _who(cr._require_users(), cr._require(), principal.school_id, student_id))


@router.put("/{student_id}/profile", response_model=ProfileOut)
def put_profile(student_id: str, req: ProfileIn, principal: User = Depends(require_principal)) -> ProfileOut:
    _student_of(principal, student_id)
    fields: dict = {}
    for key in ("admission_no", "gender", "father_name", "mother_name", "status"):
        v = getattr(req, key)
        if v is not None:
            fields[key] = v.strip() if isinstance(v, str) else v
    if req.dob is not None:
        d, why = clean_dob(req.dob)
        if why:
            raise HTTPException(422, why)
        fields["dob"] = d
    if req.parent_phone is not None:
        p, why = clean_phone(req.parent_phone)
        if why:
            raise HTTPException(422, why)
        fields["parent_phone"] = p
    if req.transport is not None:
        fields["transport"] = req.transport
    if req.apaar_status is not None:
        fields["apaar_status"] = req.apaar_status
    if req.apaar_id is not None:
        a, why = clean_apaar_id(req.apaar_id)
        if why:
            raise HTTPException(422, why)
        fields["apaar_id"] = a
    try:
        row = store().save_student_profile(principal.school_id, student_id, fields, user_id=principal.id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    _audit("student_profile_save", principal, {"studentId": student_id, "fields": sorted(fields)})
    from ..curriculum import routes as cr
    return _out(row, _who(cr._require_users(), cr._require(), principal.school_id, student_id))


class PinOut(Camel):
    login: str
    pin: str


@router.post("/{student_id}/reset-pin", response_model=PinOut)
def reset_pin(student_id: str, principal: User = Depends(require_principal)) -> PinOut:
    """A new one-time PIN for a student who has no email, shown once. Their open sessions end."""
    from ..curriculum import routes as cr
    u = _student_of(principal, student_id)
    try:
        pin = cr._require_users().reset_managed_student_pin(u.id, principal.school_id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    _audit("student_pin_reset", principal, {"studentId": u.id})
    return PinOut(login=u.email, pin=pin)
