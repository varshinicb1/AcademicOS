# Audit log and logs

Source: `src/academicos/assessment/audit_log.py`, `docs/compliance.md`, `src/academicos/operations/retention.py`.

## The application audit log
- **Append-only by construction.** The database refuses UPDATE and DELETE (triggers locally, privileges and a trigger on
  Cloud SQL); an append is an insert and a repeated id raises; entries are **hash-chained** (`seq`, `prev_hash`,
  `entry_hash`), and `verify_chain()` finds the first entry that does not fit.
- **What is recorded:** every administrative action with the actor and the school, consent changes, erasures, exports of
  student data, fee and payroll changes, document issues and revocations, privacy requests and breach steps, and
  **reads of student data by someone other than the student** (`record_pii_read`). Entries carry ids, never a name or
  email where avoidable.
- **Retention:** the app deletes nothing from it. CERT-In requires ICT logs be kept at least 180 days.

## What the chain does not do
- It proves nothing was changed or removed; it does not prove who appended an entry. The INSERT privilege is what stops that.
- It cannot see the newest entries being removed. An external copy of the latest `entry_hash` would close that; it is **not built**.

## Request logs
- Request and refusal (401/403) logs go to Cloud Logging, whose default keeps **30 days**. Raising it to at least 180 days is
  an infrastructure change and the owner's. Until then the 180-day expectation is met by the application audit log, not by
  request logs.
