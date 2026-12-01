"""HTTP routes for fees (FEE-1; operations/fees.py).

- The principal, or a teacher given the "fees" admin grant, sets the year's
  fee heads, records payments (each gets the school's next receipt number)
  and grants concessions. Every change is audited.
- A parent sees each linked child's statement: every head, what was paid,
  the balance and what is overdue, with the receipts. A student sees their
  own. Each payment recorded tells the child's parents (`fee_receipt`).
- Amounts travel as whole paise. No money moves through AcademicOS.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel

from ..assessment.auth_routes import get_current_user, require_admin
from ..assessment.users import User
from ..curriculum import routes as cr
from ..curriculum.schemas import Camel
from .fees import APPLIES_TO, METHODS, PREVIOUS_DUES_NAME, statement
from .routes import notify_parents_safely, store

router = APIRouter(prefix="/api/v1")

MAX_PAISE = 10_000_000_00          # ten lakh rupees: a typing slip, not a fee


class _Req(Camel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class FeeHeadRequest(_Req):
    academic_year_id: str
    grade: Optional[int] = Field(default=None, ge=-2, le=12)
    name: str = Field(min_length=1, max_length=80)
    amount_paise: int = Field(gt=0, le=MAX_PAISE)
    due_date: str
    applies_to: Literal["all", "transport"] = "all"


class FeeHeadPatch(_Req):
    name: str = Field(min_length=1, max_length=80)
    amount_paise: int = Field(gt=0, le=MAX_PAISE)
    due_date: str


class StudentChargeRequest(_Req):
    name: str = Field(min_length=1, max_length=80)
    amount_paise: int = Field(gt=0, le=MAX_PAISE)
    due_date: str


class MasterRow(_Req):
    grade: int = Field(ge=-2, le=12)
    tuition_paise: int = Field(default=0, ge=0, le=MAX_PAISE)
    transport_paise: int = Field(default=0, ge=0, le=MAX_PAISE)
    other_paise: int = Field(default=0, ge=0, le=MAX_PAISE)


class MasterRequest(_Req):
    academic_year_id: str
    due_date: str
    rows: list[MasterRow] = Field(min_length=1, max_length=20)


class RolloverRequest(_Req):
    from_year_id: str
    to_year_id: str
    due_date: Optional[str] = None
    dry_run: bool = True


class PaymentRequest(_Req):
    student_id: str
    fee_head_id: str
    amount_paise: int = Field(gt=0, le=MAX_PAISE)
    paid_on: Optional[str] = None
    method: Literal["cash", "cheque", "bank", "upi", "card", "other"]
    reference: str = Field(default="", max_length=80)
    remarks: str = Field(default="", max_length=200)


class ConcessionRequest(_Req):
    student_id: str
    fee_head_id: str
    amount_paise: int = Field(ge=0, le=MAX_PAISE)
    reason: str = Field(min_length=1, max_length=200)


class ReverseRequest(_Req):
    reason: str = Field(min_length=1, max_length=200)


class FeeHead(Camel):
    id: str
    academic_year_id: str
    grade: Optional[int] = None
    name: str
    amount_paise: int
    due_date: str
    applies_to: str = "all"
    student_id: Optional[str] = None


class Receipt(Camel):
    id: str
    receipt_no: int
    fee_head_id: str
    fee_head_name: str
    amount_paise: int
    paid_on: str
    method: str
    reference: str = ""
    remarks: str = ""
    # A payment recorded in error and reversed: the receipt stays, marked,
    # and no longer counts towards what was paid.
    reversed: bool = False
    reversal_reason: Optional[str] = None


class StatementRow(Camel):
    head: FeeHead
    concession_paise: int
    paid_paise: int
    balance_paise: int
    status: str                       # paid | part_paid | due | overdue


class FeeStatement(Camel):
    student_id: str
    student_name: str
    rows: list[StatementRow]
    total_paise: int
    concession_paise: int
    paid_paise: int
    balance_paise: int
    overdue_paise: int
    receipts: list[Receipt]


# ---------------- helpers ----------------

def _today() -> str:
    return cr._school_today().isoformat()


def _iso(value: str, what: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise HTTPException(422, f"the {what} must look like 2026-06-01")


def _head(h: dict) -> FeeHead:
    return FeeHead(id=h["id"], academic_year_id=h["academic_year_id"], grade=h["grade"], name=h["name"],
                   amount_paise=h["amount_paise"], due_date=h["due_date"], applies_to=h.get("applies_to") or "all",
                   student_id=h.get("student_id"))


def _audit(action: str, current: User, details: dict) -> None:
    from ..assessment.audit_log import get_audit_log
    get_audit_log(cr._cfg.data_root).append(action, actor=current.id,
                                            details={"schoolId": current.school_id, **details})


def _student(student_id: str, current: User) -> User:
    from ..assessment.authz import require_school_owns_student
    s = require_school_owns_student(cr._require_users(), student_id, current)
    if s.role != "student":
        raise HTTPException(422, "that account is not a student")
    return s


def _place(student_id: str) -> tuple[Optional[str], Optional[int]]:
    """The student's academic year and class, from their enrolment."""
    cs = cr._require()
    e = cs.enrollment_for_student(student_id)
    if e is None or not e.grade_id:
        return None, None
    g = cs.get_grade(e.grade_id)
    return (g.academic_year_id, g.number) if g else (None, None)


def _owned_head(head_id: str, current: User) -> dict:
    h = store().get_fee_head(head_id)
    if h is None or h["school_id"] != current.school_id:
        raise HTTPException(404, "no fee head of your school with that id")
    return h


def fee_statement(student: User, book=None) -> FeeStatement:
    """`book` is the year's head book when the caller already read it (a class list); one student's
    statement reads its own."""
    year, grade = _place(student.id)
    s = store()
    if year and (book is None or book[0] != year):
        book = (year, s.head_book(student.school_id, year))
    heads = book[1].for_student(grade, student.id) if year else []
    payments = s.payments_of(student.school_id, student.id, include_reversed=True)
    kept = [p for p in payments if p["reversed_at"] is None]
    st = statement(heads, kept, s.concessions_of(student.school_id, student.id), _today())
    names = {h["id"]: h["name"] for h in heads}
    for p in payments:
        if p["fee_head_id"] not in names:
            h = s.get_fee_head(p["fee_head_id"])
            names[p["fee_head_id"]] = h["name"] if h else ""
    return FeeStatement(
        student_id=student.id, student_name=student.name,
        rows=[StatementRow(head=_head(r["head"]), concession_paise=r["concession_paise"], paid_paise=r["paid_paise"],
                           balance_paise=r["balance_paise"], status=r["status"]) for r in st["rows"]],
        total_paise=st["total_paise"], concession_paise=st["concession_paise"], paid_paise=st["paid_paise"],
        balance_paise=st["balance_paise"], overdue_paise=st["overdue_paise"],
        receipts=[Receipt(id=p["id"], receipt_no=p["receipt_no"], fee_head_id=p["fee_head_id"],
                          fee_head_name=names.get(p["fee_head_id"], ""), amount_paise=p["amount_paise"],
                          paid_on=p["paid_on"], method=p["method"], reference=p["reference"],
                          remarks=p.get("remarks") or "", reversed=p["reversed_at"] is not None, reversal_reason=p["reversal_reason"])
                  for p in payments])


def _book_of(student: User):
    year, _ = _place(student.id)
    return (year, store().head_book(student.school_id, year)) if year else None


def rupees(paise: int) -> str:
    r, p = divmod(paise, 100)
    return f"Rs {r:,}" + (f".{p:02d}" if p else "")


# ---------------- the school's side ----------------

@router.get("/fees/heads", response_model=list[FeeHead])
def list_heads(academic_year_id: str = Query(alias="academicYearId"),
               current: User = Depends(require_admin("fees"))) -> list[FeeHead]:
    cr._require_school_owns_academic_year(academic_year_id, current)
    return [_head(h) for h in store().fee_heads(current.school_id, academic_year_id)]


@router.post("/fees/heads", response_model=FeeHead)
def create_head(req: FeeHeadRequest, current: User = Depends(require_admin("fees"))) -> FeeHead:
    cr._require_school_owns_academic_year(req.academic_year_id, current)
    h = store().create_fee_head(school_id=current.school_id, academic_year_id=req.academic_year_id, grade=req.grade,
                                name=req.name.strip(), amount_paise=req.amount_paise,
                                due_date=_iso(req.due_date, "due date"), created_by=current.id,
                                applies_to=req.applies_to)
    _audit("fee_head_created", current, {"feeHeadId": h["id"], "grade": req.grade, "amountPaise": req.amount_paise})
    return _head(h)


@router.patch("/fees/heads/{head_id}", response_model=FeeHead)
def change_head(head_id: str, req: FeeHeadPatch, current: User = Depends(require_admin("fees"))) -> FeeHead:
    """Correct a fee's name, amount or due date. What students already paid stays; their balance
    follows the new amount. The old and new values are in the audit log."""
    h = _owned_head(head_id, current)
    row = store().update_fee_head(head_id, name=req.name.strip(), amount_paise=req.amount_paise,
                                  due_date=_iso(req.due_date, "due date"))
    _audit("fee_head_changed", current, {"feeHeadId": head_id, "from": {"name": h["name"], "amountPaise": h["amount_paise"],
                                                                         "dueDate": h["due_date"]},
                                         "to": {"name": row["name"], "amountPaise": row["amount_paise"],
                                                "dueDate": row["due_date"]}})
    return _head(row)


MASTER_HEADS = (("tuition_paise", "Tuition", "all"), ("transport_paise", "Transport", "transport"),
                ("other_paise", "Other charges", "all"))


@router.put("/fees/master", response_model=list[FeeHead])
def set_master(req: MasterRequest, current: User = Depends(require_admin("fees"))) -> list[FeeHead]:
    """The school's fee master: for each class its tuition, transport and other charges for the year,
    charged to every student of that class (transport only to those who use it). Running it again
    updates the amounts in place; a class's charge set to 0 is left as it is, never deleted."""
    cr._require_school_owns_academic_year(req.academic_year_id, current)
    due = _iso(req.due_date, "due date")
    ops, out = store(), []
    grades = [r.grade for r in req.rows]
    if len(set(grades)) != len(grades):
        raise HTTPException(422, "each class appears once in the fee master")
    for row in req.rows:
        for field, name, applies in MASTER_HEADS:
            amount = getattr(row, field)
            if amount <= 0:
                continue
            h = ops.class_head(current.school_id, req.academic_year_id, row.grade, name)
            if h is None:
                h = ops.create_fee_head(school_id=current.school_id, academic_year_id=req.academic_year_id,
                                        grade=row.grade, name=name, amount_paise=amount, due_date=due,
                                        created_by=current.id, applies_to=applies)
                _audit("fee_head_created", current, {"feeHeadId": h["id"], "grade": row.grade, "amountPaise": amount})
            elif (h["amount_paise"], h["due_date"]) != (amount, due):
                h = ops.update_fee_head(h["id"], name=name, amount_paise=amount, due_date=due)
                _audit("fee_head_changed", current, {"feeHeadId": h["id"], "to": {"amountPaise": amount, "dueDate": due}})
            out.append(_head(h))
    return out


@router.post("/fees/students/{student_id}/heads", response_model=FeeStatement)
def charge_student(student_id: str, req: StudentChargeRequest,
                   current: User = Depends(require_admin("fees"))) -> FeeStatement:
    """A charge for one student only: dues brought from last year, a one-off. It shows on their
    statement and nobody else's."""
    student = _student(student_id, current)
    year, _ = _place(student.id)
    if year is None:
        raise HTTPException(422, f"{student.name} is not in a class this year; enrol them first")
    h = store().create_fee_head(school_id=current.school_id, academic_year_id=year, grade=None, name=req.name.strip(),
                                amount_paise=req.amount_paise, due_date=_iso(req.due_date, "due date"),
                                created_by=current.id, student_id=student.id)
    _audit("student_charge_created", current, {"studentId": student.id, "feeHeadId": h["id"],
                                               "amountPaise": req.amount_paise})
    return fee_statement(student)


class RolloverResult(Camel):
    dry_run: bool
    students_with_dues: int
    carried: int
    already_carried: int
    carried_paise: int


@router.post("/fees/rollover", response_model=RolloverResult)
def roll_over(req: RolloverRequest, current: User = Depends(require_admin("fees"))) -> RolloverResult:
    """Carry what each student still owes for one year into the next as "Previous year dues".

    Preview first (`dryRun`, the default). Applying twice carries each student once, because each
    student's carry is claimed by one insert. Students not yet in a class in the new year are
    counted, and their dues are carried too, so they show once the student is placed."""
    if req.from_year_id == req.to_year_id:
        raise HTTPException(422, "choose two different academic years")
    cs = cr._require()
    cr._require_school_owns_academic_year(req.from_year_id, current)
    cr._require_school_owns_academic_year(req.to_year_id, current)
    old, new = cs.get_academic_year(req.from_year_id), cs.get_academic_year(req.to_year_id)
    if new.start_date <= old.start_date:
        raise HTTPException(422, "the new year must start after the year being closed")
    due = _iso(req.due_date, "due date") if req.due_date else new.start_date
    ops = store()
    book = ops.head_book(current.school_id, old.id)
    grades = {g.id: g.number for g in cs.grades_for_year(old.id)}
    done = ops.rollovers(current.school_id, old.id, new.id)
    today = _today()
    owing = []
    for sec in cs.sections_for_year(old.id):
        grade = grades.get(sec.grade_id)
        for e in cs.enrollments_for_section(sec.id):
            st = statement(book.for_student(grade, e.student_id), ops.payments_of(current.school_id, e.student_id),
                           ops.concessions_of(current.school_id, e.student_id), today)
            if st["balance_paise"] > 0:
                owing.append((e.student_id, st["balance_paise"]))
    carried = already = total = 0
    for sid, balance in owing:
        if sid in done:
            already += 1
            continue
        if not req.dry_run and ops.claim_rollover(school_id=current.school_id, from_year_id=old.id,
                                                  to_year_id=new.id, student_id=sid, amount_paise=balance,
                                                  due_date=due, created_by=current.id) is None:
            already += 1
            continue
        carried += 1
        total += balance
    if not req.dry_run:
        _audit("fee_rollover", current, {"fromYearId": old.id, "toYearId": new.id, "students": carried,
                                         "amountPaise": total})
    return RolloverResult(dry_run=req.dry_run, students_with_dues=len(owing), carried=carried, already_carried=already,
                          carried_paise=total)


@router.delete("/fees/heads/{head_id}", response_model=FeeHead)
def delete_head(head_id: str, current: User = Depends(require_admin("fees"))) -> FeeHead:
    h = _owned_head(head_id, current)
    if not store().delete_fee_head(head_id):
        raise HTTPException(409, "payments are recorded against this fee; it cannot be removed")
    _audit("fee_head_deleted", current, {"feeHeadId": head_id})
    return _head(h)


@router.post("/fees/payments", response_model=Receipt)
def record_payment(req: PaymentRequest, current: User = Depends(require_admin("fees"))) -> Receipt:
    """Record money the school received; the receipt number is the school's
    next. The child's parents hear of it."""
    student = _student(req.student_id, current)
    h = _owned_head(req.fee_head_id, current)
    year, grade = _place(student.id)
    if h["academic_year_id"] != year or h["id"] not in {x["id"] for x in _book_heads(student, year, grade)}:
        if h.get("applies_to") == "transport" and (h["grade"] is None or h["grade"] == grade):
            raise HTTPException(422, f"{h['name']} is charged only to students who use the school transport; "
                                     f"mark {student.name} as a transport student first")
        raise HTTPException(422, f"{h['name']} is not charged to {student.name}'s class")
    paid_on = _iso(req.paid_on, "payment date") if req.paid_on else _today()
    if paid_on > _today():
        raise HTTPException(422, "a payment cannot be dated in the future")
    p = store().record_fee_payment(school_id=current.school_id, student_id=student.id, fee_head_id=h["id"],
                                   amount_paise=req.amount_paise, paid_on=paid_on, method=req.method,
                                   reference=req.reference.strip(), remarks=req.remarks.strip(),
                                   recorded_by=current.id)
    _audit("fee_payment_recorded", current, {"studentId": student.id, "feeHeadId": h["id"],
                                             "amountPaise": req.amount_paise, "receiptNo": p["receipt_no"]})
    notify_parents_safely(school_id=current.school_id, student_ids=[student.id], kind="fee_receipt",
                          params={"student": student.name, "amount": rupees(req.amount_paise), "fee": h["name"],
                                  "receipt": str(p["receipt_no"])},
                          dedupe_key=f"feereceipt:{p['id']}:{student.id}")
    return Receipt(id=p["id"], receipt_no=p["receipt_no"], fee_head_id=h["id"], fee_head_name=h["name"],
                   amount_paise=p["amount_paise"], paid_on=p["paid_on"], method=p["method"], reference=p["reference"],
                   remarks=p.get("remarks") or "")


def _book_heads(student: User, year: Optional[str], grade: Optional[int]) -> list[dict]:
    return store().head_book(student.school_id, year).for_student(grade, student.id) if year else []


def _owned_payment(payment_id: str, current: User) -> dict:
    p = store().get_fee_payment(payment_id)
    if p is None or p["school_id"] != current.school_id:
        raise HTTPException(404, "no payment of your school with that id")
    return p


@router.post("/fees/payments/{payment_id}/reverse", response_model=FeeStatement)
def reverse_payment(payment_id: str, req: ReverseRequest,
                    current: User = Depends(require_admin("fees"))) -> FeeStatement:
    """Undo a payment recorded in error. The receipt keeps its number and is
    shown as cancelled with the reason; the student owes that amount again.
    The child's parents hear of it."""
    p = _owned_payment(payment_id, current)
    student = _student(p["student_id"], current)
    reason = req.reason.strip()
    if not store().reverse_fee_payment(payment_id, reason=reason, reversed_by=current.id):
        raise HTTPException(409, f"receipt {p['receipt_no']} is already cancelled")
    h = store().get_fee_head(p["fee_head_id"])
    _audit("fee_payment_reversed", current, {"studentId": student.id, "paymentId": payment_id,
                                             "receiptNo": p["receipt_no"], "amountPaise": p["amount_paise"]})
    notify_parents_safely(school_id=current.school_id, student_ids=[student.id], kind="fee_payment_reversed",
                          params={"student": student.name, "amount": rupees(p["amount_paise"]),
                                  "fee": h["name"] if h else "", "receipt": str(p["receipt_no"]), "reason": reason},
                          dedupe_key=f"feereversed:{payment_id}:{student.id}")
    return fee_statement(student)


@router.put("/fees/concessions", response_model=FeeStatement)
def set_concession(req: ConcessionRequest, current: User = Depends(require_admin("fees"))) -> FeeStatement:
    """Lower what one student owes on one fee (0 removes the concession)."""
    student = _student(req.student_id, current)
    h = _owned_head(req.fee_head_id, current)
    if req.amount_paise > h["amount_paise"]:
        raise HTTPException(422, "a concession cannot be more than the fee")
    store().set_fee_concession(school_id=current.school_id, student_id=student.id, fee_head_id=h["id"],
                               amount_paise=req.amount_paise, reason=req.reason.strip(), created_by=current.id)
    _audit("fee_concession_set", current, {"studentId": student.id, "feeHeadId": h["id"],
                                           "amountPaise": req.amount_paise})
    return fee_statement(student)


@router.get("/fees/students/{student_id}", response_model=FeeStatement)
def student_statement(student_id: str, current: User = Depends(require_admin("fees"))) -> FeeStatement:
    return fee_statement(_student(student_id, current))


def _receipt_file(p: dict, student: User) -> Response:
    """The receipt as a PDF in the school's branding (fee_receipt_pdf.py)."""
    from ..assessment.school_templates import TemplateStore
    from ..curriculum.school_profile import branding_for_school
    from .fee_receipt_pdf import receipt_pdf
    cs = cr._require()
    section = None
    e = cs.enrollment_for_student(student.id)
    if e is not None and e.section_id:
        section = cs.get_section(e.section_id)
    g = cs.get_grade(section.grade_id) if section else None
    h = store().get_fee_head(p["fee_head_id"])
    recorder = cr._require_users().get(p["recorded_by"])
    template = branding_for_school(
        student.school_id,
        TemplateStore(cr._cfg.data_root / "templates" / "templates.sqlite").default_for(student.school_id))
    data = receipt_pdf(receipt=p, student_name=student.name, class_name=f"{g.number}-{section.name}" if g else "",
                       fee_name=h["name"] if h else "", recorded_by=recorder.name if recorder else "the school",
                       amount=rupees(p["amount_paise"]), template=template)
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="receipt-{p["receipt_no"]}.pdf"'})


_PDF = {200: {"content": {"application/pdf": {}}, "description": "the receipt as a PDF"}}


@router.get("/fees/payments/{payment_id}/receipt", response_class=Response, responses=_PDF)
def payment_receipt(payment_id: str, current: User = Depends(require_admin("fees"))) -> Response:
    p = _owned_payment(payment_id, current)
    return _receipt_file(p, _student(p["student_id"], current))


# ---------------- a family's side ----------------

def _own_receipt(payment_id: str, student: User) -> dict:
    p = store().get_fee_payment(payment_id)
    if p is None or p["student_id"] != student.id or p["school_id"] != student.school_id:
        raise HTTPException(404, "no receipt of this student with that id")
    return p


@router.get("/children/{student_id}/fees/receipts/{payment_id}", response_class=Response, responses=_PDF)
def child_receipt(student_id: str, payment_id: str, current: User = Depends(get_current_user)) -> Response:
    from .guardian_routes import _my_child
    child = _my_child(student_id, current)
    return _receipt_file(_own_receipt(payment_id, child), child)


@router.get("/my-fees/receipts/{payment_id}", response_class=Response, responses=_PDF)
def my_receipt(payment_id: str, current: User = Depends(get_current_user)) -> Response:
    if current.role != "student":
        raise HTTPException(403, "this is a student's own receipt; a parent opens their child's")
    return _receipt_file(_own_receipt(payment_id, current), current)

@router.get("/children/{student_id}/fees", response_model=FeeStatement)
def child_fees(student_id: str, current: User = Depends(get_current_user)) -> FeeStatement:
    from .guardian_routes import _my_child
    return fee_statement(_my_child(student_id, current))


@router.get("/my-fees", response_model=FeeStatement)
def my_fees(current: User = Depends(get_current_user)) -> FeeStatement:
    if current.role != "student":
        raise HTTPException(403, "this is a student's own statement; a parent opens their child's")
    return fee_statement(current)


class SectionFeeRow(Camel):
    student_id: str
    name: str
    total_paise: int
    paid_paise: int
    balance_paise: int
    overdue_paise: int


@router.get("/fees/sections/{section_id}", response_model=list[SectionFeeRow])
def section_fees(section_id: str, current: User = Depends(require_admin("fees"))) -> list[SectionFeeRow]:
    """Each student of one class with what they owe: the school's way in to
    a student's statement, and its list of who is behind."""
    section = cr._require_school_owns_section(section_id, current)
    users = cr._require_users()
    out = []
    book = None
    for e in cr._require().enrollments_for_section(section.id):
        u = users.get(e.student_id)
        if u is None:
            continue
        st = fee_statement(u, book)
        book = book or _book_of(u)
        out.append(SectionFeeRow(student_id=u.id, name=u.name, total_paise=st.total_paise, paid_paise=st.paid_paise,
                                 balance_paise=st.balance_paise, overdue_paise=st.overdue_paise))
    return sorted(out, key=lambda r: r.name.lower())
