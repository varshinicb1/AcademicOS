# Government pilot pack (PILOT-1)

What a state education department, SCERT or a district office is likely to ask for before a pilot, assembled from what
exists in this repository. Every claim points at the code or document that backs it, and what is not done is said.
This is **not** a certification, a legal opinion, or an offer: prices, terms and messages to any government are the
owner's (AGENTS.md section 2.4).

| They ask | Where it is | State |
|---|---|---|
| Where is the data held? | [data-residency.md](data-residency.md) | Written from the deploy scripts; the AI processor's location is unverified |
| Who can see what? | `PYTHONPATH=src python scripts/export_access_matrix.py --out access-matrix.md` | **Generated from code each time**, so it cannot be stale; not checked in |
| Is there an audit trail? | [audit-and-logs.md](audit-and-logs.md) | Built; external hash copy and 180-day Cloud Logging are open |
| Children's data and DPDP | `docs/compliance.md`, `docs/data-flows.md`, `GET /api/v1/privacy/inventory` | Consent, erasure, retention, request register, breach clock built; counsel review and a signed DPA are owner's |
| Breach handling | `docs/incident-response-runbook.md`, `/api/v1/privacy/breaches` | Runbook and clock built; dry run is owner's |
| Security review | `docs/security-review-2026-10.md` | An internal review. **No independent penetration test or ISO 27001 / SOC 2 audit exists** |
| Student IDs and census | `docs/udise-apaar-readiness.md` | Review and prep sheet; no live sync to UDISE+ or APAAR |
| Progress cards | `docs/holistic-progress-card.md` | Mechanism built; official competency list is not loaded |
| Verifiable documents | `docs/verifiable-documents.md` | Own verification; not DigiLocker yet |
| Offline use | `docs/apps.md` | Offline Android app exists; sign-offs queue on a phone and replay in one batch (MS-13) |
| Languages | `hindiCoverage` in `frontend/lib/presentation/workspace/strings.dart` | English and Hindi (Hindi partly machine-translated, awaiting a native reader) |

## What this pack cannot supply
- Independent assurance: a penetration test, ISO/IEC 27001, SOC 2. They need an outside body and money.
- A signed data processing agreement and counsel's review of `docs/dpa-template.md`.
- A government hosting arrangement. A state may require data in its own cloud; see data-residency.md.
- Any claim that AcademicOS is integrated with a government system. None is.
