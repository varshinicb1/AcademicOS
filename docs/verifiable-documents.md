# Verifiable documents (DOC-1), DigiLocker-ready but not DigiLocker

Code: `operations/documents.py`, `documents_routes.py`, `document_issuer.py`; tests: `tests/test_documents.py`.

- A principal issues a **bonafide certificate** or an **attested report card** for a student. It gets a number (one
  sequence per school and kind), a code like `K7QM-2XVD-9HTR`, and a record of exactly what it stated with its SHA-256.
- `GET /api/v1/verify/{code}` is public and rate limited. It answers the school, the kind, the number, the date,
  the student's short name ("Asha K.") and whether it was revoked. Nothing else. An unknown code is an ordinary
  "unknown".
- The printable PDF carries the code and a QR of it. A principal can revoke with a reason; the first revocation stands.
- Erasing a student deletes their documents; their codes then answer "unknown".

## Pending, and why
- **DigiLocker.** The issuer programme needs the owner to be onboarded as a partner and a signed document in its
  specification's format. Whether a private software company qualifies is unconfirmed. `document_issuer.py` is the
  seam (`DocumentIssuer`, default `NullIssuer`); nothing is pushed and each record says so (`pushedTo: ""`).
- **Digital signature.** The PDF is not digitally signed. A verified signature needs a certificate the school or
  VidyuthLabs holds; the verification code is the check until then.
- **Transfer certificate.** Not issued: it is a prescribed form and its current fields and wording have not been
  checked. Add it once someone reads the board's current format.
- Screens to issue and download, and a public verify page, are not built (backend only).
