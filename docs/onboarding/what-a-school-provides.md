# What a school provides to get onboarded

ONB-1 (the list) and ONB-2 (the guided wizard and upload harness). The wizard lives at `/school/onboarding`
(principal only). Nothing here is specific to one school or one board.

Status key: **built** = in the wizard and tested locally; **partial** = built with a stated limit;
**gap** = not built.

## 1. The list

| # | Item | Who provides it | How | Stored in | Status |
|---|---|---|---|---|---|
| 1 | School name, address, board, affiliation no., UDISE+, type, medium, contacts, principal's name | Principal | Wizard "About your school" | `onboarding_answers` | built |
| 2 | Logo, principal's signature | Principal | Image upload (PNG/JPEG, pixel-checked) | blob store `onboarding-uploads` | built |
| 3 | Year start month, terms, classes, sections per class, working days, bell schedule | Principal | Wizard "Your year, classes and day", then one "Set up" action | `CurriculumStore` via `set_up_school` | built; classes 1-10 only (see 4) |
| 4 | Classes 11-12 | Principal | Wizard, made without a syllabus; add subjects with the Subjects upload | `CurriculumStore` | built |
| 4a | Nursery, LKG, UKG | n/a | not supported: grades are whole numbers from 1, and every screen labels them "Class n" | | gap |
| 5 | Assessment style, grading scale, pass mark, report-card cycle | Principal | Wizard "Exams and grading" | `onboarding_answers` | built; custom schemes are flagged for our team |
| 6 | Teaching-period rules (OQ-1..OQ-8, OQ-10) | School | Linked to the Planning settings screen | `CurriculumStore` | built (screen), answers owed by the school |
| 7 | Sections, teachers, subjects, subject allocations, students, parents/guardians, rooms | School office | CSV or Excel upload per kind | `OperationsStore`, `CurriculumStore`, users | built; a student with no email gets an admission-number PIN login (section 5) |
| 8 | Holidays, academic calendar (OQ-11) | School | Holiday upload, or the calendar import screen | `CurriculumStore` | built |
| 9 | Fee heads, fee circular, offline payment modes, receipt prefix | School | Fee-heads upload, PDF/image, wizard | `onboarding_answers`, `OperationsStore` | built; no online payments until a gateway is chosen |
| 10 | SMS to parents, sender name, DLT entity, language, quiet hours | Principal, then operator | Wizard; messages go through the shared MSG91 sender unless the school gives its own sender and DLT entity | `onboarding_answers` | built; gateway keys are never collected |
| 11 | Parent-consent method, grievance officer, AI homework reading (off by default) | Principal | Wizard "Privacy" | `onboarding_answers` | built |
| 12 | Signed data agreement, affiliation certificate | Principal | PDF/image upload; the agreement text itself is accepted on the agreement screen | blob store | built |
| 13 | Platform items: SMS gateway, AI key, backups | Operator (VidyuthLabs) | Shown as "we do this", never asked of the school | Secret Manager | built (status only) |

Textbook editions (OQ-9) are not a school upload yet; they stay with the owner.

## 2. Open questions are per-school settings

OQ-1 to OQ-8 and OQ-10 are answered on the Planning settings screen, school by school. OQ-11 is the
calendar upload. OQ-9 is a content question for the owner. The wizard never assumes an answer.

## 3. The upload harness

- Type by magic bytes, not file name. Refused: macros, legacy OLE, programs, SVG, zip bombs, encrypted
  or active-content PDFs, decompression-bomb images, the EICAR test string.
- Limits: 2 MB sheets, 5 MB documents, 40 million image pixels.
- Scanning is honest: "structural" checks always run; ClamAV runs when `ACOS_CLAMD_SOCKET` or
  `ACOS_CLAMD_HOST` is set. `ACOS_UPLOAD_SCAN=required` fails closed if it is unreachable.
- Encoding and delimiter detection, cell cleaning, header aliases with "did you mean" hints, example rows
  skipped.
- Preview before anything is written, with row errors; dry-run planning equals the apply.
- Re-upload is idempotent (unique on school, kind and file hash; rows already there are not added twice).
- Apply claims atomically and is safe to retry after a crash (claim goes stale after 10 minutes).
- Modes: all or nothing, or add the valid rows only. A "rows to fix" CSV downloads for the rest.
- Raw sheets are deleted on apply or remove, or after 14 days.

## 4. The reference ERP

Reviewed read-only by another thread, in `reference-erp/client-erp-reference-review.md` in the project files.
This wizard covers its setup side: school profile, classes, sections (free-text names such as TULIP work,
up to 20 characters), students, staff, fee heads per class, holidays and exam settings. Not covered here:
student profile fields (gender, father's name, parent mobile, status, DOB; there is no student profile
record yet), transport as a per-student fee flag, assign-fee-to-whole-class, previous-year dues and
year rollover, a one-click India/state holiday sync, and pre-primary classes.

## 5. Decisions and what was built after them (ONB-3 to ONB-6)

- **Students with no email** (ONB-3) get a login `<admission no>@students.<school>` and a random 8-character
  PIN, shown once at upload and stored only as a salted hash, with the same sign-in lockout as every
  account. Re-uploading the same file finds the same login and issues nothing. The principal can issue a new
  PIN (`POST /admin/students/{id}/reset-pin`), which ends the student's open sessions.
- **Student record** (ONB-4): admission number (unique per school), gender, birth date, father's and mother's
  names, parent mobile, status and a bus flag, one row per student, erased with the student. The students
  upload reads these columns (and the ERP's own headers: Adm No, Sex, Father, Mobile, Bus). A damaged value
  such as `#ERROR!` in the mobile column is dropped with a note and the row still loads; a duplicate
  admission number is an error. Re-uploading a corrected file updates the record.
- **Parent sign-in by phone** (ONB-5): `POST /auth/phone/request` and `/verify`. Off unless
  `ACOS_PHONE_OTP=on`. A six-digit code goes by MSG91 to a number a school holds (a parent account's own
  number, or the parent mobile of active students at exactly one school); a number nobody holds is sent
  nothing and the answer does not say. Rate limits per client, per number, per number per day; five tries;
  a code works once. The first sign-in makes the parent account and links every active student at that
  school with that number. A number shared by two accounts or two schools is refused. The DLT template is
  the school's (`communication.otp_template_id`) or the platform's `ACOS_SMS_OTP_TEMPLATE_ID`, with the
  variable named by `ACOS_SMS_OTP_VAR` (default `otp`); the authkey is `ACOS_SMS_AUTHKEY`.
- **Holidays** (ONB-6): one press adds the fixed-date national holidays in the year (26 Jan, 15 Aug, 2 Oct,
  25 Dec). Moving festivals and state lists are not guessed; they come from the Holidays upload.
- **ClamAV** is required by default when `ACOS_ENV=production`; `ACOS_UPLOAD_SCAN=structural` opts out. The
  sidecar is infrastructure (`deploy/`, owner). **Until it is deployed, production uploads are paused.**
- **SMS**: the shared MSG91 sender is the default; a school may add its own sender and DLT entity.
- **Classes and boards**: board is a choice; classes 1-12 are set up; non-CBSE boards start with no subjects.

## 6. Still open

- Owner: the ClamAV sidecar; MSG91 DLT approval of the shared sender, the notice template and an OTP template
  (then set `ACOS_SMS_OTP_TEMPLATE_ID` and `ACOS_PHONE_OTP=on`).
- Another thread (ERP rebuild) is building: transport fee heads, previous-year dues, assign-to-class, year
  rollover, staff and payroll, and pre-primary classes (LKG, UKG).
- QR login is built: a student's slip carries a QR that opens the sign-in page with the name and PIN filled in
  (kept after the `#`, so a server never sees it; the page then clears it from the address).
- Screens: Student records (`/school/students`, with PIN reset and slips), the mobile-code sign-in on the
  sign-in page (shown only when `ACOS_PHONE_OTP=on` and the gateway key is set), the national-holiday card on
  the calendar step.
- Hindi covers wizard chrome and section titles; field labels are English.
