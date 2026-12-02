"""Fees (FEE-1): what a school charges per class, what each student has paid,
and the concessions it grants. Amounts are whole paise (integers), never
floats.

- A fee head is one charge for one academic year: a name, an amount, a due
  date, and the class it applies to (`grade`), or every class when none.
- A payment is recorded by the school (cash, cheque, bank transfer, UPI, or
  other) against one head for one student, with a receipt number counted per
  school. No money moves through AcademicOS: online payment waits for a
  gateway the owner chooses.
- A concession lowers what one student owes on one head.
- A payment recorded in error is reversed, never deleted: the receipt and
  its number stay (a reversal row says who, when and why), and it no longer
  counts towards what was paid.

Receipt numbers come from a per-school counter claimed with one atomic
upsert, so two payments at once (or two server instances) never share a
number (AGENTS.md 5.5).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

METHODS = ("cash", "cheque", "bank", "upi", "card", "other")
# Who a head is charged to: every student of its class, or only those who use the school transport.
APPLIES_TO = ("all", "transport")
PREVIOUS_DUES_NAME = "Previous year dues"

FEES_SCHEMA = """
CREATE TABLE IF NOT EXISTS fee_heads (
  id                TEXT PRIMARY KEY,
  school_id         TEXT NOT NULL,
  academic_year_id  TEXT NOT NULL,
  grade             INTEGER,
  name              TEXT NOT NULL,
  amount_paise      INTEGER NOT NULL,
  due_date          TEXT NOT NULL,
  created_by        TEXT NOT NULL,
  created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fee_heads_school ON fee_heads(school_id, academic_year_id);
CREATE TABLE IF NOT EXISTS fee_payments (
  id                TEXT PRIMARY KEY,
  school_id         TEXT NOT NULL,
  student_id        TEXT NOT NULL,
  fee_head_id       TEXT NOT NULL,
  amount_paise      INTEGER NOT NULL,
  paid_on           TEXT NOT NULL,
  method            TEXT NOT NULL,
  reference         TEXT NOT NULL DEFAULT '',
  receipt_no        INTEGER NOT NULL,
  recorded_by       TEXT NOT NULL,
  recorded_at       TEXT NOT NULL,
  UNIQUE (school_id, receipt_no)
);
CREATE INDEX IF NOT EXISTS idx_fee_payments_student ON fee_payments(student_id);
CREATE TABLE IF NOT EXISTS fee_concessions (
  id                TEXT PRIMARY KEY,
  school_id         TEXT NOT NULL,
  student_id        TEXT NOT NULL,
  fee_head_id       TEXT NOT NULL,
  amount_paise      INTEGER NOT NULL,
  reason            TEXT NOT NULL,
  created_by        TEXT NOT NULL,
  created_at        TEXT NOT NULL,
  UNIQUE (school_id, student_id, fee_head_id)
);
CREATE TABLE IF NOT EXISTS fee_reversals (
  payment_id        TEXT PRIMARY KEY,
  school_id         TEXT NOT NULL,
  student_id        TEXT NOT NULL,
  reason            TEXT NOT NULL,
  reversed_by       TEXT NOT NULL,
  reversed_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fee_reversals_student ON fee_reversals(student_id);
CREATE TABLE IF NOT EXISTS fee_receipt_counters (
  school_id         TEXT PRIMARY KEY,
  last_no           INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS fee_rollovers (
  school_id         TEXT NOT NULL,
  from_year_id      TEXT NOT NULL,
  to_year_id        TEXT NOT NULL,
  student_id        TEXT NOT NULL,
  fee_head_id       TEXT NOT NULL,
  amount_paise      INTEGER NOT NULL,
  created_by        TEXT NOT NULL,
  created_at        TEXT NOT NULL,
  PRIMARY KEY (school_id, from_year_id, to_year_id, student_id)
);
"""

# Columns added to fee tables after FEE-1 first shipped (OperationsStore.ADDED_COLUMNS).
#   fee_heads.applies_to    'all' or 'transport'
#   fee_heads.student_id    a charge for one student only (previous dues, a one-off), else NULL
#   fee_payments.remarks    free text on the receipt
#   fee_payments.imported   1 for an opening balance brought from the school's earlier system
FEES_ADDED_COLUMNS = (
    ("fee_heads", "applies_to", "TEXT NOT NULL DEFAULT 'all'"),
    ("fee_heads", "student_id", "TEXT"),
    ("fee_payments", "remarks", "TEXT NOT NULL DEFAULT ''"),
    ("fee_payments", "imported", "INTEGER NOT NULL DEFAULT 0"),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class HeadBook:
    """What one academic year charges, read once. `for_student` is the single answer to "which fees
    does this student owe": their class's fees (or the whole school's), the transport fee only if
    they use the transport, and anything charged to them alone (previous dues, a one-off)."""
    class_heads: list
    individual: dict
    transport: set

    def for_student(self, grade: Optional[int], student_id: str) -> list[dict]:
        heads = [h for h in self.class_heads
                 if (h["grade"] is None or h["grade"] == grade)
                 and (h.get("applies_to", "all") == "all" or student_id in self.transport)]
        heads += self.individual.get(student_id, [])
        return sorted(heads, key=lambda h: (h["due_date"], h["name"], h["id"]))


class FeesMixin:
    """Added to OperationsStore."""

    # ---- heads ----
    def create_fee_head(self, *, school_id: str, academic_year_id: str, grade: Optional[int], name: str,
                        amount_paise: int, due_date: str, created_by: str, applies_to: str = "all",
                        student_id: Optional[str] = None) -> dict:
        if applies_to not in APPLIES_TO:
            raise ValueError(f"applies_to must be one of {', '.join(APPLIES_TO)}")
        hid = uuid.uuid4().hex
        with self._conn_lock:
            self.conn.execute(
                "INSERT INTO fee_heads (id, school_id, academic_year_id, grade, name, amount_paise, due_date, created_by,"
                " created_at, applies_to, student_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (hid, school_id, academic_year_id, grade, name, amount_paise, due_date, created_by, _now(), applies_to,
                 student_id))
            self._commit()
        return self.get_fee_head(hid)

    def update_fee_head(self, head_id: str, *, name: str, amount_paise: int, due_date: str) -> dict:
        with self._conn_lock:
            self.conn.execute("UPDATE fee_heads SET name=?, amount_paise=?, due_date=? WHERE id=?",
                              (name, amount_paise, due_date, head_id))
            self._commit()
        return self.get_fee_head(head_id)

    def class_head(self, school_id: str, academic_year_id: str, grade: Optional[int], name: str) -> Optional[dict]:
        where, args = ("grade IS NULL", ()) if grade is None else ("grade=?", (grade,))
        return self._fetchone(
            f"SELECT * FROM fee_heads WHERE school_id=? AND academic_year_id=? AND {where} AND name=?"
            " AND student_id IS NULL", (school_id, academic_year_id, *args, name))

    def get_fee_head(self, head_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM fee_heads WHERE id=?", (head_id,))

    def fee_heads(self, school_id: str, academic_year_id: str) -> list[dict]:
        """The school's class-level fees for the year. A charge for one student is read with the book."""
        return self._fetchall(
            "SELECT * FROM fee_heads WHERE school_id=? AND academic_year_id=? AND student_id IS NULL"
            " ORDER BY due_date, name", (school_id, academic_year_id))

    def head_book(self, school_id: str, academic_year_id: str) -> "HeadBook":
        """Everything the year charges, read once, so a loop over 430 students asks the store twice, not 860 times."""
        individual: dict[str, list[dict]] = {}
        for h in self._fetchall(
                "SELECT * FROM fee_heads WHERE school_id=? AND academic_year_id=? AND student_id IS NOT NULL"
                " ORDER BY due_date, name", (school_id, academic_year_id)):
            individual.setdefault(h["student_id"], []).append(h)
        transport = self.transport_students(school_id) if hasattr(self, "transport_students") else set()
        return HeadBook(self.fee_heads(school_id, academic_year_id), individual, transport)

    def heads_for_grade(self, school_id: str, academic_year_id: str, grade: Optional[int]) -> list[dict]:
        """A class's fees for a student who does not use the transport; kept for callers with no student."""
        return [h for h in self.fee_heads(school_id, academic_year_id)
                if (h["grade"] is None or h["grade"] == grade) and h.get("applies_to", "all") == "all"]

    def delete_fee_head(self, head_id: str) -> bool:
        """Only a head nobody has paid against: a receipt must keep its head."""
        with self._conn_lock:
            if self._fetchone("SELECT 1 AS x FROM fee_payments WHERE fee_head_id=? LIMIT 1", (head_id,)):
                return False
            if self._fetchone("SELECT 1 AS x FROM fee_rollovers WHERE fee_head_id=? LIMIT 1", (head_id,)):
                return False
            self.conn.execute("DELETE FROM fee_concessions WHERE fee_head_id=?", (head_id,))
            self.conn.execute("DELETE FROM fee_heads WHERE id=?", (head_id,))
            self._commit()
        return True

    # ---- carrying dues into a new year ----
    def claim_rollover(self, *, school_id: str, from_year_id: str, to_year_id: str, student_id: str,
                       amount_paise: int, due_date: str, created_by: str) -> Optional[dict]:
        """Carry one student's unpaid balance into the new year as a charge of their own. The claim is
        one insert on (school, from year, to year, student), so running it twice, or two clerks at once,
        carries each student once. None when this student was already carried."""
        hid = uuid.uuid4().hex
        with self._conn_lock:
            cur = self.conn.execute(
                "INSERT INTO fee_rollovers (school_id, from_year_id, to_year_id, student_id, fee_head_id,"
                " amount_paise, created_by, created_at) VALUES (?,?,?,?,?,?,?,?)"
                " ON CONFLICT (school_id, from_year_id, to_year_id, student_id) DO NOTHING",
                (school_id, from_year_id, to_year_id, student_id, hid, amount_paise, created_by, _now()))
            if cur.rowcount != 1:
                return None
            self.conn.execute(
                "INSERT INTO fee_heads (id, school_id, academic_year_id, grade, name, amount_paise, due_date,"
                " created_by, created_at, applies_to, student_id) VALUES (?,?,?,?,?,?,?,?,?,'all',?)",
                (hid, school_id, to_year_id, None, PREVIOUS_DUES_NAME, amount_paise, due_date, created_by, _now(),
                 student_id))
            self._commit()
        return self.get_fee_head(hid)

    def rollovers(self, school_id: str, from_year_id: str, to_year_id: str) -> dict[str, dict]:
        return {r["student_id"]: r for r in self._fetchall(
            "SELECT * FROM fee_rollovers WHERE school_id=? AND from_year_id=? AND to_year_id=?",
            (school_id, from_year_id, to_year_id))}

    # ---- payments ----
    def record_fee_payment(self, *, school_id: str, student_id: str, fee_head_id: str, amount_paise: int,
                           paid_on: str, method: str, reference: str, recorded_by: str, remarks: str = "",
                           imported: bool = False) -> dict:
        pid = uuid.uuid4().hex
        with self._conn_lock:
            row = self.conn.execute(
                "INSERT INTO fee_receipt_counters (school_id, last_no) VALUES (?, 1) ON CONFLICT (school_id)"
                " DO UPDATE SET last_no = fee_receipt_counters.last_no + 1 RETURNING last_no", (school_id,)).fetchone()
            receipt_no = int(row[0])
            self.conn.execute(
                "INSERT INTO fee_payments (id, school_id, student_id, fee_head_id, amount_paise, paid_on, method,"
                " reference, receipt_no, recorded_by, recorded_at, remarks, imported) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, school_id, student_id, fee_head_id, amount_paise, paid_on, method, reference, receipt_no,
                 recorded_by, _now(), remarks, 1 if imported else 0))
            self._commit()
        return self._fetchone("SELECT * FROM fee_payments WHERE id=?", (pid,))

    def payments_of(self, school_id: str, student_id: str, *, include_reversed: bool = False) -> list[dict]:
        """The student's payments, oldest first. Reversed ones are left out
        unless asked for, so every balance counts only money kept; with them,
        each row carries `reversed_at`, `reversed_by` and `reversal_reason`
        (None when it stands)."""
        rows = self._fetchall(
            "SELECT p.*, r.reversed_at AS reversed_at, r.reversed_by AS reversed_by, r.reason AS reversal_reason"
            " FROM fee_payments p LEFT JOIN fee_reversals r ON r.payment_id = p.id"
            " WHERE p.school_id=? AND p.student_id=? ORDER BY p.paid_on, p.receipt_no",
            (school_id, student_id))
        return rows if include_reversed else [r for r in rows if r["reversed_at"] is None]

    def get_fee_payment(self, payment_id: str) -> Optional[dict]:
        return self._fetchone(
            "SELECT p.*, r.reversed_at AS reversed_at, r.reversed_by AS reversed_by, r.reason AS reversal_reason"
            " FROM fee_payments p LEFT JOIN fee_reversals r ON r.payment_id = p.id WHERE p.id=?", (payment_id,))

    def reverse_fee_payment(self, payment_id: str, *, reason: str, reversed_by: str) -> bool:
        """Mark a payment reversed. False if it already was: the claim is one
        insert that a second, simultaneous reversal cannot also win."""
        p = self.get_fee_payment(payment_id)
        if p is None:
            return False
        with self._conn_lock:
            cur = self.conn.execute(
                "INSERT INTO fee_reversals (payment_id, school_id, student_id, reason, reversed_by, reversed_at)"
                " VALUES (?,?,?,?,?,?) ON CONFLICT (payment_id) DO NOTHING",
                (payment_id, p["school_id"], p["student_id"], reason, reversed_by, _now()))
            self._commit()
        return cur.rowcount == 1

    # ---- concessions ----
    def set_fee_concession(self, *, school_id: str, student_id: str, fee_head_id: str, amount_paise: int, reason: str,
                           created_by: str) -> dict:
        with self._conn_lock:
            self.conn.execute(
                "INSERT INTO fee_concessions (id, school_id, student_id, fee_head_id, amount_paise, reason, created_by,"
                " created_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (school_id, student_id, fee_head_id) DO UPDATE SET"
                " amount_paise=excluded.amount_paise, reason=excluded.reason, created_by=excluded.created_by,"
                " created_at=excluded.created_at",
                (uuid.uuid4().hex, school_id, student_id, fee_head_id, amount_paise, reason, created_by, _now()))
            self._commit()
        return self._fetchone(
            "SELECT * FROM fee_concessions WHERE school_id=? AND student_id=? AND fee_head_id=?",
            (school_id, student_id, fee_head_id))

    def concessions_of(self, school_id: str, student_id: str) -> list[dict]:
        return self._fetchall("SELECT * FROM fee_concessions WHERE school_id=? AND student_id=?", (school_id, student_id))


def statement(heads: list[dict], payments: list[dict], concessions: list[dict], today: str) -> dict:
    """Per head: the amount, any concession, what was paid, the balance and a
    status (paid, part paid, due, overdue). Totals in paise."""
    paid: dict[str, int] = {}
    for p in payments:
        paid[p["fee_head_id"]] = paid.get(p["fee_head_id"], 0) + p["amount_paise"]
    off = {c["fee_head_id"]: c["amount_paise"] for c in concessions}
    rows = []
    for h in heads:
        owed = max(0, h["amount_paise"] - off.get(h["id"], 0))
        got = paid.get(h["id"], 0)
        balance = max(0, owed - got)
        status = ("paid" if balance == 0 else "part_paid" if got > 0 and h["due_date"] >= today
                  else "overdue" if h["due_date"] < today else "due")
        rows.append({"head": h, "concession_paise": off.get(h["id"], 0), "paid_paise": got,
                     "balance_paise": balance, "status": status})
    return {"rows": rows,
            "total_paise": sum(r["head"]["amount_paise"] for r in rows),
            "concession_paise": sum(r["concession_paise"] for r in rows),
            "paid_paise": sum(r["paid_paise"] for r in rows),
            "balance_paise": sum(r["balance_paise"] for r in rows),
            "overdue_paise": sum(r["balance_paise"] for r in rows if r["status"] == "overdue")}


def upsert_master_head(ops, *, school_id: str, year_id: str, grade: Optional[int], name: str, applies_to: str,
                       amount_paise: int, due_date: str, by: str) -> tuple[str, dict]:
    """One line of a class fee master: the class's `name` charge for the year, made if it is not there and
    updated in place if it is. ("created" | "changed" | "same", the head). Shared by the fee master route
    and the fee master upload, so both do the same thing."""
    h = ops.class_head(school_id, year_id, grade, name)
    if h is None:
        return "created", ops.create_fee_head(school_id=school_id, academic_year_id=year_id, grade=grade, name=name,
                                              amount_paise=amount_paise, due_date=due_date, created_by=by,
                                              applies_to=applies_to)
    if (h["amount_paise"], h["due_date"]) == (amount_paise, due_date):
        return "same", h
    return "changed", ops.update_fee_head(h["id"], name=name, amount_paise=amount_paise, due_date=due_date)
