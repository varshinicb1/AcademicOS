"""Routes for admission enquiries (ADM-1); the record is operations/admissions.py.

  GET    /admissions/enquiries        the school's enquiries, newest first, with counts by status and the follow-ups due
  POST   /admissions/enquiries        record one (idempotent on opId)
  PATCH  /admissions/enquiries/{id}   move its status, set the next follow-up, edit the note or contact
  POST   /admissions/enquiries/{id}/admit   admit the child: a PIN login, a place in a class, an office record
  DELETE /admissions/enquiries/{id}   delete it at once (the family's data, erased)
All principal-only, own school only, audited.
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel

from ..assessment.auth_routes import require_principal
from ..assessment.users import User
from ..curriculum.schemas import Camel
from .admissions import OPEN_STATUSES, STATUSES
from .routes import store
from .student_profile import clean_phone

router = APIRouter(prefix="/api/v1/admissions/enquiries")

Status = Literal["new", "contacted", "visited", "applied", "admitted", "declined", "lost"]


class _In(Camel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class EnquiryIn(_In):
    op_id: str = Field(min_length=8, max_length=64)
    child_name: str = Field(min_length=1, max_length=80)
    grade_sought: int = Field(ge=-2, le=12)          # Nursery/LKG/UKG are -2/-1/0 (curriculum/grade_labels.py)
    parent_name: str = Field(default="", max_length=80)
    parent_phone: str = Field(default="", max_length=20)
    source: str = Field(default="", max_length=60)
    next_follow_up: str = Field(default="", max_length=10)
    note: str = Field(default="", max_length=500)


class EnquiryPatch(_In):
    child_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    grade_sought: Optional[int] = Field(default=None, ge=-2, le=12)
    parent_name: Optional[str] = Field(default=None, max_length=80)
    parent_phone: Optional[str] = Field(default=None, max_length=20)
    source: Optional[str] = Field(default=None, max_length=60)
    status: Optional[Status] = None
    next_follow_up: Optional[str] = Field(default=None, max_length=10)
    note: Optional[str] = Field(default=None, max_length=500)


class EnquiryOut(Camel):
    id: str
    child_name: str
    grade_sought: int
    parent_name: str
    parent_phone: str
    source: str
    status: str
    next_follow_up: str
    note: str
    created_at: str
    updated_at: str


class EnquiriesOut(Camel):
    enquiries: list[EnquiryOut]
    counts: dict[str, int]
    follow_ups_due: int          # open enquiries whose next follow-up is today or earlier


def _out(r: dict) -> EnquiryOut:
    return EnquiryOut(id=r["id"], child_name=r["child_name"], grade_sought=r["grade_sought"],
                      parent_name=r["parent_name"], parent_phone=r["parent_phone"], source=r["source"],
                      status=r["status"], next_follow_up=r["next_follow_up"], note=r["note"],
                      created_at=r["created_at"], updated_at=r["updated_at"])


def _audit(action: str, principal: User, details: dict) -> None:
    from ..curriculum.school_model_routes import _audit as audit
    audit(action, principal, details)       # ids and field names only: never the family's details


def _date(raw: str) -> str:
    from datetime import datetime
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(raw.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    raise HTTPException(422, f"{raw!r} is not a date; write the follow-up date as 2026-12-20 or 20/12/2026")


def _clean(fields: dict) -> dict:
    out = dict(fields)
    if out.get("parent_phone"):
        p, why = clean_phone(out["parent_phone"])
        if why:
            raise HTTPException(422, why)
        out["parent_phone"] = p
    if out.get("next_follow_up"):
        out["next_follow_up"] = _date(out["next_follow_up"])
    for k in ("child_name", "parent_name", "source", "note"):
        if k in out and out[k] is not None:
            out[k] = " ".join(out[k].split())
    return out


@router.get("", response_model=EnquiriesOut)
def list_enquiries(principal: User = Depends(require_principal)) -> EnquiriesOut:
    from ..curriculum import routes as cr
    rows = store().enquiries(principal.school_id)
    today = cr._school_today().isoformat()
    counts = {s: 0 for s in STATUSES}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    due = sum(1 for r in rows if r["status"] in OPEN_STATUSES and r["next_follow_up"] and r["next_follow_up"] <= today)
    return EnquiriesOut(enquiries=[_out(r) for r in rows], counts=counts, follow_ups_due=due)


@router.post("", response_model=EnquiryOut)
def add_enquiry(req: EnquiryIn, principal: User = Depends(require_principal)) -> EnquiryOut:
    from ..curriculum.store import new_id
    ops = store()
    earlier = ops.enquiry_by_op(principal.school_id, req.op_id)
    if earlier is not None:
        return _out(earlier)
    fields = _clean(req.model_dump(exclude={"op_id"}))
    eid = new_id("enq")
    row = ops.add_enquiry(enquiry_id=eid, school_id=principal.school_id, op_id=req.op_id, fields=fields,
                          created_by=principal.id)
    if row is None:                                   # a second writer with the same opId got there first
        return _out(ops.enquiry_by_op(principal.school_id, req.op_id))
    _audit("admission_enquiry_added", principal, {"enquiryId": eid})
    return _out(row)


@router.patch("/{enquiry_id}", response_model=EnquiryOut)
def change_enquiry(enquiry_id: str, req: EnquiryPatch, principal: User = Depends(require_principal)) -> EnquiryOut:
    ops = store()
    if ops.enquiry(principal.school_id, enquiry_id) is None:
        raise HTTPException(404, "no enquiry of your school with that id; reload the list")
    fields = _clean(req.model_dump(exclude_unset=True))
    row = ops.update_enquiry(principal.school_id, enquiry_id, fields)
    _audit("admission_enquiry_changed", principal, {"enquiryId": enquiry_id, "fields": sorted(fields)})
    return _out(row)


@router.delete("/{enquiry_id}")
def delete_enquiry(enquiry_id: str, principal: User = Depends(require_principal)) -> dict:
    if not store().delete_enquiry(principal.school_id, enquiry_id):
        raise HTTPException(404, "no enquiry of your school with that id; reload the list")
    _audit("admission_enquiry_deleted", principal, {"enquiryId": enquiry_id})
    return {"deleted": True}


class AdmitIn(_In):
    section_id: str = Field(min_length=1, max_length=80)
    admission_no: str = Field(min_length=1, max_length=40)


class AdmitOut(Camel):
    student_id: str
    name: str
    login: str
    pin: str                   # shown once; only a salted hash is kept
    enquiry: EnquiryOut


@router.post("/{enquiry_id}/admit", response_model=AdmitOut)
def admit(enquiry_id: str, req: AdmitIn, principal: User = Depends(require_principal)) -> AdmitOut:
    """Turn an enquiry into a student (ADM-1): the same PIN login a class upload makes (ONB-3), a place in the
    chosen class, and an office record holding the admission number and the parent's mobile. The enquiry becomes
    `admitted`. Refused, with nothing made, when the enquiry is already admitted, the admission number is in use,
    or the class is another school's. The PIN is returned once."""
    from ..assessment.users import EmailAlreadyRegistered
    from ..curriculum import routes as cr
    ops = store()
    row = ops.enquiry(principal.school_id, enquiry_id)
    if row is None:
        raise HTTPException(404, "no enquiry of your school with that id; reload the list")
    if row["status"] == "admitted":
        raise HTTPException(409, "this child was already admitted; find them under Student records")
    section = cr._require_school_owns_section(req.section_id, principal)
    adm = req.admission_no.strip()
    if ops.student_by_admission(principal.school_id, adm) is not None:
        raise HTTPException(409, f"admission number {adm} already belongs to another student; choose a new one")
    users = cr._require_users()
    try:
        user, pin = users.register_managed_student(school_id=principal.school_id, name=row["child_name"],
                                                   admission_no=adm)
    except EmailAlreadyRegistered:
        raise HTTPException(409, f"admission number {adm} already has a sign-in; choose a new one") from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    cr._require().enroll_student(school_id=principal.school_id, student_id=user.id, section_id=section.id)
    fields = {"admission_no": adm}
    if row["parent_phone"]:
        fields["parent_phone"] = row["parent_phone"]
    ops.save_student_profile(principal.school_id, user.id, fields, user_id=principal.id)
    done = ops.update_enquiry(principal.school_id, enquiry_id, {"status": "admitted"})
    _audit("admission_enquiry_admitted", principal, {"enquiryId": enquiry_id, "studentId": user.id,
                                                      "sectionId": section.id})
    return AdmitOut(student_id=user.id, name=user.name, login=user.email, pin=pin, enquiry=_out(done))
