"""What any school gives us to start, and how far it has got (ONB-1).

AcademicOS is not built for one school. A school that signs up gives us the same
things whichever board it follows or however many classes it has: who it is, how
its year runs, its classes and subjects, its people, its fees, its rules, its
paperwork. This module is that list, as data, so the wizard, the readiness
checklist and the documentation are one thing and cannot drift apart:

  * `SECTIONS`: the questions, each with its type, choices, default and help, so a
    school that is not CBSE, or has three terms, or runs six days a week, answers
    the same screen. A field is here only when something in the product reads it
    or a person at VidyuthlabsTeam must have it to switch the school on; a field
    that "might be useful" is not asked.
  * `readiness()`: every item a school must or should finish, computed on each
    call from what the school actually has (never ticked by hand), each saying
    what is missing and where to fix it.
  * The answers a school has saved so far, per section, versioned, so the wizard
    resumes on any device and two people cannot silently overwrite each other.

Credentials are never asked. The SMS gateway key, the LLM key and the like live in
Secret Manager and are the operator's; this list shows only whether the operator
has set them.
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

ONBOARDING_SCHEMA = """
-- ONB-1: a school's saved wizard answers, one row per section, versioned.
CREATE TABLE IF NOT EXISTS onboarding_answers (
    school_id TEXT NOT NULL,
    section TEXT NOT NULL,
    data TEXT NOT NULL,
    version INTEGER NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (school_id, section)
);
-- ONB-2: a file a school uploaded for onboarding. Line numbers and counts only:
-- the rows and the plan are re-read from the file, which is deleted when the file
-- is applied, discarded or has waited 14 days (documents are kept until removed).
CREATE TABLE IF NOT EXISTS onboarding_uploads (
    id TEXT PRIMARY KEY,
    school_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    content_type TEXT NOT NULL,
    status TEXT NOT NULL,
    blob_key TEXT,
    file_present INTEGER NOT NULL DEFAULT 1,
    scanned TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '[]',
    counts TEXT NOT NULL DEFAULT '{}',
    applied_total INTEGER NOT NULL DEFAULT 0,
    last_run TEXT NOT NULL DEFAULT '{}',
    academic_year_id TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (school_id, kind, sha256)
);
CREATE INDEX IF NOT EXISTS idx_onboarding_uploads_school ON onboarding_uploads(school_id, kind);
"""

MAX_UPLOADS_PER_SCHOOL = 400
BOARDS = (("cbse", "CBSE"), ("icse", "ICSE / ISC"), ("state", "State board"), ("ib", "IB"),
          ("cambridge", "Cambridge (IGCSE / A level)"), ("nios", "NIOS"), ("other", "Other"))
STATES = ("Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
          "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur",
          "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
          "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Andaman and Nicobar Islands",
          "Chandigarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Jammu and Kashmir", "Ladakh",
          "Lakshadweep", "Puducherry")
MEDIA = ("English", "Hindi", "Kannada", "Tamil", "Telugu", "Malayalam", "Marathi", "Gujarati", "Bengali",
         "Odia", "Punjabi", "Urdu", "Other")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass(frozen=True)
class Field_:
    key: str
    label: str
    type: str                         # text | longtext | choice | multi | number | bool | date | time | email | phone | url
    required: bool = False
    choices: tuple[tuple[str, str], ...] = ()
    default: Any = None
    help: str = ""
    pattern: Optional[str] = None
    pattern_hint: str = ""
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    max_length: int = 200
    show_if: Optional[tuple[str, str]] = None      # (other field, value) -- the field shows only then


@dataclass(frozen=True)
class Section:
    key: str
    title: str
    title_hi: str
    intro: str
    fields: tuple[Field_, ...] = ()
    uploads: tuple[str, ...] = ()          # import kinds and document kinds this section takes
    action: Optional[str] = None           # a server action the section can run: "school_setup"
    link: Optional[str] = None             # an existing screen the section hands over to


def _c(*pairs) -> tuple[tuple[str, str], ...]:
    return tuple((p, p) if isinstance(p, str) else p for p in pairs)


GRADE_CHOICES = (("-2", "Nursery"), ("-1", "LKG"), ("0", "UKG")) + tuple((str(n), f"Class {n}") for n in range(1, 13))

SECTIONS: tuple[Section, ...] = (
    Section("school", "About your school", "आपके स्कूल के बारे में",
            "These appear on every paper, report card and receipt.",
            (Field_("name", "School name", "text", True, help="As it should be printed.", max_length=120),
             Field_("address", "Address", "longtext", help="Street, area, city, PIN.", max_length=200),
             Field_("city", "City or town", "text", max_length=80),
             Field_("state", "State or UT", "choice", choices=_c(*STATES)),
             Field_("pin", "PIN code", "text", pattern=r"^\d{6}$", pattern_hint="6 digits"),
             Field_("board", "Board", "choice", True, choices=BOARDS, default="cbse",
                    help="Decides the syllabus we load for each class. Other boards start with no subjects and "
                         "you add yours."),
             Field_("board_other", "Name of the board", "text", show_if=("board", "other"), max_length=80),
             Field_("affiliation_no", "Affiliation number", "text", max_length=30,
                    help="Printed on the paper header with the board."),
             Field_("udise", "UDISE+ code", "text", pattern=r"^\d{11}$", pattern_hint="11 digits",
                    help="Optional. On your UDISE+ or affiliation letter."),
             Field_("school_type", "Boys, girls or co-ed", "choice", choices=(("coed", "Co-educational"),
                                                                              ("boys", "Boys only"),
                                                                              ("girls", "Girls only")),
                    default="coed"),
             Field_("medium", "Medium of instruction", "multi", choices=_c(*MEDIA), default=["English"],
                    help="Papers and notices can be made in these languages."),
             Field_("phone", "Office phone", "phone", pattern=r"^[0-9+\- ]{7,16}$", pattern_hint="7 to 16 digits"),
             Field_("email", "Office email", "email"),
             Field_("website", "Website", "url", max_length=120),
             Field_("principal_name", "Principal's name", "text", help="Printed under the signature on report cards.",
                    max_length=80),
             Field_("established", "Year established", "number", minimum=1800, maximum=2100))),
    Section("branding", "Logo and signature", "लोगो और हस्ताक्षर",
            "Used on printed papers, report cards and fee receipts. Our own screens keep the AcademicOS look.",
            uploads=("logo", "principal_signature")),
    Section("structure", "Your year, classes and day", "आपका वर्ष, कक्षाएँ और दिन",
            "We make the academic year, terms, classes, sections and the bell schedule from these answers. "
            "You can change any of it later.",
            (Field_("year_start_month", "The school year starts in", "choice", True,
                    choices=(("4", "April"), ("6", "June"), ("7", "July"), ("1", "January")), default="4"),
             Field_("terms", "Terms in a year", "choice", True,
                    choices=(("1", "One (whole year)"), ("2", "Two (half-yearly)"), ("3", "Three (trimesters)")),
                    default="2"),
             Field_("grades", "Classes you teach", "multi", True, choices=GRADE_CHOICES,
                    default=["6", "7", "8", "9", "10"],
                    help="Nursery, LKG and UKG, and classes 11 and 12, are made without a syllabus: "
                         "add their subjects with the Subjects upload."),
             Field_("sections_each", "Sections in each class", "number", True, default=1, minimum=1, maximum=12,
                    help="1 gives section A; 3 gives A, B and C. Different counts per class: upload "
                         "'Classes and sections' later."),
             Field_("working_days", "Days the school runs", "multi", True, choices=tuple((d, d.title()) for d in DAYS),
                    default=["monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]),
             Field_("alt_saturdays", "Second and fourth Saturdays are off", "bool", default=False,
                    show_if=("working_days", "saturday")),
             Field_("day_starts", "First period starts at", "time", True, default="08:00"),
             Field_("periods", "Periods in a day", "number", True, default=8, minimum=1, maximum=12),
             Field_("period_minutes", "Minutes in a period", "number", True, default=40, minimum=20, maximum=90),
             Field_("break_after", "Break after period", "number", default=4, minimum=0, maximum=12,
                    help="0 for no break."),
             Field_("break_minutes", "Break length (minutes)", "number", default=20, minimum=5, maximum=90)),
            action="school_setup"),
    Section("academics", "Exams and grading", "परीक्षा और ग्रेडिंग",
            "How marks become grades on your report card. Nothing is invented: choose the scheme your board "
            "or school uses.",
            (Field_("assessment", "How you assess", "choice", True, default="pa_summative",
                    choices=(("pa_summative", "Periodic tests plus term exams (CBSE style)"),
                             ("unit_half_annual", "Unit tests, half-yearly and annual exams"),
                             ("continuous", "Continuous assessment, no formal exams"),
                             ("custom", "Something else; our team will ask you"))),
             Field_("grading", "Report card shows", "choice", True, default="grades9",
                    choices=(("grades9", "9-point grades (A1 to E2)"), ("grades5", "5-point grades (A to E)"),
                             ("percent", "Percentage"), ("marks", "Marks only"),
                             ("custom", "A scale of our own; our team will ask you"))),
             Field_("pass_percent", "Pass mark (%)", "number", True, default=33, minimum=0, maximum=100),
             Field_("report_cycle", "Report cards", "choice", default="per_term",
                    choices=(("per_term", "After every term"), ("annual", "Once a year"), ("both", "Both"))),
             Field_("planning_rules_confirmed", "We have set the teaching-period rules", "bool", default=False,
                    help="Periods per subject, buffer and revision days, exam windows: set on the Planning "
                         "settings screen.")),
            link="/school/planning"),
    Section("people", "Teachers, students and parents", "शिक्षक, छात्र और अभिभावक",
            "Upload a spreadsheet for each. Nobody gets an account until they accept an emailed invite.",
            uploads=("sections", "teachers", "subjects", "allocations", "students", "parents", "rooms")),
    Section("calendar", "Holidays and calendar", "छुट्टियाँ और कैलेंडर",
            "Upload your holiday list, or paste your academic calendar on the calendar screen.",
            uploads=("holidays", "academic_calendar_file"), link="/school/calendar-import"),
    Section("fees", "Fees", "शुल्क",
            "Record fee heads and offline payments. Online payment is not available yet.",
            (Field_("fees_in_use", "Will you record fees in AcademicOS?", "choice", True, default="yes",
                    choices=(("yes", "Yes, from the start"), ("later", "Later"), ("no", "No, we use another system"))),
             Field_("payment_modes", "How parents pay today", "multi", default=["cash", "upi"], show_if=("fees_in_use", "yes"),
                    choices=(("cash", "Cash"), ("cheque", "Cheque"), ("bank", "Bank transfer"),
                             ("upi", "UPI to the school"), ("card", "Card machine at school")),
                    help="We record these payments. We do not collect money online."),
             Field_("receipt_prefix", "Receipt number prefix", "text", pattern=r"^[A-Za-z0-9-]{0,8}$",
                    pattern_hint="up to 8 letters, digits or -", show_if=("fees_in_use", "yes"), max_length=8)),
            uploads=("fee_heads", "fee_circular")),
    Section("communication", "Messages to parents", "अभिभावकों को संदेश",
            "Notices go in the app and, where you allow it, by SMS. We never ask for your gateway key here.",
            (Field_("sms_allowed", "Send SMS to parents", "bool", default=True),
             Field_("sms_sender", "Your own 6-letter SMS sender name (optional)", "text", pattern=r"^[A-Za-z]{6}$",
                    pattern_hint="exactly 6 letters", show_if=("sms_allowed", "true"), max_length=6,
                    help="Leave this empty to send through AcademicOS's shared sender, which works from day one. "
                         "If you already have your own DLT-registered sender name, give it here and "
                         "messages will show your school's name."),
             Field_("dlt_entity", "Your DLT entity ID (only with your own sender)", "text", pattern=r"^\d{0,20}$",
                    pattern_hint="digits only", show_if=("sms_allowed", "true"), max_length=20),
             Field_("otp_template_id", "DLT template ID for parent sign-in codes (optional)", "text",
                    pattern=r"^[A-Za-z0-9]{0,40}$", pattern_hint="letters and digits only",
                    show_if=("sms_allowed", "true"), max_length=40,
                    help="Parents can sign in with a code sent to their mobile. Leave empty to use AcademicOS's "
                         "shared template; give yours if your own sender needs its own approved text."),
             Field_("language", "Language for parent notices", "choice", default="en",
                    choices=(("en", "English"), ("hi", "Hindi"), ("both", "Both")),
                    help="Other languages: tell us which; Hindi and English are ready."),
             Field_("quiet_from", "No notices after", "time", default="20:00"),
             Field_("quiet_to", "No notices before", "time", default="07:00"))),
    Section("privacy", "Privacy, consent and agreement", "गोपनीयता, सहमति और अनुबंध",
            "Required by India's DPDP Act before any student data is entered.",
            (Field_("consent_method", "How you collect parents' consent", "choice", True, default="admission_form",
                    choices=(("admission_form", "Signed admission form"), ("slip", "Separate consent slip"),
                             ("both", "Both")),
                    help="You keep the paper originals; we record that consent was given."),
             Field_("grievance_name", "Grievance officer's name", "text", True, max_length=80,
                    help="A parent can write to this person about their child's data."),
             Field_("grievance_email", "Grievance officer's email", "email", True),
             Field_("ai_homework_reading", "Allow AI to read photographed homework", "bool", default=False,
                    help="Off by default. If on, a student's photo is sent to an outside AI service to read the "
                         "handwriting, as set out in your data agreement. A teacher checks every mark.")),
            uploads=("signed_agreement", "affiliation_certificate"), link="/school/pilot-agreement"),
    Section("launch", "Check and go live", "जाँचें और शुरू करें",
            "Everything below must be green, or marked as skipped for now, before you invite everyone."),
)
SECTION_BY_KEY = {s.key: s for s in SECTIONS}
FIELD_BY_KEY = {(s.key, f.key): f for s in SECTIONS for f in s.fields}


# ------------------------------------------------------------------ the documents (PDF and image uploads)

@dataclass(frozen=True)
class DocumentKind:
    key: str
    title: str
    help: str
    families: tuple[str, ...]
    required: bool = False


DOCUMENTS: dict[str, DocumentKind] = {d.key: d for d in (
    DocumentKind("principal_signature", "Principal's signature", "A photo or scan of the signature on a white background; "
                 "printed on report cards and receipts. PNG or JPEG.", ("png", "jpeg")),
    DocumentKind("affiliation_certificate", "Affiliation certificate", "The board's affiliation letter, as a PDF or a "
                 "clear photo. Kept for your records and for our team to confirm the school.", ("pdf", "png", "jpeg")),
    DocumentKind("signed_agreement", "Signed data agreement", "If your trustees signed the data agreement on paper, "
                 "a scan of it. Accepting it on screen is enough on its own.", ("pdf", "png", "jpeg")),
    DocumentKind("academic_calendar_file", "Academic calendar", "Your published calendar (PDF or photo). Kept with your "
                 "papers; to put its dates on the school calendar, paste them in the calendar screen or "
                 "upload the holiday list.", ("pdf", "png", "jpeg")),
    DocumentKind("fee_circular", "Fee circular", "The fee structure you gave parents (PDF or photo), kept for "
                 "reference while you check the fee list.", ("pdf", "png", "jpeg")),
)}


# ------------------------------------------------------------------ answers

class AnswersRefused(ValueError):
    """Some answers are wrong; `.errors` maps a field to what to fix."""

    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def _truthy(v: Any) -> bool:
    return v is True or (isinstance(v, str) and v.lower() in ("true", "yes", "1"))


def _visible(f: Field_, data: dict[str, Any]) -> bool:
    if f.show_if is None:
        return True
    other, value = f.show_if
    have = data.get(other)
    if isinstance(have, list):
        return value in have
    if value == "true":
        return _truthy(have)
    return str(have) == value


def validate_answers(section: str, raw: dict[str, Any]) -> dict[str, Any]:
    """The cleaned answers for a section. Unknown fields are refused, never dropped."""
    sec = SECTION_BY_KEY.get(section)
    if sec is None:
        raise KeyError(section)
    known = {f.key: f for f in sec.fields}
    errors = {k: "this question is not part of this step" for k in raw if k not in known}
    out: dict[str, Any] = {}
    shown = {**{x.key: x.default for x in sec.fields}, **raw}
    for f in sec.fields:
        if not _visible(f, shown):
            continue
        v = raw[f.key] if f.key in raw else f.default
        if v is None or v == "" or v == []:
            if f.required:
                errors[f.key] = f"{f.label}: answer this to go on"
            continue
        try:
            out[f.key] = _clean_value(f, v)
        except ValueError as e:
            errors[f.key] = str(e)
    if errors:
        raise AnswersRefused(errors)
    return out


def _clean_value(f: Field_, v: Any) -> Any:
    t = f.type
    allowed = {c[0] for c in f.choices}
    if t in ("text", "longtext", "email", "phone", "url"):
        s = " ".join(str(v).split()) if t != "longtext" else "\n".join(" ".join(x.split()) for x in str(v).splitlines())
        s = s.strip()
        if len(s) > f.max_length:
            raise ValueError(f"{f.label}: at most {f.max_length} characters")
        if t == "email" and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", s):
            raise ValueError(f"{f.label}: write an email address like name@school.org")
        if t == "url" and not re.match(r"^https?://[^\s]+$", s):
            raise ValueError(f"{f.label}: start with https://")
        if f.pattern and s and not re.match(f.pattern, s):
            raise ValueError(f"{f.label}: {f.pattern_hint or 'is not in the right form'}")
        return s
    if t == "choice":
        if str(v) not in allowed:
            raise ValueError(f"{f.label}: choose one of the options")
        return str(v)
    if t == "multi":
        if not isinstance(v, list) or any(str(x) not in allowed for x in v):
            raise ValueError(f"{f.label}: choose from the options")
        return [str(x) for x in dict.fromkeys(v)]
    if t == "number":
        try:
            n = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{f.label}: write a number") from None
        if f.minimum is not None and n < f.minimum or f.maximum is not None and n > f.maximum:
            raise ValueError(f"{f.label}: between {f.minimum:g} and {f.maximum:g}")
        return int(n) if n == int(n) else n
    if t == "bool":
        if not isinstance(v, bool):
            raise ValueError(f"{f.label}: yes or no")
        return v
    if t == "time":
        if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", str(v)):
            raise ValueError(f"{f.label}: a time like 08:00")
        return str(v)
    if t == "date":
        from datetime import date
        try:
            return date.fromisoformat(str(v)).isoformat()
        except ValueError:
            raise ValueError(f"{f.label}: a date like 2026-04-01") from None
    raise ValueError(f"{f.label}: unsupported")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class OnboardingMixin:
    """Added to OperationsStore."""

    def onboarding_answers(self, school_id: str) -> dict[str, dict]:
        out = {}
        for r in self._fetchall("SELECT * FROM onboarding_answers WHERE school_id=?", (school_id,)):
            out[r["section"]] = {"data": json.loads(r["data"]), "version": r["version"],
                                 "updatedBy": r["updated_by"], "updatedAt": r["updated_at"]}
        return out

    def save_onboarding_answers(self, school_id: str, section: str, data: dict, *, base_version: int,
                                user_id: str) -> int:
        """Replace a section's answers if nobody saved it since `base_version` (0 for a first save).
        Raises ValueError("conflict") when someone did."""
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > 20_000:
            raise ValueError("these answers are too long")
        with self._conn_lock:
            cur = self.conn.execute("SELECT version FROM onboarding_answers WHERE school_id=? AND section=?",
                                    (school_id, section)).fetchone()
            have = cur[0] if cur else 0
            if have != base_version:
                raise ValueError("conflict")
            self.conn.execute(
                "INSERT INTO onboarding_answers (school_id, section, data, version, updated_by, updated_at) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(school_id, section) DO UPDATE SET data=excluded.data, "
                "version=excluded.version, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                (school_id, section, encoded, have + 1, user_id, _now()))
            self._commit()
        return have + 1

    # ---- uploads
    def onboarding_upload(self, upload_id: str, school_id: str) -> Optional[dict]:
        r = self._fetchone("SELECT * FROM onboarding_uploads WHERE id=? AND school_id=?", (upload_id, school_id))
        return _upload_row(r) if r else None

    def onboarding_uploads_for(self, school_id: str) -> list[dict]:
        return [_upload_row(r) for r in self._fetchall(
            "SELECT * FROM onboarding_uploads WHERE school_id=? ORDER BY created_at DESC, id", (school_id,))]

    def claim_onboarding_upload(self, *, school_id: str, kind: str, filename: str, sha256: str, size: int,
                                content_type: str, scanned: str, notes: list[str], created_by: str,
                                academic_year_id: Optional[str]) -> tuple[dict, bool]:
        """(the upload, whether this call made it). The same file for the same kind is one upload: a
        second press of Upload, or the file again tomorrow, gets the first one's record back."""
        uid = uuid.uuid4().hex
        now = _now()
        with self._conn_lock:
            n = self.conn.execute("SELECT COUNT(*) FROM onboarding_uploads WHERE school_id=?",
                                  (school_id,)).fetchone()[0]
            made = self.conn.execute(
                "INSERT INTO onboarding_uploads (id, school_id, kind, filename, sha256, size, content_type, status,"
                " scanned, notes, academic_year_id, created_by, created_at, updated_at) "
                "SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,? WHERE ? < ? "
                "ON CONFLICT(school_id, kind, sha256) DO NOTHING",
                (uid, school_id, kind, filename, sha256, size, content_type, "received", scanned,
                 json.dumps(notes), academic_year_id, created_by, now, now, n, MAX_UPLOADS_PER_SCHOOL)).rowcount
            self._commit()
        row = self._fetchone("SELECT * FROM onboarding_uploads WHERE school_id=? AND kind=? AND sha256=?",
                             (school_id, kind, sha256))
        if row is None:
            raise ValueError(f"at most {MAX_UPLOADS_PER_SCHOOL} uploads per school; remove old ones first")
        return _upload_row(row), bool(made)

    def claim_onboarding_apply(self, upload_id: str, school_id: str, *, stale_before: str) -> bool:
        """Take the right to apply this upload, atomically. False when another apply holds it (one that has
        not moved since `stale_before` is taken to have crashed and can be taken over)."""
        with self._conn_lock:
            n = self.conn.execute(
                "UPDATE onboarding_uploads SET status='applying', updated_at=? WHERE id=? AND school_id=? "
                "AND (status<>'applying' OR updated_at<?)", (_now(), upload_id, school_id, stale_before)).rowcount
            self._commit()
        return bool(n)

    def update_onboarding_upload(self, upload_id: str, **fields: Any) -> None:
        allowed = {"status", "blob_key", "file_present", "counts", "applied_total", "last_run", "notes"}
        sets, vals = [], []
        for k, v in fields.items():
            if k not in allowed:
                raise KeyError(k)
            sets.append(f"{k}=?")
            vals.append(json.dumps(v) if k in ("counts", "last_run", "notes") else v)
        with self._conn_lock:
            self.conn.execute(f"UPDATE onboarding_uploads SET {', '.join(sets)}, updated_at=? WHERE id=?",
                              (*vals, _now(), upload_id))
            self._commit()

    def delete_onboarding_upload(self, upload_id: str, school_id: str) -> bool:
        with self._conn_lock:
            n = self.conn.execute("DELETE FROM onboarding_uploads WHERE id=? AND school_id=?",
                                  (upload_id, school_id)).rowcount
            self._commit()
        return bool(n)

    def forget_onboarding(self, school_id: str) -> int:
        with self._conn_lock:
            n = self.conn.execute("DELETE FROM onboarding_answers WHERE school_id=?", (school_id,)).rowcount
            n += self.conn.execute("DELETE FROM onboarding_uploads WHERE school_id=?", (school_id,)).rowcount
            self._commit()
        return n


def _upload_row(r: dict) -> dict:
    return {**r, "notes": json.loads(r["notes"] or "[]"), "counts": json.loads(r["counts"] or "{}"),
            "last_run": json.loads(r["last_run"] or "{}"), "file_present": bool(r["file_present"])}


# ------------------------------------------------------------------ readiness

REQUIRED, RECOMMENDED, OPTIONAL = "required", "recommended", "optional"


@dataclass
class Item:
    key: str
    section: str
    title: str
    level: str
    done: bool
    detail: str
    skipped: bool = False
    owner: str = "school"              # school | operator -- who has to act
    fix: str = ""                      # the wizard step, or an app route, where it is done


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def readiness(*, school_id: str, cs, users, ops, sms_configured: bool, ai_configured: bool) -> list[Item]:
    """Every item, from the school's data. `cs` curriculum store, `users` user store, `ops` operations store."""
    answers = ops.onboarding_answers(school_id)

    def ans(section: str) -> dict:
        return answers.get(section, {}).get("data", {})

    skipped = set(ans("_skipped").get("items", []))
    profile = cs.get_school_profile(school_id)
    years = sorted(cs.academic_years_for_school(school_id), key=lambda y: y.start_date)
    year = years[-1] if years else None
    grades = cs.grades_for_year(year.id) if year else []
    terms = cs.terms_for_year(year.id) if year else []
    cal = cs.get_calendar_for_year(year.id) if year else None
    holidays = cs.holidays_for_calendar(cal.id) if cal else []
    bells = cs.bell_schedules_for_year(year.id) if year else []
    sections = [s for g in grades for s in cs.sections_for_grade(g.id)]
    subjects = [s for g in grades for s in cs.subjects_for_grade(g.id)]
    allocations = cs.allocations_for_year(year.id) if year else []
    staffed = [a for a in allocations if a.teacher_id]
    timetable = bool(year and cs.timetable_for_year(year.id))
    teachers = users.users_for_school(school_id, role="teacher")
    students = users.users_for_school(school_id, role="student")
    invites = users.invites_for_school(school_id)
    open_invites = [i for i in invites if not i.used_by and not i.revoked_at]
    fee_heads = ops.fee_heads(school_id, year.id) if year else []
    uploads = ops.onboarding_uploads_for(school_id)
    docs = {u["kind"] for u in uploads if u["kind"] in DOCUMENTS and u["status"] == "stored"}
    pilot = ops.pilot_acceptance(school_id)
    school, structure, privacy, fees = ans("school"), ans("structure"), ans("privacy"), ans("fees")
    from .pilot_agreement import VERSION  # noqa: F401  (acceptance is looked up for the current version)

    named = bool(profile and (profile.name or "").strip())
    items: list[Item] = []

    def add(key, section, title, level, done, detail, *, owner="school", fix=""):
        items.append(Item(key, section, title, level, bool(done), detail, key in skipped and not done, owner,
                          fix or section))

    add("school.name", "school", "School name", REQUIRED, named,
        profile.name if named else "Not set: papers and receipts print no school name")
    add("school.board", "school", "Board and affiliation", REQUIRED, bool(school.get("board")),
        dict(BOARDS).get(school.get("board", ""), "") or "Say which board you follow")
    add("school.contact", "school", "Address and phone", RECOMMENDED,
        bool(school.get("address") or (profile and profile.address)) and bool(school.get("phone")),
        "Printed on receipts and report cards" if school.get("phone") else "Add an address and an office phone")
    add("school.logo", "branding", "Logo", RECOMMENDED, bool(profile and profile.has_logo),
        "On every paper" if profile and profile.has_logo else "Papers print without a logo")
    add("school.signature", "branding", "Principal's signature", OPTIONAL, "principal_signature" in docs,
        "Printed on report cards" if "principal_signature" in docs else "Report cards print a blank signature line")
    add("structure.year", "structure", "Academic year, terms and bell", REQUIRED, bool(year and terms and bells),
        f"{year.label}: {_plural(len(terms), 'term', 'terms')}, {_plural(len(bells), 'bell schedule', 'bell schedules')}"
        if year else "Not made yet: answer the questions and press Set up", fix="structure")
    add("structure.classes", "structure", "Classes and sections", REQUIRED, bool(sections),
        f"{_plural(len(grades), 'class', 'classes')}, {_plural(len(sections), 'section', 'sections')}" if sections
        else "No classes yet", fix="structure")
    add("structure.subjects", "structure", "Subjects for each class", REQUIRED,
        bool(grades) and all(cs.subjects_for_grade(g.id) for g in grades),
        f"{_plural(len(subjects), 'subject', 'subjects')}" if subjects else
        "No subjects yet" + (": add yours with the Subjects upload" if school.get("board") not in (None, "cbse") else ""),
        fix="people")
    add("structure.calendar", "calendar", "Holidays on the calendar", RECOMMENDED, bool(holidays),
        _plural(len(holidays), "holiday", "holidays") if holidays else "No holidays yet: teaching-day counts will be too high")
    add("academics.grading", "academics", "Exams and grading", REQUIRED, bool(ans("academics").get("grading")),
        "Chosen" if ans("academics").get("grading") else "Choose how report cards show marks")
    add("academics.planning", "academics", "Teaching-period rules", RECOMMENDED,
        bool(ans("academics").get("planning_rules_confirmed")),
        "Confirmed" if ans("academics").get("planning_rules_confirmed")
        else "Defaults are labelled provisional until you confirm them", fix="academics")
    add("people.teachers", "people", "Teachers", REQUIRED, bool(teachers or open_invites),
        f"{len(teachers)} joined, {len([i for i in open_invites if i.role == 'teacher'])} invited"
        if teachers or open_invites else "No teacher invited yet")
    add("people.allocations", "people", "A teacher for each subject", REQUIRED,
        bool(allocations) and len(staffed) == len(allocations),
        f"{len(staffed)} of {len(allocations)} subject slots have a teacher" if allocations else "Nothing assigned yet")
    add("people.timetable", "people", "Timetable", RECOMMENDED, timetable, "Published" if timetable else
        "Not made yet; the timetable screen can make one once teachers are assigned", fix="/school/timetable")
    add("people.students", "people", "Students", REQUIRED, bool(students or [i for i in open_invites if i.role == "student"]),
        f"{len(students)} joined" if students else "No student invited yet")
    add("people.parents", "people", "Parents linked to students", RECOMMENDED,
        bool([i for i in invites if i.role == "parent"]) or bool(users.users_for_school(school_id, role="parent")),
        "Parents see homework, marks, fees and attendance" if users.users_for_school(school_id, role="parent")
        else "No parent invited yet")
    if fees.get("fees_in_use", "yes") == "yes":
        add("fees.heads", "fees", "Fee structure", RECOMMENDED, bool(fee_heads),
            _plural(len(fee_heads), "fee", "fees") if fee_heads else "No fees entered yet")
    add("privacy.agreement", "privacy", "Data agreement accepted", REQUIRED, bool(pilot),
        "Accepted" if pilot else "The principal accepts the agreement before any student data is entered",
        fix="/school/pilot-agreement")
    add("privacy.consent", "privacy", "Consent method and grievance officer", REQUIRED,
        bool(privacy.get("consent_method") and privacy.get("grievance_name") and privacy.get("grievance_email")),
        "Recorded" if privacy.get("grievance_email") else "Name your grievance officer and how you collect consent")
    add("operator.sms", "communication", "SMS gateway switched on", OPTIONAL, sms_configured,
        "Ready" if sms_configured else "Our team has not switched SMS on for the server yet; parents get app notices meanwhile",
        owner="operator")
    if ans("privacy").get("ai_homework_reading"):
        add("operator.ai", "privacy", "AI reading of homework photos switched on", OPTIONAL, ai_configured,
            "Ready" if ai_configured else "Our team has not set the AI service up yet", owner="operator")
    for d in DOCUMENTS.values():
        if d.key == "principal_signature":
            continue
        add(f"documents.{d.key}", "privacy" if d.key in ("signed_agreement", "affiliation_certificate")
            else "calendar" if d.key == "academic_calendar_file" else "fees", d.title, OPTIONAL, d.key in docs,
            "Kept" if d.key in docs else "Not uploaded")
    return items


def summarise(items: list[Item]) -> dict[str, Any]:
    """Counts and the verdict. A skipped item counts as settled, not as done."""
    def settled(i: Item) -> bool:
        return i.done or i.skipped
    required = [i for i in items if i.level == REQUIRED]
    blockers = [i for i in required if not settled(i)]
    counted = [i for i in items if i.owner == "school" and i.level != OPTIONAL]
    done = sum(1 for i in counted if settled(i))
    return {"percent": round(100 * done / len(counted)) if counted else 0,
            "blockers": [i.key for i in blockers],
            "readyToLaunch": not blockers,
            "next": next((i.key for i in items if i.level == REQUIRED and not settled(i)), None)
            or next((i.key for i in items if i.level == RECOMMENDED and not settled(i) and i.owner == "school"), None)}


# ------------------------------------------------------------------ from answers to the school's structure

def _add_months(d, months: int):
    from datetime import date
    month = d.month - 1 + months
    return date(d.year + month // 12, month % 12 + 1, 1)


def setup_arguments(structure: dict[str, Any], school: dict[str, Any], today) -> dict[str, Any]:
    """The arguments of curriculum.school_setup.set_up_school for a school's saved answers.
    ValueError names what is missing."""
    from datetime import date, timedelta

    from ..curriculum import school_setup as ss
    if not structure.get("grades"):
        raise ValueError("choose the classes you teach, then press Set up")
    month = int(structure.get("year_start_month", 4))
    first = today.year if today.month >= month else today.year - 1
    start = date(first, month, 1)
    end = _add_months(start, 12) - timedelta(days=1)
    label = ss.year_label(first) if month != 1 else str(first)
    n_terms = int(structure.get("terms", 2))
    cuts = [start] + [_add_months(start, 12 // n_terms * i) for i in range(1, n_terms)] + [end + timedelta(days=1)]
    terms = [ss.TermSpec(f"Term {i + 1}", cuts[i].isoformat(), (cuts[i + 1] - timedelta(days=1)).isoformat())
             for i in range(n_terms)]
    working = set(structure.get("working_days") or ["monday", "tuesday", "wednesday", "thursday", "friday"])
    sections = [chr(65 + i) for i in range(int(structure.get("sections_each", 1)))]
    return dict(
        year_label_=label, start_date=start.isoformat(), end_date=end.isoformat(),
        classes=[ss.ClassSpec(int(g), list(sections)) for g in sorted(structure["grades"], key=int)],
        weekly_off_days=[d for d in DAYS if d not in working],
        alternate_saturday_rule="second_fourth" if structure.get("alt_saturdays") and "saturday" in working else "none",
        terms=terms,
        bell=ss.BellSpec(periods=int(structure.get("periods", 8)), period_minutes=int(structure.get("period_minutes", 40)),
                         starts_at=structure.get("day_starts", "08:00"),
                         break_after_period=int(structure.get("break_after", 4)),
                         break_minutes=int(structure.get("break_minutes", 20))),
        seed_syllabus=(school.get("board") or "cbse") == "cbse")


def affiliation_line(school: dict[str, Any]) -> Optional[str]:
    """What the paper header prints under the school's name: the board and its number."""
    board = school.get("board")
    if not board:
        return None
    label = school.get("board_other") if board == "other" else dict(BOARDS).get(board)
    if not label:
        return None
    return f"{label} Affiliation No. {school['affiliation_no']}" if school.get("affiliation_no") else label


def address_line(school: dict[str, Any]) -> Optional[str]:
    address = school.get("address") or ""
    tail = [x for x in (school.get("city"), school.get("state")) if x and x.lower() not in address.lower()]
    text = ", ".join(x for x in ([address] if address else []) + tail)
    if school.get("pin") and school["pin"] not in text:
        text += f" - {school['pin']}"
    return text[:200] or None
