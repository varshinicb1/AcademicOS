"""UPI fee payment without a gateway (FEE-UPI-1, 2026-12-02): the parent pays the SCHOOL'S OWN UPI address from any
UPI app, then tells the office; the office checks its bank statement and confirms, which records the payment through
the ordinary path (a receipt number, a notice to the parents).

Why this shape: the owner has not chosen a payment gateway, and a gateway needs a contract and credentials code cannot
supply. This works today with none. It is honest about what it is:

- **AcademicOS never touches the money and never learns it arrived.** The link opens the parent's UPI app with the
  school's address, the amount and a reference filled in (the public UPI deep-link scheme: `upi://pay?pa=&pn=&am=&tn=&cu=`).
- A parent's "I paid" is a CLAIM with the bank's UTR. Only the office confirms it, against its own statement. A claim
  confirms at most once, and one UTR cannot confirm two claims (a unique key), so a parent cannot be credited twice.
- When a gateway is chosen, `integrations/payments.py` is where it plugs in and a verified event takes the place of
  the office's confirmation.

Off until the school sets its UPI address. The amount of an intent can never exceed what is still owed on that fee.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import quote

VPA_RE = re.compile(r"^[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z]{2,64}$")
UTR_RE = re.compile(r"^[A-Za-z0-9]{12,22}$")      # UPI reference numbers are 12 digits; some apps show a longer id
STATUSES = ("created", "claimed", "confirmed", "rejected", "cancelled")

UPI_SCHEMA = """
CREATE TABLE IF NOT EXISTS upi_settings (
    school_id TEXT PRIMARY KEY,
    vpa TEXT NOT NULL,
    payee_name TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS upi_intents (
    id TEXT PRIMARY KEY,
    school_id TEXT NOT NULL,
    student_id TEXT NOT NULL,
    fee_head_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    reference TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'created',
    utr TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    claimed_at TEXT,
    decided_by TEXT,
    decided_at TEXT,
    decision_note TEXT NOT NULL DEFAULT '',
    payment_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_upi_intents_school ON upi_intents(school_id, status, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS uq_upi_confirmed_utr ON upi_intents(school_id, utr) WHERE status='confirmed' AND utr <> '';
"""


def clean_vpa(raw: str) -> tuple[str, str]:
    v = (raw or "").strip().lower()
    if not VPA_RE.match(v):
        return "", f"{raw!r} is not a UPI address like school@bank"
    return v, ""


def clean_utr(raw: str) -> tuple[str, str]:
    v = re.sub(r"\s", "", (raw or ""))
    if not UTR_RE.match(v):
        return "", "enter the 12-digit UPI reference (UTR) shown in your UPI app"
    return v.upper(), ""


def upi_uri(*, vpa: str, payee: str, amount_paise: int, reference: str, note: str) -> str:
    """The deep link a UPI app opens. Amount in rupees with two decimals, as the scheme asks."""
    rupees = f"{amount_paise // 100}.{amount_paise % 100:02d}"
    q = [("pa", vpa), ("pn", payee), ("am", rupees), ("cu", "INR"), ("tn", note), ("tr", reference)]
    return "upi://pay?" + "&".join(f"{k}={quote(v, safe='')}" for k, v in q)


def new_reference() -> str:
    return "AOS" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(9))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class UpiMixin:
    """Added to OperationsStore."""

    def upi_settings(self, school_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM upi_settings WHERE school_id=?", (school_id,))

    def save_upi_settings(self, school_id: str, vpa: str, payee: str, by: str) -> None:
        with self._conn_lock:
            self.conn.execute(
                "INSERT INTO upi_settings (school_id, vpa, payee_name, updated_by, updated_at) VALUES (?,?,?,?,?)"
                " ON CONFLICT (school_id) DO UPDATE SET vpa=excluded.vpa, payee_name=excluded.payee_name,"
                " updated_by=excluded.updated_by, updated_at=excluded.updated_at", (school_id, vpa, payee, by, _now()))
        self._commit()

    def clear_upi_settings(self, school_id: str) -> None:
        with self._conn_lock:
            self.conn.execute("DELETE FROM upi_settings WHERE school_id=?", (school_id,))
        self._commit()

    def add_upi_intent(self, *, school_id: str, student_id: str, fee_head_id: str, amount_paise: int, by: str) -> dict:
        for _ in range(8):
            iid, ref = f"upi_{secrets.token_hex(6)}", new_reference()
            with self._conn_lock:
                cur = self.conn.execute(
                    "INSERT INTO upi_intents (id, school_id, student_id, fee_head_id, amount_paise, reference,"
                    " created_by, created_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                    (iid, school_id, student_id, fee_head_id, amount_paise, ref, by, _now()))
                made = cur.rowcount == 1
            if made:
                self._commit()
                return self.upi_intent(iid)  # type: ignore[return-value]
        raise RuntimeError("could not make a payment reference; try again")

    def upi_intent(self, intent_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM upi_intents WHERE id=?", (intent_id,))

    def upi_intents(self, school_id: str, *, status: Optional[str] = None, student_id: Optional[str] = None) -> list[dict]:
        sql, args = "SELECT * FROM upi_intents WHERE school_id=?", [school_id]
        if status:
            sql, args = sql + " AND status=?", args + [status]
        if student_id:
            sql, args = sql + " AND student_id=?", args + [student_id]
        return self._fetchall(sql + " ORDER BY created_at DESC, id", tuple(args))

    def claim_upi_intent(self, intent_id: str, utr: str) -> bool:
        """created -> claimed, once. False when it is not 'created' (already claimed, decided or cancelled)."""
        with self._conn_lock:
            cur = self.conn.execute("UPDATE upi_intents SET status='claimed', utr=?, claimed_at=? WHERE id=?"
                                    " AND status='created'", (utr, _now(), intent_id))
            ok = cur.rowcount == 1
        if ok:
            self._commit()
        return ok

    def decide_upi_intent(self, intent_id: str, *, to: str, by: str, note: str) -> bool:
        """claimed -> confirmed | rejected, once. The first decision stands. A second claim with the same UTR cannot
        be confirmed (the unique index raises), which the caller reads as False."""
        try:
            with self._conn_lock:
                cur = self.conn.execute(
                    "UPDATE upi_intents SET status=?, decided_by=?, decided_at=?, decision_note=?"
                    " WHERE id=? AND status='claimed'", (to, by, _now(), note, intent_id))
                ok = cur.rowcount == 1
        except Exception as e:  # noqa: BLE001 - the unique index is the last word on a repeated UTR
            if "unique" in str(e).lower():
                return False
            raise
        if ok:
            self._commit()
        return ok

    def revert_upi_intent(self, intent_id: str) -> None:
        """Put a confirmation back to claimed when recording its payment failed, so the office can try again."""
        with self._conn_lock:
            self.conn.execute("UPDATE upi_intents SET status='claimed', decided_by=NULL, decided_at=NULL,"
                              " decision_note='' WHERE id=? AND status='confirmed' AND payment_id IS NULL", (intent_id,))
        self._commit()

    def link_upi_payment(self, intent_id: str, payment_id: str) -> None:
        with self._conn_lock:
            self.conn.execute("UPDATE upi_intents SET payment_id=? WHERE id=?", (payment_id, intent_id))
        self._commit()

    def cancel_upi_intent(self, intent_id: str) -> bool:
        with self._conn_lock:
            cur = self.conn.execute("UPDATE upi_intents SET status='cancelled', decided_at=? WHERE id=?"
                                    " AND status='created'", (_now(), intent_id))
            ok = cur.rowcount == 1
        if ok:
            self._commit()
        return ok
