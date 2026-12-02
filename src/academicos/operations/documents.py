"""Verifiable school documents (DOC-1, 2026-12-02): a bonafide certificate and an attested report card, each
with a number, a verification code and a record the school can revoke.

What this IS: the school issues a document; AcademicOS records exactly what facts it stated (canonical JSON), a
SHA-256 of them and an unguessable code. Anyone holding the printed code can ask `GET /api/v1/verify/{code}`
and learn whether the school issued it, its number and date, whether it was revoked, and the student's name in
short form. Nothing else is revealed: no date of birth, no marks, no admission number.

What this is NOT: a DigiLocker document. DigiLocker's issuer programme needs the organisation to be onboarded
as a partner, then a signed document in the format its issuer specification sets. Neither is done (eligibility
of a private software company is unconfirmed) and this module claims neither. `document_issuer.py` is the seam
where a DigiLocker (or any other) issuer plugs in once the owner has the partnership; until then nothing is
pushed, and each record says `pushed_to: ''`.

Kinds this version issues: `bonafide` and `report_card`. A transfer certificate is deliberately NOT here: it is
a prescribed form whose fields and wording the board sets, and it has not been checked against the current one
(AGENTS.md section 7: nothing is invented).

A changed wording is a new `WORDING_VERSION`; records keep the version they were issued under.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timezone
from typing import Optional

KINDS = ("bonafide", "report_card")
WORDING_VERSION = "v1"
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I: read aloud or copied from paper

DOCUMENTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS issued_documents (
    id TEXT PRIMARY KEY,
    school_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    number INTEGER NOT NULL,
    student_id TEXT NOT NULL,
    code TEXT NOT NULL UNIQUE,
    facts_json TEXT NOT NULL,
    facts_sha256 TEXT NOT NULL,
    wording_version TEXT NOT NULL,
    issued_by TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    revoked_at TEXT,
    revoked_by TEXT,
    revoke_reason TEXT,
    pushed_to TEXT NOT NULL DEFAULT '',
    UNIQUE (school_id, kind, number)
);
CREATE INDEX IF NOT EXISTS idx_issued_documents_student ON issued_documents(school_id, student_id);
"""


def new_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(12))
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}"


def normalise_code(code: str) -> str:
    c = "".join(ch for ch in (code or "").upper() if ch.isalnum())
    return f"{c[:4]}-{c[4:8]}-{c[8:]}" if len(c) == 12 else ""


def canonical(facts: dict) -> str:
    return json.dumps(facts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def short_name(name: str) -> str:
    """'Asha Rao Kumar' -> 'Asha K.' : enough for the holder to recognise their own document, not for a
    stranger to learn a full name."""
    parts = (name or "").split()
    if not parts:
        return ""
    return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0]}."


class DocumentsMixin:
    """Added to OperationsStore."""

    def issue_document(self, *, school_id: str, kind: str, student_id: str, facts: dict, by: str) -> dict:
        """Number it (one sequence per school and kind), code it, store what it stated. The number is
        claimed by the unique key, so two principals issuing at once get two numbers, never one twice."""
        blob = canonical(facts)
        digest = hashlib.sha256(blob.encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for _ in range(8):
            with self._conn_lock:
                row = self.conn.execute("SELECT COALESCE(MAX(number), 0) AS n FROM issued_documents"
                                        " WHERE school_id=? AND kind=?", (school_id, kind)).fetchone()
                number, did, code = int(row["n"]) + 1, f"doc_{secrets.token_hex(6)}", new_code()
                cur = self.conn.execute(
                    "INSERT INTO issued_documents (id, school_id, kind, number, student_id, code, facts_json,"
                    " facts_sha256, wording_version, issued_by, issued_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT DO NOTHING",
                    (did, school_id, kind, number, student_id, code, blob, digest, WORDING_VERSION, by, now))
                made = cur.rowcount == 1
            if made:
                self._commit()
                return self.document(school_id, did)  # type: ignore[return-value]
        raise RuntimeError("could not number the document; try again")

    def document(self, school_id: str, document_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM issued_documents WHERE school_id=? AND id=?", (school_id, document_id))

    def documents(self, school_id: str, student_id: Optional[str] = None) -> list[dict]:
        if student_id:
            return self._fetchall("SELECT * FROM issued_documents WHERE school_id=? AND student_id=?"
                                  " ORDER BY issued_at DESC, id", (school_id, student_id))
        return self._fetchall("SELECT * FROM issued_documents WHERE school_id=? ORDER BY issued_at DESC, id",
                              (school_id,))

    def document_by_code(self, code: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM issued_documents WHERE code=?", (code,))

    def revoke_document(self, *, school_id: str, document_id: str, by: str, reason: str) -> bool:
        with self._conn_lock:
            cur = self.conn.execute(
                "UPDATE issued_documents SET revoked_at=?, revoked_by=?, revoke_reason=?"
                " WHERE school_id=? AND id=? AND revoked_at IS NULL",
                (datetime.now(timezone.utc).isoformat(timespec="seconds"), by, reason, school_id, document_id))
            changed = cur.rowcount == 1
        if changed:
            self._commit()
        return changed
