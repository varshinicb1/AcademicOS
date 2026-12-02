"""A student's school record: admission number, gender, birth date, parents' names, parent mobile,
status and whether they use the school bus (ONB-4).

The roster a school already keeps has these and no email (see the reference ERP review). The
student's *account* stays in assessment/users.py; this is the office record beside it, one row per
student per school. It is student data, so it is erased with the student (operations/forget.py)
and every read and write is scoped by the signed-in principal's school.

The routes are in student_profile_routes.py.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Optional


STUDENT_PROFILE_SCHEMA = """
CREATE TABLE IF NOT EXISTS student_profiles (
  school_id     TEXT NOT NULL,
  student_id    TEXT NOT NULL,
  admission_no  TEXT NOT NULL DEFAULT '',
  gender        TEXT NOT NULL DEFAULT '',
  dob           TEXT NOT NULL DEFAULT '',
  father_name   TEXT NOT NULL DEFAULT '',
  mother_name   TEXT NOT NULL DEFAULT '',
  parent_phone  TEXT NOT NULL DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'active',
  transport     INTEGER NOT NULL DEFAULT 0,
  updated_by    TEXT NOT NULL DEFAULT '',
  updated_at    TEXT NOT NULL,
  PRIMARY KEY (school_id, student_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_student_admission ON student_profiles(school_id, admission_no)
  WHERE admission_no <> '';
"""

# APAAR (the national student ID; docs/research, COMP/UDISE-1). The school keeps the 12-digit ID once the
# family has one, and where the child is on the way there. Never an Aadhaar number: that is not stored.
APAAR_STATUSES = ("not_started", "consent_pending", "applied", "created", "declined")

GENDERS = ("male", "female", "other")
STATUSES = ("active", "left", "transferred", "passed_out")
_GENDER_WORDS = {"m": "male", "boy": "male", "male": "male", "f": "female", "girl": "female", "female": "female",
                 "o": "other", "other": "other", "t": "other"}
_STATUS_WORDS = {"active": "active", "current": "active", "studying": "active", "left": "left", "tc": "transferred",
                 "transferred": "transferred", "transfer": "transferred", "passed out": "passed_out",
                 "passed_out": "passed_out", "alumni": "passed_out"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_phone(raw: str) -> tuple[str, str]:
    """(the number as 10 digits, '') or ('', why not). Spreadsheet damage such as '#ERROR!' and
    '9.84E+09' is refused, not kept: a wrong number would send a parent's messages to a stranger.
    +91 and a leading 0 are dropped."""
    v = (raw or "").strip()
    if not v:
        return "", ""
    digits = re.sub(r"[\s\-().]", "", v)
    if digits.startswith("+91"):
        digits = digits[3:]
    elif digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if not re.fullmatch(r"[6-9]\d{9}", digits):
        return "", f"{raw!r} is not a 10-digit Indian mobile number"
    return digits, ""


def clean_gender(raw: str) -> tuple[str, str]:
    v = (raw or "").strip().lower()
    if not v:
        return "", ""
    g = _GENDER_WORDS.get(v)
    return (g, "") if g else ("", f"gender {raw!r} is not male, female or other")


def clean_status(raw: str) -> tuple[str, str]:
    v = (raw or "").strip().lower()
    if not v:
        return "active", ""
    s = _STATUS_WORDS.get(v)
    return (s, "") if s else ("", f"status {raw!r} is not one of {', '.join(STATUSES)}")


def clean_dob(raw: str) -> tuple[str, str]:
    v = (raw or "").strip()
    if not v:
        return "", ""
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            d = datetime.strptime(v, fmt).date()
            break
        except ValueError:
            continue
    else:
        return "", f"{raw!r} is not a date; write it as 2015-06-30 or 30/06/2015"
    if not date(1990, 1, 1) <= d <= date.today():
        return "", f"{raw!r} is not a plausible birth date"
    return d.isoformat(), ""


def clean_apaar_id(raw: str) -> tuple[str, str]:
    """(the 12 digits, '') or ('', why not). Format only: whether the ID exists is for the national
    system, which this product cannot ask. A 12-digit number that looks like an Aadhaar is the family's
    own risk to avoid, so the screen tells the school never to type one here."""
    v = re.sub(r"[\s\-]", "", (raw or "").strip())
    if not v:
        return "", ""
    if not re.fullmatch(r"\d{12}", v):
        return "", f"{raw!r} is not a 12-digit APAAR ID"
    return v, ""


def clean_flag(raw: str) -> tuple[bool, str]:
    v = (raw or "").strip().lower()
    if v in ("", "no", "n", "0", "false", "none"):
        return False, ""
    if v in ("yes", "y", "1", "true", "bus", "transport"):
        return True, ""
    return False, f"{raw!r} is not yes or no"


class StudentProfileMixin:
    """Added to OperationsStore."""

    def student_profile(self, school_id: str, student_id: str) -> Optional[dict]:
        return self._fetchone("SELECT * FROM student_profiles WHERE school_id=? AND student_id=?",
                              (school_id, student_id))

    def student_profiles(self, school_id: str) -> list[dict]:
        return self._fetchall("SELECT * FROM student_profiles WHERE school_id=? ORDER BY admission_no, student_id",
                              (school_id,))

    def student_by_admission(self, school_id: str, admission_no: str) -> Optional[dict]:
        if not admission_no:
            return None
        return self._fetchone("SELECT * FROM student_profiles WHERE school_id=? AND admission_no=?",
                              (school_id, admission_no))

    def transport_students(self, school_id: str) -> set[str]:
        return {r["student_id"] for r in self._fetchall(
            "SELECT student_id FROM student_profiles WHERE school_id=? AND transport=1", (school_id,))}

    def save_student_profile(self, school_id: str, student_id: str, fields: dict, *, user_id: str) -> dict:
        """Create or change a profile; only the keys in `fields` change. A second student with the same
        admission number raises ValueError (the unique index holds it even under two writers)."""
        allowed = {"admission_no", "gender", "dob", "father_name", "mother_name", "parent_phone", "status",
                   "transport", "apaar_id", "apaar_status"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"unknown profile field: {', '.join(sorted(unknown))}")
        cur = self.student_profile(school_id, student_id) or {
            "admission_no": "", "gender": "", "dob": "", "father_name": "", "mother_name": "",
            "parent_phone": "", "status": "active", "transport": 0, "apaar_id": "",
            "apaar_status": "not_started"}
        new = {**{k: cur[k] for k in allowed}, **{k: (int(v) if k == "transport" else v) for k, v in fields.items()}}
        adm = new["admission_no"]
        if adm:
            other = self.student_by_admission(school_id, adm)
            if other is not None and other["student_id"] != student_id:
                raise ValueError(f"admission number {adm} already belongs to another student")
        with self._conn_lock:
            try:
                self.conn.execute(
                    "INSERT INTO student_profiles (school_id, student_id, admission_no, gender, dob, father_name,"
                    " mother_name, parent_phone, status, transport, apaar_id, apaar_status, updated_by, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(school_id, student_id) DO UPDATE SET admission_no=excluded.admission_no,"
                    " gender=excluded.gender, dob=excluded.dob, father_name=excluded.father_name,"
                    " mother_name=excluded.mother_name, parent_phone=excluded.parent_phone, status=excluded.status,"
                    " transport=excluded.transport, apaar_id=excluded.apaar_id, apaar_status=excluded.apaar_status,"
                    " updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                    (school_id, student_id, adm, new["gender"], new["dob"], new["father_name"], new["mother_name"],
                     new["parent_phone"], new["status"], new["transport"], new["apaar_id"], new["apaar_status"],
                     user_id, _now()))
            except Exception as e:  # noqa: BLE001 - the unique index is the last word on a duplicate admission no
                if "UNIQUE" in str(e).upper() or "unique" in str(e):
                    raise ValueError(f"admission number {adm} already belongs to another student") from None
                raise
            self._commit()
        return self.student_profile(school_id, student_id)
