"""HTTP routes for staff records and payroll (PAY-1; operations/payroll.py).

Who may do what
- The principal, or a teacher the principal granted `payroll`, keeps the staff list and the
  monthly pay. Nobody else reads either: not another teacher, not a parent, not a student, and
  never another school.
- A staff member with a linked account reads only their own paid months (`/my-payslips`).
- Two people for one payment: a month is approved by someone other than the person who prepared
  it, unless the principal does it. A paid month is reversed with a reason, never edited.
- Every change is audited, and every read of a list of salaries is logged as a personal-data read.
- Amounts travel as whole paise. No money moves through AcademicOS; this records what the school
  paid from its own bank.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel

from ..assessment.auth_routes import get_current_user, require_admin
from ..assessment.users import User
from ..curriculum import routes as cr
from ..curriculum.schemas import Camel
from .payroll import PayrollError, valid_month
from .routes import store

router = APIRouter(prefix="/api/v1")

MAX_PAISE = 10_000_000_00          # ten lakh rupees a month is a typing slip, not a salary
_PHONE = re.compile(r"^(\+?91)?[6-9]\d{9}$")
_CODE = re.compile(r"^[A-Za-z0-9._/-]{1,30}$")


class _Req(Camel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class StaffRequest(_Req):
    staff_code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=120)
    department: str = Field(default="", max_length=80)
    designation: str = Field(default="", max_length=80)
    phone: str = Field(default="", max_length=20)
    joining_date: Optional[str] = None
    user_id: Optional[str] = None


class StaffPatch(_Req):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    department: Optional[str] = Field(default=None, max_length=80)
    designation: Optional[str] = Field(default=None, max_length=80)
    phone: Optional[str] = Field(default=None, max_length=20)
    joining_date: Optional[str] = None
    status: Optional[Literal["active", "left"]] = None
    user_id: Optional[str] = None


class PayMonthRequest(_Req):
    staff_id: str
    month: str
    basic_paise: int = Field(ge=0, le=MAX_PAISE)
    allowances_paise: int = Field(default=0, ge=0, le=MAX_PAISE)
    deductions_paise: int = Field(default=0, ge=0, le=MAX_PAISE)
    note: str = Field(default="", max_length=200)


class PayMonthPatch(_Req):
    basic_paise: int = Field(ge=0, le=MAX_PAISE)
    allowances_paise: int = Field(default=0, ge=0, le=MAX_PAISE)
    deductions_paise: int = Field(default=0, ge=0, le=MAX_PAISE)
    note: str = Field(default="", max_length=200)


class CopyRequest(_Req):
    from_month: str
    to_month: str


class PayRequest(_Req):
    paid_on: str
    method: Literal["bank", "cash", "cheque", "upi", "other"]
    reference: str = Field(default="", max_length=80)


class ReasonRequest(_Req):
    reason: str = Field(min_length=1, max_length=200)


class Staff(Camel):
    id: str
    staff_code: str
    name: str
    department: str
    designation: str
    phone: str
    joining_date: Optional[str] = None
    status: str
    user_id: Optional[str] = None


class PayMonth(Camel):
    id: str
    staff_id: str
    staff_code: str = ""
    staff_name: str = ""
    department: str = ""
    month: str
    basic_paise: int
    allowances_paise: int
    deductions_paise: int
    net_paise: int
    status: str
    note: str
    paid_on: Optional[str] = None
    pay_method: Optional[str] = None
    pay_reference: str = ""


class PayEvent(Camel):
    action: str
    actor: str
    at: str
    details: dict


class PayrollSummary(Camel):
    month: str
    active_staff: int
    staff_with_pay: int
    total_net_paise: int
    paid_paise: int
    unpaid_paise: int


class CopyResult(Camel):
    created: int
    skipped: int


# ---------------- helpers ----------------

def _iso(value: Optional[str], what: str) -> Optional[str]:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise HTTPException(422, f"the {what} must look like 2026-06-01")


def _month(value: str) -> str:
    if not valid_month(value):
        raise HTTPException(422, "the month must look like 2026-06")
    return value


def _phone(value: str) -> str:
    v = re.sub(r"[\s-]", "", value or "")
    if v and not _PHONE.match(v):
        raise HTTPException(422, "the phone must be a 10-digit Indian mobile number")
    return v


def _audit(action: str, current: User, details: dict) -> None:
    from ..assessment.audit_log import get_audit_log
    get_audit_log(cr._cfg.data_root).append(action, actor=current.id,
                                            details={"schoolId": current.school_id, **details})


def _log_read(current: User, what: str, ids: list[str]) -> None:
    if not ids:
        return
    from ..assessment.audit_log import get_audit_log, record_pii_read
    record_pii_read(get_audit_log(cr._cfg.data_root), actor=current.id, what=what, staffIds=sorted(set(ids)))


def _staff(s: dict) -> Staff:
    return Staff(id=s["id"], staff_code=s["staff_code"], name=s["name"], department=s["department"],
                 designation=s["designation"], phone=s["phone"], joining_date=s["joining_date"], status=s["status"],
                 user_id=s["user_id"])


def _month_row(p: dict, staff: Optional[dict] = None) -> PayMonth:
    return PayMonth(
        id=p["id"], staff_id=p["staff_id"], staff_code=p.get("staff_code") or (staff or {}).get("staff_code", ""),
        staff_name=p.get("staff_name") or (staff or {}).get("name", ""),
        department=p.get("department") or (staff or {}).get("department", ""), month=p["month"],
        basic_paise=p["basic_paise"], allowances_paise=p["allowances_paise"], deductions_paise=p["deductions_paise"],
        net_paise=p["net_paise"], status=p["status"], note=p["note"], paid_on=p["paid_on"],
        pay_method=p["pay_method"], pay_reference=p["pay_reference"])


def _owned_staff(staff_id: str, current: User) -> dict:
    s = store().get_staff(staff_id)
    if s is None or s["school_id"] != current.school_id:
        raise HTTPException(404, "no staff member of your school with that id")
    return s


def _owned_month(payroll_id: str, current: User) -> dict:
    p = store().get_pay_month(payroll_id)
    if p is None or p["school_id"] != current.school_id:
        raise HTTPException(404, "no pay month of your school with that id")
    return p


def _link_user(user_id: Optional[str], current: User, own_staff_id: Optional[str] = None) -> Optional[str]:
    if not user_id:
        return None
    u = cr._require_users().get(user_id)
    if u is None or u.school_id != current.school_id or u.role not in ("teacher", "principal"):
        raise HTTPException(422, "link a teacher or principal account of your school, or leave it empty")
    other = store().staff_for_user(current.school_id, user_id)
    if other is not None and other["id"] != own_staff_id:
        raise HTTPException(409, f"that account is already linked to {other['name']}")
    return user_id


def _change(call, *args, **kw):
    try:
        return call(*args, **kw)
    except PayrollError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))


# ---------------- staff ----------------

@router.get("/payroll/staff", response_model=list[Staff])
def list_staff(current: User = Depends(require_admin("payroll"))) -> list[Staff]:
    rows = store().staff_list(current.school_id)
    _log_read(current, "staff_list", [r["id"] for r in rows])
    return [_staff(r) for r in rows]


@router.post("/payroll/staff", response_model=Staff)
def add_staff(req: StaffRequest, current: User = Depends(require_admin("payroll"))) -> Staff:
    code = req.staff_code.strip()
    if not _CODE.match(code):
        raise HTTPException(422, "the staff id can use letters, digits and . _ / - only")
    row = store().create_staff(
        school_id=current.school_id, staff_code=code, name=req.name.strip(), department=req.department.strip(),
        designation=req.designation.strip(), phone=_phone(req.phone), joining_date=_iso(req.joining_date, "joining date"),
        user_id=_link_user(req.user_id, current), by=current.id)
    if row is None:
        raise HTTPException(409, f"staff id {code} is already used in your school")
    _audit("staff_added", current, {"staffId": row["id"], "staffCode": code})
    return _staff(row)


@router.patch("/payroll/staff/{staff_id}", response_model=Staff)
def change_staff(staff_id: str, req: StaffPatch, current: User = Depends(require_admin("payroll"))) -> Staff:
    s = _owned_staff(staff_id, current)
    fields = {}
    for k, v in req.model_dump(exclude_unset=True).items():
        if k == "phone":
            v = _phone(v or "")
        elif k == "joining_date":
            v = _iso(v, "joining date")
        elif k == "user_id":
            v = _link_user(v, current, s["id"])
        elif isinstance(v, str):
            v = v.strip()
        fields[k] = v
    row = store().update_staff(s["id"], by=current.id, **fields)
    _audit("staff_changed", current, {"staffId": s["id"], "fields": sorted(fields)})
    return _staff(row)


# ---------------- pay months ----------------

@router.get("/payroll/months", response_model=list[PayMonth])
def list_months(month: str, current: User = Depends(require_admin("payroll"))) -> list[PayMonth]:
    rows = store().pay_months(current.school_id, _month(month))
    _log_read(current, "payroll_month", [r["staff_id"] for r in rows])
    return [_month_row(r) for r in rows]


@router.get("/payroll/months/export", response_class=Response)
def export_month(month: str, current: User = Depends(require_admin("payroll"))) -> Response:
    """The month's register as CSV, for the school's bank upload or its auditor."""
    rows = store().pay_months(current.school_id, _month(month))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["staff_id", "name", "department", "month", "basic", "allowances", "deductions", "net", "status",
                "paid_on", "method", "reference"])
    for r in rows:
        w.writerow([_safe(r["staff_code"]), _safe(r["staff_name"]), _safe(r["department"]), r["month"],
                    _rs(r["basic_paise"]), _rs(r["allowances_paise"]), _rs(r["deductions_paise"]), _rs(r["net_paise"]),
                    r["status"], r["paid_on"] or "", r["pay_method"] or "", _safe(r["pay_reference"])])
    _audit("payroll_exported", current, {"month": month, "rows": len(rows)})
    _log_read(current, "payroll_export", [r["staff_id"] for r in rows])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="payroll-{month}.csv"',
                             "Cache-Control": "no-store"})


def _rs(paise: int) -> str:
    return f"{paise // 100}.{paise % 100:02d}"


def _safe(v: str) -> str:
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


@router.post("/payroll/months", response_model=PayMonth)
def prepare_month(req: PayMonthRequest, current: User = Depends(require_admin("payroll"))) -> PayMonth:
    s = _owned_staff(req.staff_id, current)
    if s["status"] != "active":
        raise HTTPException(422, f"{s['name']} has left; reopen their record before paying them")
    row = _change(store().create_pay_month, school_id=current.school_id, staff_id=s["id"], month=_month(req.month),
                  basic_paise=req.basic_paise, allowances_paise=req.allowances_paise,
                  deductions_paise=req.deductions_paise, note=req.note.strip(), by=current.id)
    if row is None:
        raise HTTPException(409, f"{s['name']} already has a pay row for {req.month}; edit the draft, or reverse "
                                 "the paid month first")
    _audit("payroll_prepared", current, {"payrollId": row["id"], "staffId": s["id"], "month": req.month})
    return _month_row(row, s)


@router.post("/payroll/months/copy", response_model=CopyResult)
def copy_month(req: CopyRequest, current: User = Depends(require_admin("payroll"))) -> CopyResult:
    """Draft this month for every active staff member from their figures last month. Anyone who
    already has a row this month is left alone, so running it twice adds nothing."""
    src, dst = _month(req.from_month), _month(req.to_month)
    if src >= dst:
        raise HTTPException(422, "copy from an earlier month into a later one")
    ops = store()
    active = {s["id"]: s for s in ops.staff_list(current.school_id) if s["status"] == "active"}
    made = skipped = 0
    for p in ops.pay_months(current.school_id, src):
        if p["status"] == "reversed" or p["staff_id"] not in active:
            skipped += 1
            continue
        row = ops.create_pay_month(school_id=current.school_id, staff_id=p["staff_id"], month=dst,
                                   basic_paise=p["basic_paise"], allowances_paise=p["allowances_paise"],
                                   deductions_paise=p["deductions_paise"], note="", by=current.id)
        made, skipped = (made + 1, skipped) if row else (made, skipped + 1)
    _audit("payroll_copied", current, {"from": src, "to": dst, "created": made})
    return CopyResult(created=made, skipped=skipped)


@router.patch("/payroll/months/{payroll_id}", response_model=PayMonth)
def edit_month(payroll_id: str, req: PayMonthPatch, current: User = Depends(require_admin("payroll"))) -> PayMonth:
    p = _owned_month(payroll_id, current)
    row = _change(store().edit_draft, p["id"], basic_paise=req.basic_paise, allowances_paise=req.allowances_paise,
                  deductions_paise=req.deductions_paise, note=req.note.strip(), by=current.id)
    _audit("payroll_edited", current, {"payrollId": p["id"], "month": p["month"]})
    return _month_row(row, store().get_staff(p["staff_id"]))


def _step(payroll_id: str, current: User, to: str, **kw) -> PayMonth:
    p = _owned_month(payroll_id, current)
    if to == "approved" and p["created_by"] == current.id and current.role != "principal":
        raise HTTPException(403, "someone other than the person who prepared this month approves it; ask the "
                                 "principal or another payroll holder")
    row = _change(store().move_pay_month, p["id"], to, by=current.id, **kw)
    _audit(f"payroll_{to}", current, {"payrollId": p["id"], "month": p["month"], "staffId": p["staff_id"],
                                      "netPaise": p["net_paise"]})
    return _month_row(row, store().get_staff(p["staff_id"]))


@router.post("/payroll/months/{payroll_id}/approve", response_model=PayMonth)
def approve_month(payroll_id: str, current: User = Depends(require_admin("payroll"))) -> PayMonth:
    return _step(payroll_id, current, "approved")


@router.post("/payroll/months/{payroll_id}/reopen", response_model=PayMonth)
def reopen_month(payroll_id: str, current: User = Depends(require_admin("payroll"))) -> PayMonth:
    return _step(payroll_id, current, "draft")


@router.post("/payroll/months/{payroll_id}/pay", response_model=PayMonth)
def pay_month(payroll_id: str, req: PayRequest, current: User = Depends(require_admin("payroll"))) -> PayMonth:
    paid_on = _iso(req.paid_on, "payment date")
    if paid_on > cr._school_today().isoformat():
        raise HTTPException(422, "a payment cannot be dated in the future")
    return _step(payroll_id, current, "paid", paid_on=paid_on, pay_method=req.method, pay_reference=req.reference.strip())


@router.post("/payroll/months/{payroll_id}/reverse", response_model=PayMonth)
def reverse_month(payroll_id: str, req: ReasonRequest, current: User = Depends(require_admin("payroll"))) -> PayMonth:
    return _step(payroll_id, current, "reversed", reason=req.reason.strip())


@router.get("/payroll/months/{payroll_id}/events", response_model=list[PayEvent])
def month_events(payroll_id: str, current: User = Depends(require_admin("payroll"))) -> list[PayEvent]:
    import json
    p = _owned_month(payroll_id, current)
    return [PayEvent(action=e["action"], actor=e["actor"], at=e["at"], details=json.loads(e["details"] or "{}"))
            for e in store().payroll_events_of(p["id"])]


@router.get("/payroll/summary", response_model=PayrollSummary)
def summary(month: str, current: User = Depends(require_admin("payroll"))) -> PayrollSummary:
    """The dashboard tile: staff, what the month costs, what is paid and what is still to pay."""
    return PayrollSummary(**store().payroll_summary(current.school_id, _month(month)))


# ---------------- a staff member's own pay ----------------

@router.get("/my-payslips", response_model=list[PayMonth])
def my_payslips(current: User = Depends(get_current_user)) -> list[PayMonth]:
    """The signed-in staff member's own paid months, newest first. A draft is not shown until paid."""
    if current.role not in ("teacher", "principal"):
        raise HTTPException(403, "payslips are for school staff")
    s = store().staff_for_user(current.school_id, current.id)
    if s is None:
        return []
    return [_month_row(p, s) for p in store().pay_months_of(current.school_id, s["id"]) if p["status"] == "paid"]
