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
| 4 | Nursery to UKG, classes 11-12 | n/a | not supported by setup; 11-12 can be added by the sections upload, with no syllabus | | partial |
| 5 | Assessment style, grading scale, pass mark, report-card cycle | Principal | Wizard "Exams and grading" | `onboarding_answers` | built; custom schemes are flagged for our team |
| 6 | Teaching-period rules (OQ-1..OQ-8, OQ-10) | School | Linked to the Planning settings screen | `CurriculumStore` | built (screen), answers owed by the school |
| 7 | Sections, teachers, subjects, subject allocations, students, parents/guardians, rooms | School office | CSV or Excel upload per kind | `OperationsStore`, `CurriculumStore`, users | built; students need an email (see 5) |
| 8 | Holidays, academic calendar (OQ-11) | School | Holiday upload, or the calendar import screen | `CurriculumStore` | built |
| 9 | Fee heads, fee circular, offline payment modes, receipt prefix | School | Fee-heads upload, PDF/image, wizard | `onboarding_answers`, `OperationsStore` | built; no online payments until a gateway is chosen |
| 10 | SMS to parents, sender name, DLT entity, language, quiet hours | Principal, then operator | Wizard; the operator registers the sender with MSG91 | `onboarding_answers` | built; gateway keys are never collected |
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

## 4. The reference ERP (shafididdi.blogspot.com)

Not done. The page is a blog shell; its "Admin Login" opens a separate Apps Script application that needs
the demo login. That login has not been used and the ERP was not browsed. Coverage was judged from the
public page only: school profile, classes, students, teachers, fees, attendance, timetable, exams and
notices are all in AcademicOS. Transport, library, hostel and payroll are not, and are not in
REQUIREMENTS v3.

## 5. Needs the owner

- Students in classes 1-5 often have no email; the account model for them is undecided.
- Run ClamAV in production and set `ACOS_UPLOAD_SCAN=required`?
- MSG91 DLT sender and entity registration per school.
- Product copy and the syllabus seed are CBSE only; other boards start with no subjects.
- Hindi covers wizard chrome and section titles; field labels are English.
