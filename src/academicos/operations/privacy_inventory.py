"""The children's-data inventory as data (COMP-1; docs/data-flows.md is its
prose form and wins where they differ, because it was read from the code).

A school that must answer "what do you hold about my child, where, who else
sees it, and for how long?" gets this list from `GET /api/v1/privacy/inventory`
instead of a PDF. `retention_set` is False where no period is written down
anywhere: the product keeps that data until the owner and the school's DPA set
one (docs/compliance.md, decision D6). It says so; it does not invent one.
"""
from __future__ import annotations

from dataclasses import dataclass

GOOGLE = "Google Cloud (hosting)"


@dataclass(frozen=True)
class Category:
    id: str
    data: str
    whose: str
    purpose: str
    stored_in: str
    processors: tuple[str, ...]
    retention: str
    retention_set: bool
    erased_on_request: bool
    children: bool  # a minor's data (every student)


INVENTORY: tuple[Category, ...] = (
    Category("account", "Name, email, role, school, password hash", "Staff, students, parents",
             "Signing in and showing each person their own school's records", "Cloud SQL users",
             (GOOGLE,), "Until erased or the account is closed; no period set", False, True, True),
    Category("sessions", "Sign-in session tokens", "Everyone signed in", "Keeping a person signed in",
             "Cloud SQL sessions", (GOOGLE,), "30 days; expired rows deleted daily", True, True, False),
    Category("sign_in_codes", "Emailed or SMS sign-in codes (hashed)", "Principals, students, parents",
             "One-time sign-in", "Operations store", (GOOGLE,), "10 minutes; expired rows deleted daily", True,
             True, False),
    Category("parental_consent", "Guardian name, relationship, method, status", "Students and their guardians",
             "Proof that a guardian agreed before a child's work is processed (DPDP s.9)", "Cloud SQL parental_consents",
             (GOOGLE,), "While the student is on the roll; no period set", False, True, True),
    Category("student_record", "Admission number, birth date, parents' names and mobile numbers", "Students",
             "The school's office record", "Operations store student_profiles", (GOOGLE,),
             "While the student is on the roll; no period set", False, True, True),
    Category("admission_enquiries", "A child's name and class sought, a parent's name and mobile, notes",
             "Prospective families (not yet students)", "Answering an admission enquiry and following it up",
             "Operations store admission_enquiries", (GOOGLE,),
             "Until the principal deletes the enquiry; no period set", False, True, True),
    Category("answer_sheets", "Answer-sheet photos, PDFs and the text read from them", "Students",
             "Marking a student's paper, with a teacher's review", "GCS scan-media; Cloud SQL scan_sessions",
             (GOOGLE, "Sarvam AI (api.sarvam.ai), only when its key is set"),
             "No period set; deleted on erasure", False, True, True),
    Category("marks", "Marks, graded sheets, absences, report-card remarks", "Students",
             "Reporting a student's progress to the school and the family", "Cloud SQL; operations store",
             (GOOGLE,), "No period set; deleted on erasure", False, True, True),
    Category("homework", "Homework answers, feedback and photos of written work", "Students",
             "Setting, collecting and marking homework", "Operations store; GCS homework-media",
             (GOOGLE, "Sarvam AI (api.sarvam.ai), only when its key is set",
              "Anthropic (api.anthropic.com), only when its key is set"),
             "No period set; deleted on erasure", False, True, True),
    Category("learning", "Mastery model, learner events, practice sets", "Students",
             "Showing a student what to practise next. Not used for advertising or profiling for any other purpose",
             "Cloud SQL; operations store", (GOOGLE,), "No period set; deleted on erasure", False, True, True),
    Category("tutor", "Doubts a student asked the AI tutor, and its answers (identifying details removed)", "Students",
             "Answering a student's doubt from the class's reviewed question bank, and letting teachers see it",
             "Operations store", (GOOGLE, "Sarvam AI (api.sarvam.ai), only when its key is set; sent without a name or id",
                                 "Anthropic (api.anthropic.com), only when its key is set; sent without a name or id"),
             "No period set; deleted on erasure", False, True, True),
    Category("attendance", "Daily attendance marks", "Students", "The school's attendance register",
             "Operations store", (GOOGLE,), "No period set; deleted on erasure", False, True, True),
    Category("fees", "Fees charged, receipts, concessions, dues", "Students and the paying guardian",
             "The school's fee ledger", "Operations store", (GOOGLE,),
             "No period set; a receipt is a financial record the school may have to keep", False, True, True),
    Category("messages", "Messages between a guardian and a teacher", "Guardians, staff",
             "School-family communication", "Operations store", (GOOGLE,), "No period set; deleted on erasure",
             False, True, True),
    Category("contact_numbers", "Mobile number and SMS/WhatsApp consent", "Staff, parents (never students)",
             "Sending school notices", "Operations store",
             (GOOGLE, "MSG91 (SMS), only when its key is set", "WhatsApp Business Platform, only when its key is set"),
             "Until withdrawn or erased", True, True, False),
    Category("notifications", "Notifications, digests, push device tokens", "Everyone",
             "Telling a person what changed", "Operations store",
             (GOOGLE, "Firebase Cloud Messaging for push"), "No period set; deleted on erasure", False, True, True),
    Category("staff_records", "Staff records and pay", "Staff only", "Running the school's payroll",
             "Operations store", (GOOGLE,), "Kept as a financial record; counsel to confirm", False, False, False),
    Category("audit_log", "Who did what, with ids", "Everyone", "Security, accountability and CERT-In's log duty",
             "Cloud SQL audit_log (append-only)", (GOOGLE,),
             "Never deleted by the app; at least 180 days required", True, False, True),
    Category("backups", "Everything above", "Everyone", "Recovering from a failure", "Cloud SQL backups, backups bucket",
             (GOOGLE,), "The backup settings' own expiry; owner to confirm", False, False, True),
)

# What the product does NOT do with a child's data. A claim a school can hold
# the product to, so each line is one the code backs or a test pins.
NEVER = (
    "Show advertising or build a profile of a child for any purpose except showing that child what to practise next.",
    "Send a student's work to the question-bank API or any outside service except the processors listed above.",
    "Store an Aadhaar number. APAAR and UDISE+ fields hold the school's own admission number and a status only.",
)
