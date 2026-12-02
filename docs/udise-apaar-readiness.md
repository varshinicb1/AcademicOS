# UDISE+ and APAAR readiness (UDISE-1)

What it is: a review of each active student's office record against what a UDISE+ census and an APAAR form
ask for, and one prep sheet the school's office reads beside the portal. Code: `operations/readiness.py`,
`readiness_routes.py`; tests: `tests/test_readiness.py`.

- `GET /api/v1/readiness` (principal): per class how many students are ready, per student what is missing.
- `GET /api/v1/readiness/export` (principal): CSV or Excel prep sheet. Audited, and logged as a read of student data.
- A student's `apaarId` (12 digits, format only) and `apaarStatus` (`not_started`, `consent_pending`, `applied`,
  `created`, `declined`) are saved on the existing profile route `PUT /api/v1/admin/students/{id}/profile`.

## What it does not do
- **No live sync.** No public API for UDISE+, SARAS or APAAR was found for school software. Nothing is submitted.
  Do not tell a school otherwise. If an API or partner route appears, it goes behind an interface like the others.
- **No Aadhaar number is stored.** APAAR creation uses Aadhaar on the government side; the school's record holds
  the resulting APAAR ID only. The portal says consent is voluntary; the product follows the family's choice
  (`declined`) and does not push.
- **No caste, religion, disability or bank fields.** UDISE+ asks for some; they are sensitive and whether this
  product should hold them is the owner's and counsel's decision (docs/compliance.md).
- The sheet's columns are AcademicOS's own, not the official upload layout.
- A 12-digit APAAR ID is checked for format, not for existence.
