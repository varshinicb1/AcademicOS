"""Staff records and monthly payroll (PAY-1).

The reference ERP keeps staff in a sheet (id, department, designation, phone, joining date)
and salaries in another (basic, allowances, deductions, net, status). Anyone with the admin
login could edit either with no trace. Here:

- A staff member is a row of the school's, with or without a sign-in (an accountant, a driver
  and a peon have no account). A teacher's account can be linked to the row.
- A month's pay is one row per staff member and month: basic, allowances and deductions in whole
  paise, net derived by `net_paise` and never typed. It moves one way, `draft` -> `approved` ->
  `paid`, and a paid month that was wrong is `reversed` with a reason, never edited or deleted.
- Every step is appended to `payroll_events` (who, when, what), which nothing updates or deletes.
- Bank account numbers, PAN and Aadhaar are deliberately not stored: a payroll sheet is not
  where a school should keep them, and the school pays from its own bank portal.

Salary rows are readable only by the principal, a teacher granted `payroll`, and the staff
member for their own months (routes in payroll_routes.py).
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

STATUSES = ("draft", "approved", "paid", "reversed")
STAFF_STATUSES = ("active", "left")
PAY_METHODS = ("bank", "cash", "cheque", "upi", "other")
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

PAYROLL_SCHEMA = """
CREATE TABLE IF NOT EXISTS staff_members (
  id            TEXT PRIMARY KEY,
  school_id     TEXT NOT NULL,
  staff_code    TEXT NOT NULL,
  name          TEXT NOT NULL,
  department    TEXT NOT NULL DEFAULT '',
  designation   TEXT NOT NULL DEFAULT '',
  phone         TEXT NOT NULL DEFAULT '',
  joining_date  TEXT,
  status        TEXT NOT NULL DEFAULT 'active',
  user_id       TEXT,
  created_by    TEXT NOT NULL,
  created_at    TEXT NOT NULL,
  updated_by    TEXT NOT NULL,
  updated_at    TEXT NOT NULL,
  UNIQUE (school_id, staff_code)
);
CREATE INDEX IF NOT EXISTS idx_staff_members_user ON staff_members(user_id);
CREATE TABLE IF NOT EXISTS payroll_months (
  id               TEXT PRIMARY KEY,
  school_id        TEXT NOT NULL,
  staff_id         TEXT NOT NULL,
  month            TEXT NOT NULL,
  basic_paise      INTEGER NOT NULL,
  allowances_paise INTEGER NOT NULL DEFAULT 0,
  deductions_paise INTEGER NOT NULL DEFAULT 0,
  net_paise        INTEGER NOT NULL,
  status           TEXT NOT NULL DEFAULT 'draft',
  note             TEXT NOT NULL DEFAULT '',
  paid_on          TEXT,
  pay_method       TEXT,
  pay_reference    TEXT NOT NULL DEFAULT '',
  created_by       TEXT NOT NULL,
  created_at       TEXT NOT NULL,
  updated_by       TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  UNIQUE (school_id, staff_id, month)
);
CREATE INDEX IF NOT EXISTS idx_payroll_months_month ON payroll_months(school_id, month);
CREATE TABLE IF NOT EXISTS payroll_events (
  id          TEXT PRIMARY KEY,
  school_id   TEXT NOT NULL,
  payroll_id  TEXT NOT NULL,
  action      TEXT NOT NULL,
  actor       TEXT NOT NULL,
  at          TEXT NOT NULL,
  details     TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_payroll_events_payroll ON payroll_events(payroll_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _now_us() -> str:
    """Events are ordered by this, so it keeps microseconds: two steps in one second stay in order."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def valid_month(month: str) -> bool:
    return bool(_MONTH.match(month or ""))


def net_paise(basic: int, allowances: int, deductions: int) -> int:
    """What the person is paid. A deduction larger than basic plus allowances is refused rather
    than turned into a negative salary."""
    net = basic + allowances - deductions
    if net < 0:
        raise ValueError("deductions are more than basic pay and allowances")
    return net


class PayrollError(ValueError):
    """A move the pay month's state does not allow; the message says what to do instead."""


# status -> the statuses it may move to
_MOVES = {"draft": ("approved",), "approved": ("paid", "draft"), "paid": ("reversed",), "reversed": ()}


class PayrollMixin:
    """Added to OperationsStore."""

    # ---- staff ----
    def create_staff(self, *, school_id: str, staff_code: str, name: str, department: str, designation: str,
                     phone: str, joining_date: Optional[str], user_id: Optional[str], by: str) -> Optional[dict]:
        """None when the code is already used in this school: the claim is one insert, so two
        clerks adding the same code at once cannot both succeed."""
        sid, now = uuid.uuid4().hex, _now()
        with self._conn_lock:
            cur = self.conn.execute(
                "INSERT INTO staff_members (id, school_id, staff_code, name, department, designation, phone,"
                " joining_date, status, user_id, created_by, created_at, updated_by, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,'active',?,?,?,?,?) ON CONFLICT (school_id, staff_code) DO NOTHING",
                (sid, school_id, staff_code, name, department, designation, phone, joining_date, user_id, by, now,
                 by, now))
            self._commit()
        return self.get_staff(sid) if cur.rowcount == 1 else None

    def get_staff(self, staff_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM staff_members WHERE id=?", (staff_id,))

    def staff_by_code(self, school_id: str, code: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM staff_members WHERE school_id=? AND staff_code=?", (school_id, code))

    def staff_for_user(self, school_id: str, user_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM staff_members WHERE school_id=? AND user_id=? LIMIT 1",
                              (school_id, user_id))

    def staff_list(self, school_id: str) -> list[dict]:
        return self._fetchall("SELECT * FROM staff_members WHERE school_id=? ORDER BY staff_code", (school_id,))

    def update_staff(self, staff_id: str, *, by: str, **fields) -> Optional[dict]:
        allowed = ("name", "department", "designation", "phone", "joining_date", "status", "user_id")
        sets = {k: v for k, v in fields.items() if k in allowed}
        if sets:
            cols = ", ".join(f"{k}=?" for k in sets)
            with self._conn_lock:
                self.conn.execute(f"UPDATE staff_members SET {cols}, updated_by=?, updated_at=? WHERE id=?",
                                  (*sets.values(), by, _now(), staff_id))
                self._commit()
        return self.get_staff(staff_id)

    # ---- pay months ----
    def _event(self, school_id: str, payroll_id: str, action: str, actor: str, details: dict) -> None:
        self.conn.execute(
            "INSERT INTO payroll_events (id, school_id, payroll_id, action, actor, at, details) VALUES (?,?,?,?,?,?,?)",
            (uuid.uuid4().hex, school_id, payroll_id, action, actor, _now_us(), json.dumps(details, sort_keys=True)))

    def create_pay_month(self, *, school_id: str, staff_id: str, month: str, basic_paise: int, allowances_paise: int,
                         deductions_paise: int, note: str, by: str) -> Optional[dict]:
        """A draft for one staff member and month. None when that month already has a row: edit
        the draft, or reverse a paid one first."""
        net = net_paise(basic_paise, allowances_paise, deductions_paise)
        pid, now = uuid.uuid4().hex, _now()
        with self._conn_lock:
            cur = self.conn.execute(
                "INSERT INTO payroll_months (id, school_id, staff_id, month, basic_paise, allowances_paise,"
                " deductions_paise, net_paise, status, note, created_by, created_at, updated_by, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,'draft',?,?,?,?,?) ON CONFLICT (school_id, staff_id, month) DO NOTHING",
                (pid, school_id, staff_id, month, basic_paise, allowances_paise, deductions_paise, net, note, by, now,
                 by, now))
            if cur.rowcount == 1:
                self._event(school_id, pid, "created", by, {"month": month, "netPaise": net})
            self._commit()
        return self.get_pay_month(pid) if cur.rowcount == 1 else None

    def get_pay_month(self, payroll_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM payroll_months WHERE id=?", (payroll_id,))

    def pay_months(self, school_id: str, month: str) -> list[dict]:
        return self._fetchall(
            "SELECT p.*, s.staff_code AS staff_code, s.name AS staff_name, s.department AS department"
            " FROM payroll_months p JOIN staff_members s ON s.id = p.staff_id"
            " WHERE p.school_id=? AND p.month=? ORDER BY s.staff_code", (school_id, month))

    def pay_months_of(self, school_id: str, staff_id: str) -> list[dict]:
        return self._fetchall("SELECT * FROM payroll_months WHERE school_id=? AND staff_id=? ORDER BY month DESC",
                              (school_id, staff_id))

    def edit_draft(self, payroll_id: str, *, basic_paise: int, allowances_paise: int, deductions_paise: int,
                   note: str, by: str) -> dict:
        """Only a draft is edited; the claim is the status condition in the UPDATE itself."""
        net = net_paise(basic_paise, allowances_paise, deductions_paise)
        with self._conn_lock:
            cur = self.conn.execute(
                "UPDATE payroll_months SET basic_paise=?, allowances_paise=?, deductions_paise=?, net_paise=?, note=?,"
                " updated_by=?, updated_at=? WHERE id=? AND status='draft'",
                (basic_paise, allowances_paise, deductions_paise, net, note, by, _now(), payroll_id))
            if cur.rowcount != 1:
                raise PayrollError("only a draft can be edited; a paid month is reversed with a reason, not edited")
            row = self.get_pay_month(payroll_id)
            self._event(row["school_id"], payroll_id, "edited", by, {"netPaise": net})
            self._commit()
        return row

    def move_pay_month(self, payroll_id: str, to: str, *, by: str, paid_on: Optional[str] = None,
                       pay_method: Optional[str] = None, pay_reference: str = "", reason: str = "") -> dict:
        """One step of draft -> approved -> paid -> reversed. The row is claimed with its current
        status in the WHERE clause, so two clicks cannot both move it."""
        row = self.get_pay_month(payroll_id)
        if row is None:
            raise PayrollError("no such pay month")
        if to not in _MOVES.get(row["status"], ()):
            raise PayrollError(f"a {row['status']} month cannot become {to}")
        if to == "paid" and (not paid_on or pay_method not in PAY_METHODS):
            raise ValueError("say when it was paid and how")
        if to == "reversed" and not reason.strip():
            raise ValueError("say why this paid month is being reversed")
        with self._conn_lock:
            cur = self.conn.execute(
                "UPDATE payroll_months SET status=?, paid_on=CASE WHEN ?='paid' THEN ? ELSE paid_on END,"
                " pay_method=CASE WHEN ?='paid' THEN ? ELSE pay_method END,"
                " pay_reference=CASE WHEN ?='paid' THEN ? ELSE pay_reference END, updated_by=?, updated_at=?"
                " WHERE id=? AND status=?",
                (to, to, paid_on, to, pay_method, to, pay_reference, by, _now(), payroll_id, row["status"]))
            if cur.rowcount != 1:
                raise PayrollError("this month was just changed by someone else; reload it")
            self._event(row["school_id"], payroll_id, to, by,
                        {"from": row["status"], **({"reason": reason.strip()} if reason else {}),
                         **({"paidOn": paid_on, "method": pay_method} if to == "paid" else {})})
            self._commit()
        return self.get_pay_month(payroll_id)

    def payroll_events_of(self, payroll_id: str) -> list[dict]:
        return self._fetchall("SELECT * FROM payroll_events WHERE payroll_id=? ORDER BY at, id", (payroll_id,))

    def payroll_summary(self, school_id: str, month: str) -> dict:
        rows = self._fetchall(
            "SELECT status, COUNT(*) AS n, COALESCE(SUM(net_paise),0) AS net FROM payroll_months"
            " WHERE school_id=? AND month=? GROUP BY status", (school_id, month))
        by = {r["status"]: r for r in rows}
        active = self._fetchone("SELECT COUNT(*) AS n FROM staff_members WHERE school_id=? AND status='active'",
                                (school_id,))["n"]
        counted = [s for s in ("draft", "approved", "paid")]
        return {"month": month, "active_staff": active,
                "staff_with_pay": sum(by[s]["n"] for s in counted if s in by),
                "total_net_paise": sum(by[s]["net"] for s in counted if s in by),
                "paid_paise": by["paid"]["net"] if "paid" in by else 0,
                "unpaid_paise": sum(by[s]["net"] for s in ("draft", "approved") if s in by)}
