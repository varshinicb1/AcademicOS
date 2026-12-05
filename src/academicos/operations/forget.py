"""Erasing one student's or parent's rows from the operations store (NFR-1:
DPDP deletion on the school's request; assessment/erasure.py runs the whole
erasure, of which this is one store).

Every table in OperationsStore.schema() is named below, either in ERASED (what
erasure deletes from it) or in KEPT (why it holds nothing of the person).
tests/test_erasure.py fails on a table that is in neither, so a new table that
holds a student's data cannot be added without deciding how it is erased.

Deletes run with SQLite's secure_delete on, so the freed pages are zeroed
rather than left in the file; the store's snapshot (operations.sqlite in the
blob store) is a copy of that file.
"""
from __future__ import annotations

import json
from typing import Iterable

from ..storage.secure_delete import secure_delete, truncate_wal

ERASED = {
    "notifications": "the person's inbox, and other people's notices about the student "
                     "(a parent's marks notice, a teacher's 'handed in' notice naming them)",
    "message_deliveries": "SMS and WhatsApp deliveries of those notices",
    "notification_prefs": "the person's channel choices",
    "notification_settings": "the person's quiet hours and language",
    "notification_digests": "the person's digest time",
    "device_tokens": "the person's phones registered for push",
    "device_token_failures": "push failures of those phones",
    "contact_numbers": "the person's mobile number and messaging consent",
    "calendar_feeds": "the person's calendar link",
    "sign_in_codes": "an emailed sign-in code waiting for the person",
    "phone_otps": "a sign-in code waiting for the person's mobile number (ONB-5)",
    "homework_submissions": "the student's answers, marks and the teacher's feedback",
    "homework_photos": "the student's photos of written work (the files are deleted by the caller)",
    "homework_photo_reads": "whether the student's homework photos were read by AI, and when",
    "homework_photo_readings": "what AI read from the student's homework photos, and the marks it suggested",
    "learning_evidence": "the student's learning progress",
    "practice_sets": "the student's self-practice",
    "tutor_exchanges": "the student's doubts to the AI tutor and its answers (TUT-1)",
    "paper_marks": "the student's marks per question",
    "paper_absent": "the student marked absent for a paper",
    "report_card_remarks": "the class teacher's remark on the student's report card",
    "report_card_coscholastic": "the class teacher's co-scholastic grades on the student's report card",
    "guardianships": "the links between the student and their parents",
    "guardian_invites": "parent invites made for the student, or used by the parent",
    "pending_guardian_links": "parent links waiting for the student to join",
    "pending_enrollments": "a class place waiting for the person's invite",
    "user_progress": "the person's own Guide and setup progress",
    "student_attendance": "the student's daily attendance register rows (ATT-1)",
    "conversations": "teacher-parent conversations about the student, or the parent's (MSG-1)",
    "conversation_messages": "the messages in those conversations",
    "fee_payments": "the student's fee payments and receipts (FEE-1)",
    "fee_concessions": "the student's fee concessions",
    "fee_rollovers": "the dues carried for the student into a new year (ERP-2)",
    "fee_reversals": "which of the student's fee payments were reversed, and why",
    "upi_intents": "the student's UPI payment references and claims (FEE-UPI-1); the payment itself is in fee_payments",
    "issued_documents": "documents the school issued for the student (DOC-1): the facts each stated and its "
                        "verification code; erasing the student deletes the record, so the code then answers "
                        "'unknown'",
    "hpc_entries": "what the teacher, the student, a peer view and the family recorded about the student's progress "
                   "on each competency (HPC-1)",
    "hpc_reflection_notes": "the student's, the family's and the teacher's own words on the student's Holistic Progress "
                       "Card (HPC-1)",
    "student_profiles": "the student's office record: admission number, birth date, parents' names and mobile (ONB-4)",
}

KEPT = {
    "admission_enquiries": "a prospective family's enquiry (ADM-1): not a student or user, so a student's erasure does not "
                           "reach it; the principal deletes an enquiry by id (DELETE /admissions/enquiries/{id})",
    "school_notices": "the principal's circulars (NOTICE-1): the text the school wrote and a count of people addressed; "
                      "no student, parent or recipient is named, so there is nothing of a person to erase",
    "ai_usage_daily": "AI call and token counts per school, day and feature: no student, parent, prompt or answer, so "
                      "there is nothing of a person to erase",
    "staff_members": "the school's staff list (PAY-1): staff, never a student or parent. A staff member's own erasure "
                     "is the school's request to the owner, because pay records may have to be kept (compliance "
                     "review pending)",
    "payroll_months": "what the school paid each staff member (PAY-1): staff only, kept as a financial record",
    "payroll_events": "who prepared, approved, paid or reversed each pay month (PAY-1): staff and the school's "
                      "administrators only",
    "onboarding_answers": "the school's own answers to the setup questions; names a grievance officer (staff), "
                          "no student or parent",
    "onboarding_uploads": "a school's uploaded file: its name, size, hash and counts of rows; a roster file's "
                          "contents are deleted when it is applied, removed or after 14 days, and documents hold "
                          "the school's certificates, not a person's data",
    "homework": "set by a teacher; holds no student's data",
    "homework_sections": "which sections a homework is for",
    "exams": "the school's exams",
    "exam_papers": "the school's datesheet",
    "invigilation": "staff duties",
    "admin_grants": "staff permissions",
    "paper_reviews": "staff review of a paper",
    "question_reviews": "staff review of a bank question",
    "automation_runs": "when a scheduled job last ran",
    "automation_school_runs": "when a scheduled job last ran for a school",
    "owner_links": "an owner account's link to a school (ROLE-4); holds account and school ids, no student or parent",
    "owner_sessions": "which linked school an owner has chosen (ROLE-4); no student or parent",
    "question_facility": "a question's measured difficulty, summed over papers; aggregates, no student named (EX-3)",
    "question_facility_parts": "the same, one row per question and paper; aggregates, no student named (EX-3)",
    "fee_heads": "the school's fees per class; a charge made for one student alone (previous dues) is deleted "
                 "with that student, the rest name no student or parent",
    "fee_receipt_counters": "the school's last receipt number; no student or parent",
    "upi_settings": "the school's own UPI address and account name (FEE-UPI-1); no student or parent",
    "hpc_competencies": "the school's list of competencies for a stage, from the official framework (HPC-1); "
                        "no student or parent",
    "pilot_agreements": "the school's acceptance of the pilot agreement, a legal record; names the staff member "
                        "who accepted it, no student or parent",
    "privacy_requests": "the school's register of data-principal requests (COMP-1): ids, dates and an outcome, "
                        "no name, phone or email; the school's evidence that it answered on time, so it stays",
    "breach_incidents": "the school's register of breaches (COMP-1): kind, times and a count of students, "
                        "no student named",
    "breach_steps": "which breach notices went out and when (COMP-1); no student or parent",
}


class ForgetMixin:
    """Added to OperationsStore."""

    def photos_of_student(self, student_id: str) -> list[dict]:
        """Every homework photo the student uploaded, for the caller to delete
        the files before the rows."""
        return self._fetchall("SELECT * FROM homework_photos WHERE student_id=?", (student_id,))

    def forget_student(self, student_id: str, *, school_id: str, email: str, name: str,
                       invite_codes: Iterable[str] = (), dry_run: bool = False) -> dict[str, int]:
        """Delete everything this store holds of one student. Returns the rows
        per table (the rows that would go, with dry_run)."""
        handed_in = {r["homework_id"] for r in self._fetchall(
            "SELECT homework_id FROM homework_submissions WHERE student_id=?", (student_id,))}
        about = self._notices_about_student(student_id, school_id=school_id, name=name, handed_in=handed_in)
        codes = list(invite_codes)
        # An account with no email must not match every row whose email is
        # blank (an unbound invite, another blank account): "0" matches none.
        by_email = "lower(student_email)=?" if email else "0"
        steps = [
            *self._own_steps(student_id, email),
            ("notifications", f"id IN ({_marks(about)})", tuple(about)),
            ("message_deliveries", f"notification_id IN ({_marks(about)})", tuple(about)),
            ("homework_submissions", "student_id=?", (student_id,)),
            ("homework_photos", "student_id=?", (student_id,)),
            ("homework_photo_reads", "student_id=?", (student_id,)),
            ("homework_photo_readings", "student_id=?", (student_id,)),
            ("learning_evidence", "student_id=?", (student_id,)),
            ("practice_sets", "student_id=?", (student_id,)),
            ("tutor_exchanges", "student_id=?", (student_id,)),
            ("paper_marks", "student_id=?", (student_id,)),
            ("paper_absent", "student_id=?", (student_id,)),
            ("student_attendance", "student_id=?", (student_id,)),
            ("conversation_messages", "conversation_id IN (SELECT id FROM conversations WHERE student_id=?)",
             (student_id,)),
            ("conversations", "student_id=?", (student_id,)),
            ("fee_reversals", "student_id=?", (student_id,)),
            ("fee_payments", "student_id=?", (student_id,)),
            ("fee_concessions", "student_id=?", (student_id,)),
            ("fee_rollovers", "student_id=?", (student_id,)),
            ("fee_heads", "student_id=?", (student_id,)),
            ("report_card_remarks", "student_id=?", (student_id,)),
            ("report_card_coscholastic", "student_id=?", (student_id,)),
            ("upi_intents", "student_id=?", (student_id,)),
            ("issued_documents", "student_id=?", (student_id,)),
            ("hpc_entries", "student_id=?", (student_id,)),
            ("hpc_reflection_notes", "student_id=?", (student_id,)),
            ("guardianships", "student_id=?", (student_id,)),
            ("student_profiles", "student_id=?", (student_id,)),
            ("guardian_invites", f"school_id=? AND (student_id=? OR {by_email})",
             (school_id, student_id, *((email,) if email else ()))),
            ("pending_guardian_links", f"school_id=? AND {by_email}", (school_id, *((email,) if email else ()))),
            ("pending_enrollments", f"code IN ({_marks(codes)})", tuple(codes)),
        ]
        return self._forget(steps, dry_run)

    def forget_parent(self, parent_id: str, *, email: str, invite_codes: Iterable[str] = (),
                      dry_run: bool = False) -> dict[str, int]:
        """Delete everything this store holds of one parent. The consent they
        gave for a child is not here: it is the child's record (ConsentStore)."""
        codes = list(invite_codes)
        steps = [
            *self._own_steps(parent_id, email),
            ("guardianships", "parent_id=?", (parent_id,)),
            ("conversation_messages", "conversation_id IN (SELECT id FROM conversations WHERE parent_id=?)",
             (parent_id,)),
            ("conversations", "parent_id=?", (parent_id,)),
            ("guardian_invites", f"code IN ({_marks(codes)})", tuple(codes)),
            ("pending_guardian_links", "parent_id=?", (parent_id,)),
            ("pending_enrollments", f"code IN ({_marks(codes)})", tuple(codes)),
        ]
        return self._forget(steps, dry_run)

    # ---------------- internals ----------------

    @staticmethod
    def _own_steps(user_id: str, email: str) -> list[tuple[str, str, tuple]]:
        """What any account holds of its own: inbox, settings, phones, number,
        calendar link, a pending sign-in code. Failures before tokens: a
        failure row is found through its token."""
        return [
            ("message_deliveries", "user_id=?", (user_id,)),
            ("notifications", "user_id=?", (user_id,)),
            ("notification_prefs", "user_id=?", (user_id,)),
            ("notification_settings", "user_id=?", (user_id,)),
            ("notification_digests", "user_id=?", (user_id,)),
            ("device_token_failures", "token IN (SELECT token FROM device_tokens WHERE user_id=?)", (user_id,)),
            ("device_tokens", "user_id=?", (user_id,)),
            ("phone_otps", "phone IN (SELECT substr(phone, 4) FROM contact_numbers WHERE user_id=?)", (user_id,)),
            ("contact_numbers", "user_id=?", (user_id,)),
            ("calendar_feeds", "user_id=?", (user_id,)),
            ("sign_in_codes", "lower(email)=?" if email else "0", (email,) if email else ()),
            ("user_progress", "user_id=?", (user_id,)),
        ]

    def _notices_about_student(self, student_id: str, *, school_id: str, name: str,
                               handed_in: set[str]) -> list[str]:
        """Other people's notifications that carry this student's data: the
        ones keyed on the student (a parent's homework and test marks,
        `hwgraded:<hw>:<student>:...`, `testmarks-parent:<paper>:<student>`)
        and a teacher's "<name> handed in" notice (`hwsubmitted:<hw>:<day>`)
        for a homework the student handed in -- it names the student only by
        name, so another student of that name who handed in the same homework
        cannot be told apart. Their own are deleted by user_id."""
        rows = self._fetchall(
            "SELECT id, kind, dedupe_key, data_json FROM notifications WHERE school_id=? AND user_id<>? "
            "AND (instr(COALESCE(dedupe_key, ''), ?) > 0 OR kind='homework_submitted')",
            (school_id, student_id, student_id))
        out = []
        for r in rows:
            key = (r["dedupe_key"] or "").split(":")
            if student_id in key:
                out.append(r["id"])
            elif (r["kind"] == "homework_submitted" and name and len(key) > 1 and key[1] in handed_in
                  and _param(r["data_json"], "student") == name):
                out.append(r["id"])
        return out

    def _forget(self, steps: list[tuple[str, str, tuple]], dry_run: bool) -> dict[str, int]:
        counts: dict[str, int] = {}
        with self._conn_lock:
            with secure_delete(self.conn):
                for table, where, params in steps:
                    if where.endswith("IN ()"):
                        counts.setdefault(table, 0)
                        continue
                    if dry_run:
                        n = self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", params).fetchone()[0]
                    else:
                        n = self.conn.execute(f"DELETE FROM {table} WHERE {where}", params).rowcount
                    counts[table] = counts.get(table, 0) + n
            if not dry_run:
                self._commit()
                truncate_wal(self.conn)
        return counts


def _marks(values: list) -> str:
    return ",".join("?" * len(values))


def _param(data_json: str, key: str):
    try:
        return json.loads(data_json or "{}").get(key)
    except (ValueError, AttributeError):
        return None
