"""DPDP data-principal requests and the breach clock (COMP-1, 2026-12-02;
docs/compliance.md, docs/data-flows.md, docs/incident-response-runbook.md).

Two registers a school's principal keeps, so a deadline is a number on a page
and not a memory:

- **Requests** a parent, a student or the school itself makes about a person's
  data: access, correction, erasure, a grievance, or naming someone to act for
  the person. Each has a due date counted from the day it ARRIVED. Closing one
  needs an outcome. Erasure itself is done by `assessment/erasure.py`; this
  register records that it was asked for and answered on time.
- **Breach incidents**. The clock starts when the school became AWARE, not when
  it finished investigating (CERT-In 2022 directions). It computes the CERT-In
  report due time and the Data Protection Board's detailed-report due time, and
  tracks which notices went out. Nothing is sent from here: a notice is a
  letter a person signs.

The periods below are the product's own commitments or the rules as the
runbook reads them. They are NOT legal advice: counsel confirms them
(docs/compliance.md). They are constants in one place so a correction is one
edit.

A record holds ids, dates and counts. It never holds a person's name, a
phone number, an email or a student's work: a free-text note is for the
school's own words about the process and is cut at 500 characters. Erasing a
person leaves these records: they are the school's evidence that it answered.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

REQUEST_KINDS = ("access", "correction", "erasure", "grievance", "nomination")
# Days from arrival to the answer. erasure: docs/dpa-template.md 6.2 (30 days).
# access and correction: the product's own commitment (30 days). grievance: the
# longest period the DPDP Rules, 2025 allow as the runbook reads them (90 days).
# nomination: recorded, no period set. All of them: counsel to confirm.
REQUEST_DAYS = {"access": 30, "correction": 30, "erasure": 30, "grievance": 90, "nomination": 30}
REQUEST_OUTCOMES = ("done", "partly_done", "refused")
REQUESTER_ROLES = ("parent", "guardian", "student", "school")

CERT_IN_HOURS = 6
BOARD_REPORT_HOURS = 72
BREACH_KINDS = ("data_breach", "data_leak", "unauthorised_access", "identity_theft", "phishing", "other")
# The notices the runbook lists, in the order it lists them. A breach closes
# only when each one is either sent or marked not needed with a reason.
BREACH_STEPS = ("cert_in_reported", "board_intimated", "board_report_filed", "school_informed", "guardians_informed")
NOTE_MAX = 500

PRIVACY_SCHEMA = """
CREATE TABLE IF NOT EXISTS privacy_requests (
    id TEXT PRIMARY KEY,
    school_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    subject_user_id TEXT,
    requester_role TEXT NOT NULL,
    received_on TEXT NOT NULL,
    due_on TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    recorded_by TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    outcome TEXT,
    outcome_note TEXT,
    closed_on TEXT,
    closed_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_privacy_requests_school ON privacy_requests(school_id, received_on);
CREATE TABLE IF NOT EXISTS breach_incidents (
    id TEXT PRIMARY KEY,
    school_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    aware_at TEXT NOT NULL,
    occurred_at TEXT,
    students_affected INTEGER,
    summary TEXT NOT NULL DEFAULT '',
    recorded_by TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    closed_at TEXT,
    closed_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_breach_incidents_school ON breach_incidents(school_id, aware_at);
CREATE TABLE IF NOT EXISTS breach_steps (
    incident_id TEXT NOT NULL,
    step TEXT NOT NULL,
    done_at TEXT NOT NULL,
    done_by TEXT NOT NULL,
    not_needed INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (incident_id, step)
);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def parse_instant(value: str) -> datetime:
    """An ISO timestamp as an aware UTC instant; a naive one is read as UTC."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def request_due_on(kind: str, received_on: str) -> str:
    from datetime import date
    return (date.fromisoformat(received_on) + timedelta(days=REQUEST_DAYS[kind])).isoformat()


def breach_deadlines(aware_at: str) -> dict:
    t = parse_instant(aware_at)
    return {"certInDueAt": (t + timedelta(hours=CERT_IN_HOURS)).isoformat(timespec="seconds"),
            "boardReportDueAt": (t + timedelta(hours=BOARD_REPORT_HOURS)).isoformat(timespec="seconds")}


def step_due(step: str, aware_at: str) -> Optional[str]:
    """When a step is due, or None where no fixed period is written down
    (intimating the Board and the guardians are 'without delay'; counsel)."""
    d = breach_deadlines(aware_at)
    return {"cert_in_reported": d["certInDueAt"], "board_report_filed": d["boardReportDueAt"]}.get(step)


class PrivacyMixin:
    """Added to OperationsStore."""

    # ---- requests ----
    def add_privacy_request(self, *, school_id: str, kind: str, subject_user_id: Optional[str],
                            requester_role: str, received_on: str, note: str, by: str) -> dict:
        rid = f"prq_{uuid.uuid4().hex[:12]}"
        with self._conn_lock:
            self.conn.execute(
                "INSERT INTO privacy_requests (id, school_id, kind, subject_user_id, requester_role, received_on,"
                " due_on, note, recorded_by, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (rid, school_id, kind, subject_user_id, requester_role, received_on,
                 request_due_on(kind, received_on), note[:NOTE_MAX], by, _now().isoformat(timespec="seconds")))
        self._commit()
        return self.privacy_request(school_id, rid)  # type: ignore[return-value]

    def privacy_request(self, school_id: str, request_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM privacy_requests WHERE school_id=? AND id=?", (school_id, request_id))

    def privacy_requests(self, school_id: str) -> list[dict]:
        return self._fetchall("SELECT * FROM privacy_requests WHERE school_id=? ORDER BY received_on DESC, id",
                              (school_id,))

    def close_privacy_request(self, *, school_id: str, request_id: str, outcome: str, outcome_note: str,
                              closed_on: str, by: str) -> bool:
        """Close an open request. False when it was already closed or is not this school's: the first
        answer stands (claimed atomically, so two calls cannot both close it)."""
        with self._conn_lock:
            cur = self.conn.execute(
                "UPDATE privacy_requests SET outcome=?, outcome_note=?, closed_on=?, closed_by=?"
                " WHERE school_id=? AND id=? AND closed_on IS NULL",
                (outcome, outcome_note[:NOTE_MAX], closed_on, by, school_id, request_id))
            changed = cur.rowcount == 1
        if changed:
            self._commit()
        return changed

    # ---- breaches ----
    def add_breach(self, *, school_id: str, kind: str, aware_at: str, occurred_at: Optional[str],
                   students_affected: Optional[int], summary: str, by: str) -> dict:
        bid = f"brc_{uuid.uuid4().hex[:12]}"
        with self._conn_lock:
            self.conn.execute(
                "INSERT INTO breach_incidents (id, school_id, kind, aware_at, occurred_at, students_affected,"
                " summary, recorded_by, recorded_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (bid, school_id, kind, aware_at, occurred_at, students_affected, summary[:NOTE_MAX], by,
                 _now().isoformat(timespec="seconds")))
        self._commit()
        return self.breach(school_id, bid)  # type: ignore[return-value]

    def breach(self, school_id: str, breach_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM breach_incidents WHERE school_id=? AND id=?", (school_id, breach_id))

    def breaches(self, school_id: str) -> list[dict]:
        return self._fetchall("SELECT * FROM breach_incidents WHERE school_id=? ORDER BY aware_at DESC, id",
                              (school_id,))

    def breach_steps(self, breach_id: str) -> list[dict]:
        return self._fetchall("SELECT * FROM breach_steps WHERE incident_id=? ORDER BY done_at, step", (breach_id,))

    def record_breach_step(self, *, breach_id: str, step: str, by: str, not_needed: bool, reason: str,
                           done_at: str) -> bool:
        """Mark a step done. False when it was already recorded: the first record stands, so the time a
        notice went out cannot be rewritten."""
        with self._conn_lock:
            cur = self.conn.execute(
                "INSERT INTO breach_steps (incident_id, step, done_at, done_by, not_needed, reason)"
                " VALUES (?,?,?,?,?,?) ON CONFLICT (incident_id, step) DO NOTHING",
                (breach_id, step, done_at, by, 1 if not_needed else 0, reason[:NOTE_MAX]))
            made = cur.rowcount == 1
        if made:
            self._commit()
        return made

    def close_breach(self, *, school_id: str, breach_id: str, by: str) -> bool:
        with self._conn_lock:
            cur = self.conn.execute(
                "UPDATE breach_incidents SET closed_at=?, closed_by=? WHERE school_id=? AND id=? AND closed_at IS NULL",
                (_now().isoformat(timespec="seconds"), by, school_id, breach_id))
            changed = cur.rowcount == 1
        if changed:
            self._commit()
        return changed
