"""School notices (circulars) from the principal to parents, students or staff (NOTICE-1).

Indian schools run on circulars: a holiday, a fee date, a PTM, a uniform change. Until now the only
way to reach everyone was a WhatsApp group the school could not audit. A notice here goes through the
ordinary notification path, so each person's own settings decide the channel (in-app, and SMS or
WhatsApp only for a parent who consented and where the provider is configured, operations/messaging.py).

Rules: the principal writes it; the audience is chosen from a short list (optionally one class); the
text is the principal's own words, in English or with a Hindi copy that Hindi readers get; sending is
idempotent on the client's `op_id` (a double tap or a retry notifies once); the record keeps who sent
it and how many people were addressed, never who read it. Routes: notices_routes.py.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

AUDIENCES = ("parents", "students", "staff", "everyone")
TITLE_MAX = 120
BODY_MAX = 600

NOTICES_SCHEMA = """
CREATE TABLE IF NOT EXISTS school_notices (
    id TEXT PRIMARY KEY,
    school_id TEXT NOT NULL,
    op_id TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    title_hi TEXT NOT NULL DEFAULT '',
    body_hi TEXT NOT NULL DEFAULT '',
    audience TEXT NOT NULL,
    section_id TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    recipients INTEGER NOT NULL DEFAULT 0,
    UNIQUE (school_id, op_id)
);
CREATE INDEX IF NOT EXISTS idx_school_notices_school ON school_notices(school_id, created_at);
"""


class NoticesMixin:
    """Added to OperationsStore."""

    def claim_notice(self, *, notice_id: str, school_id: str, op_id: str, title: str, body: str, title_hi: str,
                     body_hi: str, audience: str, section_id: str, created_by: str) -> bool:
        """Record the notice; False when this op_id was already used (the notice was sent before)."""
        with self._conn_lock:
            cur = self.conn.execute(
                "INSERT INTO school_notices (id, school_id, op_id, title, body, title_hi, body_hi, audience,"
                " section_id, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT (school_id, op_id) DO NOTHING",
                (notice_id, school_id, op_id, title, body, title_hi, body_hi, audience, section_id, created_by,
                 datetime.now(timezone.utc).isoformat(timespec="seconds")))
            claimed = cur.rowcount == 1
            self._commit()
        return claimed

    def set_notice_recipients(self, notice_id: str, n: int) -> None:
        self._exec("UPDATE school_notices SET recipients=? WHERE id=?", (n, notice_id))
        self._commit()

    def notice_by_op(self, school_id: str, op_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM school_notices WHERE school_id=? AND op_id=?", (school_id, op_id))

    def notices_for_school(self, school_id: str, limit: int = 50) -> list[dict]:
        return self._fetchall("SELECT * FROM school_notices WHERE school_id=? ORDER BY created_at DESC, id DESC"
                              " LIMIT ?", (school_id, limit))
