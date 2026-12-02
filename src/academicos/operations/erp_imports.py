"""Uploads for the sheets a school's office already keeps: its fee master, each student's opening
fee position, its staff list and its salary sheet (ERP-3).

They plug into the same harness as every other upload (preview, row errors, dry-run equals apply,
idempotent re-upload, nothing written until the person applies), by adding their kinds to the
tables in import_routes.py. Column names are the ones the reference ERP's exports use, with the
common spellings of each, so its sheets need renaming at most.

What is deliberately NOT read
- A password, PIN or login column is refused outright (`refuse_credentials`): AcademicOS never
  needs the old system's passwords, and a file that carries them should not be uploaded anywhere.
- Bank account, PAN and Aadhaar columns are not columns of any kind here, so they are reported as
  "not understood" and dropped.
- Salary figures are never written into a row message, a log line or the audit entry; the message says
  "add 2026-05 pay for T-001 (draft)", not how much. (The preview still shows the principal the cells of
  their own file, so they can check it.)

Kinds that touch salaries (`staff`, `payroll`) may be sent only by the principal or a teacher
granted `payroll` (`SENSITIVE_KINDS`, checked in import_routes.bulk_import).
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from ..curriculum.grade_labels import grade_label, parse_grade
from .fees import PREVIOUS_DUES_NAME, upsert_master_head
from .payroll import valid_month
from .student_profile import clean_phone

COLUMNS: dict[str, list[str]] = {
    "fee_master": ["grade", "tuition_rupees", "transport_rupees", "other_rupees", "due_date"],
    "fee_dues": ["admission_no", "previous_due_rupees", "concession_rupees", "concession_reason", "paid_rupees",
                 "last_paid_on"],
    "staff": ["staff_id", "name", "department", "designation", "phone", "joining_date", "email"],
    "payroll": ["staff_id", "month", "basic_rupees", "allowances_rupees", "deductions_rupees"],
}
REQUIRED: dict[str, set[str]] = {
    "fee_master": {"grade"},
    "fee_dues": {"admission_no"},
    "staff": {"staff_id", "name"},
    "payroll": {"staff_id", "month", "basic_rupees"},
}
EXAMPLES: dict[str, list[str]] = {
    "fee_master": ["LKG", "9000", "0", "500", "2026-06-10"],
    "fee_dues": ["PDTR000001", "1500", "1000", "Staff child", "8000", "2026-06-02"],
    "staff": ["T-001", "Meena Rao", "Science", "Teacher", "9876543210", "2019-06-10", ""],
    "payroll": ["T-001", "2026-06", "30000", "5000", "2000"],
}
ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "fee_master": {
        "grade": ("class", "std", "standard", "class_name"),
        "tuition_rupees": ("tuition", "tuition_fee", "tuitionfee", "tuition_fees", "tuition_amount"),
        "transport_rupees": ("transport", "transport_fee", "transportfee", "bus", "bus_fee"),
        "other_rupees": ("other", "others", "other_fee", "otherfee", "other_fees", "other_charges"),
        "due_date": ("due", "due_on", "last_date"),
    },
    "fee_dues": {
        "admission_no": ("admno", "adm_no", "admission_number", "admission", "adm_no_", "admn_no"),
        "previous_due_rupees": ("previous_due", "previousdue", "prev_due", "previous_year_due", "previous_balance",
                                "old_due", "arrears"),
        "concession_rupees": ("concession", "discount", "concession_amount"),
        "concession_reason": ("concession_remarks", "discount_reason", "reason"),
        "paid_rupees": ("paid", "total_paid", "paid_amount", "collected", "amount_paid"),
        "last_paid_on": ("last_paid", "last_payment", "last_payment_date", "last_paid_date"),
    },
    "staff": {
        "staff_id": ("staffid", "staff_code", "emp_id", "employee_id", "id"),
        "name": ("staff_name", "employee_name", "full_name"),
        "department": ("dept", "subject_department"),
        "designation": ("role", "post", "position"),
        "phone": ("mobile", "mobile_no", "phone_number", "contact", "contact_no"),
        "joining_date": ("joiningdate", "date_of_joining", "doj", "joined_on", "joining"),
        "email": ("email_id", "e_mail", "mail", "email_address"),
    },
    "payroll": {
        "staff_id": ("staffid", "staff_code", "emp_id", "employee_id", "id"),
        "month": ("pay_month", "salary_month"),
        "basic_rupees": ("basicpay", "basic_pay", "basic", "basic_salary"),
        "allowances_rupees": ("allowances", "allowance", "total_allowances"),
        "deductions_rupees": ("deductions", "deduction", "total_deductions"),
    },
}
TITLES = {"fee_master": "Fee master (per class)", "fee_dues": "Opening fee position (per student)",
          "staff": "Staff list", "payroll": "Monthly salary sheet"}
DESCRIPTIONS = {
    "fee_master": "One row per class: tuition, transport and other fees in rupees, and the date they fall due. "
                  "Transport is charged only to students marked as using the school transport.",
    "fee_dues": "One row per student, by admission number: what was due from last year, any concession, and what "
                "has been paid this year so far. Load students and the fee master first.",
    "staff": "One row per staff member, teaching or not: id, name, department, designation, phone, joining date.",
    "payroll": "One row per staff member and month: basic pay, allowances and deductions in rupees. Rows are "
               "loaded as drafts; approving and paying them happens in AcademicOS.",
}
# Kinds that carry pay or the staff list: not for the people-admin, only for payroll holders.
SENSITIVE_KINDS = ("staff", "payroll")
# A column with one of these names is a login, not data: the whole file is refused.
CREDENTIAL_COLUMNS = {"password", "passwd", "pwd", "pass", "pin", "passcode", "login_password", "user_password",
                      "otp"}
MAX_RUPEES = Decimal(10_00_000)


def refuse_credentials(header: list[str]) -> Optional[str]:
    """The message that refuses a file with a password column, or None. `header` is already normalised."""
    found = sorted(h for h in header if h in CREDENTIAL_COLUMNS)
    if not found:
        return None
    return (f"this file has a {found[0]} column. AcademicOS never needs the old system's passwords, and they "
            "should not be uploaded anywhere. Delete that column from the file and upload it again; each person "
            "gets their own new sign-in from AcademicOS.")


def _ir():
    from . import import_routes
    return import_routes


def rupees_to_paise(text: str, *, what: str, allow_blank: bool = True, allow_zero: bool = True) -> int:
    """'1,500' or 'Rs. 1500.50' as paise. Raises ValueError with a sentence the person can act on."""
    t = (text or "").replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
    if not t:
        if allow_blank:
            return 0
        raise ValueError(f"{what} is empty")
    try:
        d = Decimal(t)
    except InvalidOperation:
        raise ValueError(f"{what} must be a number in rupees, not {text!r}")
    if d != d or d < 0 or d > MAX_RUPEES:
        raise ValueError(f"{what} must be from 0 to 10,00,000 rupees")
    paise = d * 100
    if paise != int(paise):
        raise ValueError(f"{what} can have at most two decimals")
    if not allow_zero and paise == 0:
        raise ValueError(f"{what} must be more than 0")
    return int(paise)


def _date(text: str, what: str, *, earliest: date = date(1970, 1, 1)) -> str:
    v = (text or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            d = datetime.strptime(v, fmt).date()
        except ValueError:
            continue
        if not earliest <= d <= date(2100, 1, 1):
            raise ValueError(f"{what} {text!r} is not a plausible date")
        return d.isoformat()
    raise ValueError(f"{what} must be a date such as 2026-06-10 or 10/06/2026, not {text!r}")


# ---------------- fee master ----------------

def _plan_fee_master(ctx, line: int, r: dict):
    ir = _ir()
    n = parse_grade(r.get("grade", ""))
    if n is None:
        return ir._Row(line, "error", f"grade must be Nursery, LKG, UKG or a class from 1 to 12, not {r.get('grade')!r}")
    try:
        amounts = {k: rupees_to_paise(r.get(k, ""), what=k) for k in ("tuition_rupees", "transport_rupees", "other_rupees")}
        due = _date(r.get("due_date", ""), "due_date") if r.get("due_date", "").strip() else ""
    except ValueError as e:
        return ir._Row(line, "error", str(e))
    if not due:
        return ir._Row(line, "error", "add a due_date for this class: the reference ERP's fee master has none, and "
                                      "AcademicOS needs it to know when a fee becomes overdue")
    if not any(amounts.values()):
        return ir._Row(line, "error", "give at least one of tuition, transport or other")
    key = ("fee_master", n)
    if key in ctx.planned:
        return ir._Row(line, "skip", f"{grade_label(n)} is already earlier in this file")
    ctx.planned.add(key)
    school, plan = ctx.principal.school_id, []
    for field, name, applies in (("tuition_rupees", "Tuition", "all"), ("transport_rupees", "Transport", "transport"),
                                 ("other_rupees", "Other charges", "all")):
        if amounts[field] <= 0:
            continue
        h = ctx.ops.class_head(school, ctx.year.id, n, name)
        if h is None or (h["amount_paise"], h["due_date"]) != (amounts[field], due):
            plan.append((name, applies, amounts[field], "add" if h is None else "change"))
    label = grade_label(n) if n < 1 else f"class {n}"
    if not plan:
        return ir._Row(line, "skip", f"the fee master for {label} is already as the file says")

    def apply() -> None:
        for name, applies, paise, _ in plan:
            upsert_master_head(ctx.ops, school_id=school, year_id=ctx.year.id, grade=n, name=name, applies_to=applies,
                               amount_paise=paise, due_date=due, by=ctx.principal.id)
    return ir._Row(line, "ok", f"{label}: " + ", ".join(f"{how} {name.lower()}" for name, _, _, how in plan), apply)


# ---------------- opening fee position ----------------

def _plan_fee_dues(ctx, line: int, r: dict):
    ir = _ir()
    adm = r.get("admission_no", "").strip()
    school = ctx.principal.school_id
    prof = ctx.ops.student_by_admission(school, adm)
    if prof is None:
        return ir._Row(line, "error", f"no student with admission number {adm or '(empty)'}; load the students first")
    sid = prof["student_id"]
    try:
        prev = rupees_to_paise(r.get("previous_due_rupees", ""), what="previous_due")
        conc = rupees_to_paise(r.get("concession_rupees", ""), what="concession")
        paid = rupees_to_paise(r.get("paid_rupees", ""), what="paid")
        paid_on = _date(r["last_paid_on"], "last_paid_on", earliest=date(2000, 1, 1)) if r.get("last_paid_on", "").strip() else ""
    except ValueError as e:
        return ir._Row(line, "error", str(e))
    if not (prev or conc or paid):
        return ir._Row(line, "skip", "nothing due, conceded or paid on this row")
    if ("fee_dues", sid) in ctx.planned:
        return ir._Row(line, "skip", f"{adm} is already earlier in this file")
    ctx.planned.add(("fee_dues", sid))
    enrol = ctx.cs.enrollment_for_student(sid)
    grade = ctx.cs.get_grade(enrol.grade_id) if enrol else None
    if grade is None or grade.academic_year_id != ctx.year.id:
        return ir._Row(line, "error", f"{adm} is not in a class of {ctx.year.label}; place the student first")
    book = ctx.ops.head_book(school, ctx.year.id)
    heads = book.for_student(grade.number, sid)
    if any(h.get("student_id") == sid and h["name"] == PREVIOUS_DUES_NAME for h in heads) or any(
            p["imported"] for p in ctx.ops.payments_of(school, sid, include_reversed=True)):
        return ir._Row(line, "skip", f"{adm}'s opening fee position is already loaded")
    tuition = next((h for h in heads if h["name"].lower() == "tuition" and h.get("student_id") is None), None)
    if conc and (tuition is None or conc > tuition["amount_paise"]):
        return ir._Row(line, "error", "the concession needs the class's Tuition fee to be at least as large; load the "
                                      "fee master first" if tuition is None else "the concession is more than the Tuition fee")
    owed = sum(h["amount_paise"] for h in heads) + prev - conc
    if paid > owed:
        return ir._Row(line, "error", f"paid is more than the {adm}'s fees; check the amounts, or load the fee master first")
    reason = r.get("concession_reason", "").strip()[:200] or "Concession from the earlier system"
    parts = ([f"previous dues"] if prev else []) + (["a concession"] if conc else []) + (["payments to date"] if paid else [])

    def apply() -> None:
        ops, by = ctx.ops, ctx.principal.id
        todo = list(heads)
        if prev:
            todo.append(ops.create_fee_head(school_id=school, academic_year_id=ctx.year.id, grade=None,
                                            name=PREVIOUS_DUES_NAME, amount_paise=prev, due_date=ctx.year.start_date,
                                            created_by=by, student_id=sid))
        if conc:
            ops.set_fee_concession(school_id=school, student_id=sid, fee_head_id=tuition["id"], amount_paise=conc,
                                   reason=reason, created_by=by)
        left = paid
        for h in sorted(todo, key=lambda h: (h["due_date"], h["name"])):
            due_here = h["amount_paise"] - (conc if tuition is not None and h["id"] == tuition["id"] else 0)
            take = min(left, max(0, due_here))
            if take:
                ops.record_fee_payment(school_id=school, student_id=sid, fee_head_id=h["id"], amount_paise=take,
                                       paid_on=paid_on or ir.cr._school_today().isoformat(), method="other",
                                       reference="Opening balance",
                                       remarks="Brought from the school's earlier system", recorded_by=by,
                                       imported=True)
                left -= take
    return ir._Row(line, "ok", f"{adm}: load " + ", ".join(parts), apply)


# ---------------- staff ----------------

_CODE = re.compile(r"^[A-Za-z0-9._/-]{1,30}$")


def _plan_staff(ctx, line: int, r: dict):
    ir = _ir()
    code, name = r.get("staff_id", "").strip(), " ".join(r.get("name", "").split())
    if not _CODE.match(code):
        return ir._Row(line, "error", "staff_id can use letters, digits and . _ / - only, up to 30 characters")
    if not name or len(name) > 120:
        return ir._Row(line, "error", "name is needed, up to 120 characters")
    phone, why = clean_phone(r.get("phone", ""))
    if why:
        return ir._Row(line, "error", why)
    try:
        joined = _date(r["joining_date"], "joining_date") if r.get("joining_date", "").strip() else None
    except ValueError as e:
        return ir._Row(line, "error", str(e))
    email = r.get("email", "").strip().lower()
    user_id = None
    if email:
        u = ctx.users.get_by_email(email)
        if u is None or u.school_id != ctx.principal.school_id or u.role not in ("teacher", "principal"):
            return ir._Row(line, "error", f"no teacher account with email {email} at this school; leave email empty "
                                          "for staff who do not sign in")
        user_id = u.id
    if ("staff", code.lower()) in ctx.planned:
        return ir._Row(line, "skip", f"{code} is already earlier in this file")
    ctx.planned.add(("staff", code.lower()))
    school = ctx.principal.school_id
    if ctx.ops.staff_by_code(school, code) is not None:
        return ir._Row(line, "skip", f"{code} is already on the staff list")
    if user_id and ctx.ops.staff_for_user(school, user_id) is not None:
        return ir._Row(line, "error", f"{email} is already linked to another staff record")
    dept, desig = " ".join(r.get("department", "").split())[:80], " ".join(r.get("designation", "").split())[:80]
    return ir._Row(line, "ok", f"add staff {code}: {name}",
                   lambda: ctx.ops.create_staff(school_id=school, staff_code=code, name=name, department=dept,
                                                designation=desig, phone=phone, joining_date=joined, user_id=user_id,
                                                by=ctx.principal.id) and None)


# ---------------- salary sheet ----------------

def _plan_payroll(ctx, line: int, r: dict):
    ir = _ir()
    code, month = r.get("staff_id", "").strip(), r.get("month", "").strip()
    if len(month) >= 7 and re.fullmatch(r"\d{1,2}[-/]\d{4}", month):          # 06-2026 or 6/2026
        m, y = re.split(r"[-/]", month)
        month = f"{y}-{int(m):02d}"
    if not valid_month(month):
        return ir._Row(line, "error", f"month must look like 2026-06, not {r.get('month')!r}")
    staff = ctx.ops.staff_by_code(ctx.principal.school_id, code)
    if staff is None:
        return ir._Row(line, "error", f"no staff member {code or '(empty)'}; load the staff list first")
    try:
        basic = rupees_to_paise(r.get("basic_rupees", ""), what="basic", allow_blank=False)
        allow = rupees_to_paise(r.get("allowances_rupees", ""), what="allowances")
        ded = rupees_to_paise(r.get("deductions_rupees", ""), what="deductions")
        if ded > basic + allow:
            raise ValueError("deductions are more than basic pay and allowances")
    except ValueError as e:
        return ir._Row(line, "error", str(e))
    if staff["status"] != "active":
        return ir._Row(line, "error", f"{code} has left; reopen their record before loading pay")
    if ("payroll", code.lower(), month) in ctx.planned:
        return ir._Row(line, "skip", f"{code} {month} is already earlier in this file")
    ctx.planned.add(("payroll", code.lower(), month))
    if any(p["month"] == month for p in ctx.ops.pay_months_of(ctx.principal.school_id, staff["id"])):
        return ir._Row(line, "skip", f"{code} already has pay for {month}")
    return ir._Row(line, "ok", f"add {month} pay for {code} (draft)",
                   lambda: ctx.ops.create_pay_month(school_id=ctx.principal.school_id, staff_id=staff["id"], month=month,
                                                    basic_paise=basic, allowances_paise=allow, deductions_paise=ded,
                                                    note="Loaded from the earlier system", by=ctx.principal.id) and None)


PLANNERS = {"fee_master": _plan_fee_master, "fee_dues": _plan_fee_dues, "staff": _plan_staff,
            "payroll": _plan_payroll}
