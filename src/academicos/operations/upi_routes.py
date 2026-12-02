"""HTTP routes for UPI fee payment without a gateway (FEE-UPI-1; the model and its limits are in upi.py).

  GET  /api/v1/fees/upi-settings                       the school's UPI address and whether the feature is on (fees admin)
  PUT  /api/v1/fees/upi-settings                       set it, or clear it to turn the feature off (fees admin; audited)
  POST /api/v1/children/{id}/fees/upi-intents          a parent starts a payment: the link and a reference
  POST /api/v1/children/{id}/fees/upi-intents/{iid}/paid   the parent says they paid, with the bank's UTR (a claim)
  GET  /api/v1/fees/upi-intents                        the office's list, claimed ones first (fees admin)
  POST /api/v1/fees/upi-intents/{iid}/confirm          the office confirms against its statement: records the payment
  POST /api/v1/fees/upi-intents/{iid}/reject           the office declines a claim, with a reason
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from ..assessment.auth_routes import get_current_user, require_admin
from ..assessment.users import User
from ..curriculum.schemas import CamelRequest, Camel
from . import upi
from .fee_routes import _audit, _owned_head, _place, _student, _today, fee_statement, rupees
from .routes import notify_parents_safely, store

router = APIRouter(prefix="/api/v1")

OFF = "UPI payment is not switched on for this school. The office sets its UPI address in the fee settings."


class SettingsOut(Camel):
    enabled: bool
    vpa: str = ""
    payee_name: str = ""
    how_it_works: str = ("Parents pay your UPI address from any UPI app, then tell the office with the bank's UPI "
                         "reference. AcademicOS never touches the money and does not know it arrived: the office "
                         "confirms each claim against its bank statement.")


class SettingsIn(CamelRequest):
    # Empty vpa switches the feature off.
    vpa: str = Field(default="", max_length=256)
    payee_name: str = Field(default="", max_length=80)


def _settings(school_id: str) -> SettingsOut:
    r = store().upi_settings(school_id)
    return SettingsOut(enabled=r is not None, vpa=r["vpa"] if r else "", payee_name=r["payee_name"] if r else "")


@router.get("/fees/upi-settings", response_model=SettingsOut)
def get_settings(current: User = Depends(require_admin("fees"))) -> SettingsOut:
    return _settings(current.school_id)


@router.put("/fees/upi-settings", response_model=SettingsOut)
def put_settings(req: SettingsIn, current: User = Depends(require_admin("fees"))) -> SettingsOut:
    if not req.vpa.strip():
        store().clear_upi_settings(current.school_id)
        _audit("upi_settings_cleared", current, {})
        return _settings(current.school_id)
    vpa, why = upi.clean_vpa(req.vpa)
    if why:
        raise HTTPException(422, why)
    payee = " ".join(req.payee_name.split())
    if len(payee) < 2:
        raise HTTPException(422, "enter the name the bank shows for this UPI address (the school's account name)")
    store().save_upi_settings(current.school_id, vpa, payee, current.id)
    _audit("upi_settings_saved", current, {"vpa": vpa, "payee": payee})
    return _settings(current.school_id)


class IntentRequest(CamelRequest):
    fee_head_id: str
    amount_paise: int = Field(gt=0, le=10_000_000_00)


class IntentOut(Camel):
    id: str
    student_id: str
    fee_head_id: str
    fee_head_name: str = ""
    amount_paise: int
    reference: str
    status: str
    utr: str = ""
    created_at: str
    claimed_at: Optional[str] = None
    decision_note: str = ""
    payment_id: Optional[str] = None
    # Only while the payment is still to be made.
    upi_link: Optional[str] = None
    payee_name: Optional[str] = None
    vpa: Optional[str] = None
    student_name: str = ""


def _out(r: dict, *, link: bool, student_name: str = "") -> IntentOut:
    head = store().get_fee_head(r["fee_head_id"]) or {}
    cfg = store().upi_settings(r["school_id"])
    pay = link and r["status"] == "created" and cfg is not None
    return IntentOut(
        id=r["id"], student_id=r["student_id"], fee_head_id=r["fee_head_id"], fee_head_name=head.get("name", ""),
        amount_paise=r["amount_paise"], reference=r["reference"], status=r["status"], utr=r["utr"],
        created_at=r["created_at"], claimed_at=r["claimed_at"], decision_note=r["decision_note"],
        payment_id=r["payment_id"], student_name=student_name,
        upi_link=upi.upi_uri(vpa=cfg["vpa"], payee=cfg["payee_name"], amount_paise=r["amount_paise"],
                             reference=r["reference"], note=f"School fee {r['reference']}") if pay else None,
        payee_name=cfg["payee_name"] if pay else None, vpa=cfg["vpa"] if pay else None)


def _child(student_id: str, current: User) -> User:
    from .guardian_routes import _my_child
    return _my_child(student_id, current)


class ChildUpiOut(Camel):
    enabled: bool
    payee_name: str = ""
    intents: list[IntentOut]


@router.get("/children/{student_id}/fees/upi", response_model=ChildUpiOut)
def child_upi(student_id: str, current: User = Depends(get_current_user)) -> ChildUpiOut:
    """Whether the school takes UPI, and this child's payments so far, newest first. A payment not yet made
    carries its link so a parent can come back to it. Only a linked parent."""
    child = _child(student_id, current)
    cfg = store().upi_settings(child.school_id)
    rows = sorted(store().upi_intents(child.school_id, student_id=child.id), key=lambda r: r["created_at"], reverse=True)
    return ChildUpiOut(enabled=cfg is not None, payee_name=cfg["payee_name"] if cfg else "",
                       intents=[_out(r, link=True) for r in rows])


@router.post("/children/{student_id}/fees/upi-intents", response_model=IntentOut, status_code=201)
def start(student_id: str, req: IntentRequest, current: User = Depends(get_current_user)) -> IntentOut:
    """A linked parent starts a payment of part or all of one fee. The amount cannot exceed what is still owed
    on it, counting payments already claimed and not yet decided, so two taps cannot overpay."""
    child = _child(student_id, current)
    if store().upi_settings(child.school_id) is None:
        raise HTTPException(409, OFF)
    st = fee_statement(child)
    row = next((r for r in st.rows if r.head.id == req.fee_head_id), None)
    if row is None:
        raise HTTPException(422, "that fee is not charged to this child")
    pending = sum(i["amount_paise"] for i in store().upi_intents(child.school_id, student_id=child.id)
                  if i["fee_head_id"] == req.fee_head_id and i["status"] in ("created", "claimed"))
    owed = row.balance_paise - pending
    if owed <= 0:
        raise HTTPException(409, "nothing is left to pay on this fee, or a payment for all of it is already waiting "
                                 "for the office")
    if req.amount_paise > owed:
        raise HTTPException(422, f"at most {rupees(owed)} can be paid on this fee now")
    r = store().add_upi_intent(school_id=child.school_id, student_id=child.id, fee_head_id=req.fee_head_id,
                               amount_paise=req.amount_paise, by=current.id)
    _audit("upi_intent_created", current, {"studentId": child.id, "intentId": r["id"], "amountPaise": req.amount_paise,
                                           "reference": r["reference"]})
    return _out(r, link=True)


class PaidRequest(CamelRequest):
    utr: str = Field(max_length=40)


@router.post("/children/{student_id}/fees/upi-intents/{intent_id}/paid", response_model=IntentOut)
def paid(student_id: str, intent_id: str, req: PaidRequest, current: User = Depends(get_current_user)) -> IntentOut:
    child = _child(student_id, current)
    r = store().upi_intent(intent_id)
    if r is None or r["student_id"] != child.id or r["school_id"] != child.school_id:
        raise HTTPException(404, "no such payment for this child")
    utr, why = upi.clean_utr(req.utr)
    if why:
        raise HTTPException(422, why)
    if not store().claim_upi_intent(intent_id, utr):
        raise HTTPException(409, "this payment was already reported; the office will check it")
    _audit("upi_intent_claimed", current, {"studentId": child.id, "intentId": intent_id, "utr": utr})
    return _out(store().upi_intent(intent_id), link=False)


@router.get("/fees/upi-intents", response_model=list[IntentOut])
def office_list(status: Optional[str] = Query(default=None), current: User = Depends(require_admin("fees"))) -> list[IntentOut]:
    if status and status not in upi.STATUSES:
        raise HTTPException(422, f"status is one of {', '.join(upi.STATUSES)}")
    from ..curriculum import routes as cr
    users = cr._require_users()
    rows = store().upi_intents(current.school_id, status=status)
    rows.sort(key=lambda r: (r["status"] != "claimed", r["created_at"]), reverse=False)
    return [_out(r, link=False, student_name=getattr(users.get(r["student_id"]), "name", "")) for r in rows]


def _intent(intent_id: str, current: User) -> dict:
    r = store().upi_intent(intent_id)
    if r is None or r["school_id"] != current.school_id:
        raise HTTPException(404, "no such payment in your school")
    return r


class ConfirmRequest(CamelRequest):
    note: str = Field(default="", max_length=200)


@router.post("/fees/upi-intents/{intent_id}/confirm", response_model=IntentOut)
def confirm(intent_id: str, req: ConfirmRequest, current: User = Depends(require_admin("fees"))) -> IntentOut:
    """The office has seen the money in its bank statement. Records the payment as UPI with the UTR as its reference
    (a receipt number, the parents told) exactly as a counter payment is. Once only; one UTR confirms one claim."""
    r = _intent(intent_id, current)
    if r["status"] != "claimed":
        raise HTTPException(409, f"this payment is {r['status']}, not waiting to be confirmed")
    student = _student(r["student_id"], current)
    _owned_head(r["fee_head_id"], current)
    if not store().decide_upi_intent(intent_id, to="confirmed", by=current.id, note=" ".join(req.note.split())):
        raise HTTPException(409, "this payment was already decided, or its UPI reference is already on a confirmed "
                                 "payment")
    try:
        p = store().record_fee_payment(school_id=current.school_id, student_id=student.id,
                                       fee_head_id=r["fee_head_id"], amount_paise=r["amount_paise"],
                                       paid_on=_today(), method="upi", reference=r["utr"],
                                       remarks=f"UPI {r['reference']}", recorded_by=current.id)
    except Exception:
        store().revert_upi_intent(intent_id)
        raise
    store().link_upi_payment(intent_id, p["id"])
    _audit("upi_intent_confirmed", current, {"studentId": student.id, "intentId": intent_id, "paymentId": p["id"],
                                             "receiptNo": p["receipt_no"], "amountPaise": r["amount_paise"],
                                             "utr": r["utr"]})
    head = store().get_fee_head(r["fee_head_id"]) or {}
    notify_parents_safely(school_id=current.school_id, student_ids=[student.id], kind="fee_receipt",
                          params={"student": student.name, "amount": rupees(r["amount_paise"]),
                                  "fee": head.get("name", ""), "receipt": str(p["receipt_no"])},
                          dedupe_key=f"feereceipt:{p['id']}:{student.id}")
    return _out(store().upi_intent(intent_id), link=False, student_name=student.name)


class RejectRequest(CamelRequest):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/fees/upi-intents/{intent_id}/reject", response_model=IntentOut)
def reject(intent_id: str, req: RejectRequest, current: User = Depends(require_admin("fees"))) -> IntentOut:
    r = _intent(intent_id, current)
    if not store().decide_upi_intent(intent_id, to="rejected", by=current.id, note=" ".join(req.reason.split())):
        raise HTTPException(409, f"this payment is {r['status']}, not waiting to be decided")
    _audit("upi_intent_rejected", current, {"intentId": intent_id, "studentId": r["student_id"]})
    return _out(store().upi_intent(intent_id), link=False)
