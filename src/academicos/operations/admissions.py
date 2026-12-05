"""Admission enquiries (ADM-1): the school's list of families who asked about a seat, and where each is.

An Indian school's admissions season runs on a register, a phone and follow-up calls. This keeps that
list: a child's name, the class sought, a parent's name and mobile, where the enquiry came from, a status
along the way (new, contacted, visited, applied, admitted, declined, lost), the next follow-up date and a
note. The principal enters and edits it; nothing is sent to the family from here, and a prospect is not a
student: it holds no account and no marks. The parent's mobile is personal data given for the purpose of
answering the enquiry: the principal can delete an enquiry at once (erasure), and the data inventory says so.
Writes are idempotent on the client's `op_id` (AGENTS.md 5.5). Routes: admissions_routes.py.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

STATUSES = ("new", "contacted", "visited", "applied", "admitted", "declined", "lost")
OPEN_STATUSES = ("new", "contacted", "visited", "applied")

ADMISSIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS admission_enquiries (
    id TEXT PRIMARY KEY,
    school_id TEXT NOT NULL,
    op_id TEXT NOT NULL,
    child_name TEXT NOT NULL,
    grade_sought INTEGER NOT NULL,
    parent_name TEXT NOT NULL DEFAULT '',
    parent_phone TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new',
    next_follow_up TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (school_id, op_id)
);
CREATE INDEX IF NOT EXISTS idx_admission_enquiries_school ON admission_enquiries(school_id, status);
"""

_EDITABLE = {"child_name", "grade_sought", "parent_name", "parent_phone", "source", "status", "next_follow_up",
             "note"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AdmissionsMixin:
    """Added to OperationsStore."""

    def add_enquiry(self, *, enquiry_id: str, school_id: str, op_id: str, fields: dict, created_by: str) -> Optional[dict]:
        """The new enquiry, or None when this op_id was already used."""
        now = _now()
        with self._conn_lock:
            cur = self.conn.execute(
                "INSERT INTO admission_enquiries (id, school_id, op_id, child_name, grade_sought, parent_name,"
                " parent_phone, source, status, next_follow_up, note, created_by, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT (school_id, op_id) DO NOTHING",
                (enquiry_id, school_id, op_id, fields["child_name"], fields["grade_sought"],
                 fields.get("parent_name", ""), fields.get("parent_phone", ""), fields.get("source", ""),
                 fields.get("status", "new"), fields.get("next_follow_up", ""), fields.get("note", ""),
                 created_by, now, now))
            claimed = cur.rowcount == 1
            self._commit()
        return self.enquiry(school_id, enquiry_id) if claimed else None

    def enquiry_by_op(self, school_id: str, op_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM admission_enquiries WHERE school_id=? AND op_id=?", (school_id, op_id))

    def enquiry(self, school_id: str, enquiry_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM admission_enquiries WHERE school_id=? AND id=?",
                              (school_id, enquiry_id))

    def enquiries(self, school_id: str) -> list[dict]:
        return self._fetchall("SELECT * FROM admission_enquiries WHERE school_id=?"
                              " ORDER BY created_at DESC, id DESC", (school_id,))

    def update_enquiry(self, school_id: str, enquiry_id: str, fields: dict) -> Optional[dict]:
        bad = set(fields) - _EDITABLE
        if bad:
            raise ValueError(f"unknown enquiry field: {', '.join(sorted(bad))}")
        if not fields:
            return self.enquiry(school_id, enquiry_id)
        sets = ", ".join(f"{k}=?" for k in fields)
        with self._conn_lock:
            self.conn.execute(f"UPDATE admission_enquiries SET {sets}, updated_at=? WHERE school_id=? AND id=?",
                              (*fields.values(), _now(), school_id, enquiry_id))
            self._commit()
        return self.enquiry(school_id, enquiry_id)

    def delete_enquiry(self, school_id: str, enquiry_id: str) -> bool:
        with self._conn_lock:
            cur = self.conn.execute("DELETE FROM admission_enquiries WHERE school_id=? AND id=?",
                                    (school_id, enquiry_id))
            self._commit()
        return cur.rowcount == 1
