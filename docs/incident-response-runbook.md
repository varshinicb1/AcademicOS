# Incident Response Runbook — AcademicOS

**Status: a runbook to follow, not a statement of readiness.** This document does
**not** mean an incident response team, a 24/7 on-call roster, or CERT-In
registration currently exists. It exists so that when a real incident happens,
the 6-hour clock doesn't get eaten by people deciding who's in charge.

**Current state (30 August 2026): one real person, all three roles, no backup.**
The roles below are filled with a real, confirmed contact — not a placeholder —
but a single person holding every role is itself a documented risk (see
`AcademicOS_ISO27001_SOC2_Readiness_Kit.docx`'s risk register: "single point of
technical failure"). If this person is unreachable when an incident happens, the
6-hour clock still runs. Recruit a real backup for at least the Incident
Commander and CERT-In notifier roles before this stops being acceptable.

## The binding deadline (why this document has a clock)

Under the **CERT-In 2022 Directions** (issued under Section 70B of the IT Act
2000), any of the following must be reported to CERT-In **within 6 hours of the
moment someone on the team notices it** — the clock starts on *awareness*, not
on finishing an investigation:

- data breach
- data leak
- unauthorized access to IT systems
- identity theft
- phishing targeting the app or its users

For AcademicOS, every incident is also a DPDP Act 2023 child-data incident: all
data subjects are minors, so the downstream notification duties (Data Protection
Board, affected schools/parents) apply too — see "Downstream obligations" below.

**Working rule: if it touches a real student's data, or a credential that could
reach it, treat it as reportable until triage says otherwise.**

## Roles (fill in before use — small team, so a person can hold more than one)

| Role | Person | Backup | Phone | Email |
|------|--------|--------|-------|-------|
| Incident Commander (IC) — owns the clock, declares severity, coordinates, stops the 6-hour deadline from being missed | Varshini CB | *none yet — single point of failure* | +91 72594 26670 | varshinicb@predictera.com |
| CERT-In notifier — the *single* person with authority to send the 6-hour notification (and the DPB breach notice) | Varshini CB | *none yet — single point of failure* | +91 72594 26670 | varshinicb@predictera.com |
| Technical lead — runs containment, rotates credentials, preserves evidence | Varshini CB | *none yet — single point of failure* | +91 72594 26670 | varshinicb@predictera.com |

One person per role on a small team is fine; what is not fine is an incident
starting with the role unfilled. All three roles are currently the same person
by necessity, not by design — the moment a second person joins, split at least
the IC and Technical lead roles so containment work and incident-command
decisions aren't fighting for the same attention during a real event. Keep a
copy of this page somewhere reachable at 2am (a pinned channel, an agreed group
chat) — right now that also means: don't let this be the only device with
`varshinicb@predictera.com` logged in.

## Detection sources (real mechanisms that already exist in this repo)

Do not wait for an alert system that doesn't exist yet. Detection starts with
the logging this codebase already produces:

1. **`src/academicos/assessment/audit_log.py`** — the `AuditLog` class. An
   append-only log (nothing in application code ever UPDATEs or DELETEs a row)
   that records **every grading write and every paper export** with
   `timestamp`, `action`, `assessment_id`, `student_id`, `actor`, and `details`
   (export records also carry the unique `watermarkId`). Persisted to local
   SQLite by default, or Supabase-backed when configured. This is the primary
   place to answer "what was written, by whom, when?" and to export evidence.
   The offline build has the same pattern via `LocalStore.appendAuditLog`
   (`frontend/lib/core/local_engine/local_store.dart`).
2. **GCP release (live): Cloud SQL `audit_log`, Cloud Logging and Cloud
   Run.** The audit log is the Cloud SQL `audit_log` table (append-only,
   hash-chained; `AuditLog.verify_chain()` reports the first entry that does
   not fit). Every 401 and 403 is logged with route, caller and client
   address, and goes to Cloud Logging with the request log. The daily
   `retention_purge` audit entries show what the retention job deleted
   (`operations/retention.py`).
3. **Render / hosting logs** (the Render release only) — the backend runs on Render. Note: Render's free
   tier **wipes local disk on every restart**, which is why every durable store
   (including the audit log) has a Supabase-when-configured path. If a
   production deployment is not Supabase-backed, the local-SQLite audit log
   lives on ephemeral disk — that is itself a gap against the 6-month retention
   rule and a reason to treat an un-Supabase deployment as risky.
4. **Supabase auth logs** (the Render release only) — sign-in events, new devices, privilege changes.
   Anomalies here (a school admin account logging in from an unexpected
   location/IP) are a detection trigger on their own.
5. **Errors, grouped (NFR-7, `src/academicos/api/error_tracking.py`)** — every
   exception the backend did not answer, and every error the web or phone app
   caught (`POST /api/v1/client-errors`), is written to the log as a Cloud Error
   Reporting event. On the GCP release, **Error Reporting** (Cloud Console) groups
   them by fingerprint with first/last seen and counts per release; turn on its
   notifications for a new group, which is the alert. The caller of a failed
   request sees an `errorRef`: search Error Reporting or the log for it. The
   running instance's groups are also at `GET /api/v1/ops/errors` with header
   `X-Ops-Key` (set `ACOS_OPS_KEY`; the route answers 404 without it), and
   `/health/errors` gives the counts. Messages are scrubbed of emails and long
   numbers; no request body, query string or user id is kept.
6. **Credential-exposure signals** — API keys appearing in logs, commit
   history, or a public repo; unexpected bursts of billable Sarvam API calls.
   Known pre-existing exposure to remediate: `config/config.toml` ships a live
   API key in plaintext (`llm_api_key`). This is a real, known risk to close,
   not hypothetical — treat any leak of that file as an incident.

## Severity classification (do this inside the first 30 minutes)

| Severity | Definition | Example | CERT-In report? |
|----------|-----------|---------|-----------------|
| **S1 — Critical** | Real student PII, answer images, or awarded marks known or reasonably believed to be exposed/leaked/altered | Answer-sheet images or a scan session left an S3/R2 bucket public; an API key with access to Supabase is in a public repo | Yes — report at T+6hr |
| **S2 — High** | Unauthorized access to systems, or identity-theft/phishing targeting users, even if no data is yet confirmed taken | A school admin account is compromised; a phishing page impersonates the app | Yes — report at T+6hr |
| **S3 — Medium** | Credential or configuration exposure with *no* evidence it reached student data | `config/config.toml` with the plaintext key is leaked internally, not publicly | Investigate; likely yes (unauthorized access/leak category) — report if any doubt |
| **S4 — Low** | Incident with no PII and no credential exposure | A grading bug produces wrong marks (goes to evaluation-precision review, not CERT-In) | No |

When in doubt between severities, classify up. The 6-hour duty is triggered by
*noticing* the event; "unclear" is not a reason to hold the clock.

## The checklist against the 6-hour CERT-In clock

Every step below is time-boxed. If a step slips, the 6-hour notification
deadline does **not** wait — the notifier files the report at T+6hr with
whatever is known, and appends the rest later.

### T+0 — Detection
- [ ] Anyone on the team becomes aware → **immediately** tell the Incident
      Commander. Recording awareness with a timestamp is the single most
      important action in this runbook — the CERT-In clock is 6 hours from
      *this* moment.
- [ ] IC starts a running incident log (plain text file or pinned channel
      message) with: time of awareness, who reported, what was seen, severity
      guess. Everything else in this runbook appends to it.
- [ ] IC pages/contacts the Technical lead and the CERT-In notifier. (Target:
      notified within 15 minutes of awareness.)

### T+30min — Triage and severity classification
- [ ] Technical lead checks the real detection sources: `AuditLog`
      `for_assessment()` / SQLite queries, Render logs, Supabase auth logs.
- [ ] Team confirms severity per the table above and writes one line in the
      incident log: severity, what data class is involved (PII / answer images /
      marks / credentials / none), and whether the 6-hour clock is running.
- [ ] IC declares: **"CERT-In report required"** or **"no report — S4,
      evaluation-precision issue"** — and records it. If required, the T+6hr
      filing is now on the notifier's calendar.

### T+1hr — Containment (assume the worst while you work)
- [ ] **Rotate credentials** that could reach student data, in this order:
      1. `SARVAM_API_KEY` (used by `vision.py`, `llm_evaluate.py`,
         `llm/sarvam.py`) — rotate at the Sarvam dashboard; the old key is dead
         immediately.
      2. Supabase keys (`SUPABASE_KNOWLEDGE_URL` / `SUPABASE_KNOWLEDGE_ANON_KEY`,
         and any service-role key if exposed) — rotate in the Supabase project,
         revoke the exposed key, then update env on Render.
      3. Any exposed Render or hosting secrets, and the plaintext `llm_api_key`
         in `config/config.toml` — rotate and **remove the key from the
         committed file** (move to an env var / secret store). Do not commit the
         rotated value.
- [ ] **Stop the bleeding**: if a credential is believed publicly exposed,
      revoke it first, then investigate. If an asset (bucket, endpoint) is
      believed public, restrict it now.
- [ ] Record every action taken (key rotated at HH:MM, etc.) in the incident log.

### T+2hr — Evidence preservation (do not wait for the investigation to finish)
- [ ] Export the relevant `audit_log` rows for the affected assessment(s) /
      time window to a read-only file. Local SQLite file lives at
      `<data_root>/audit/audit_log.sqlite`; on the GCP release (and in
      Supabase) the rows are the `audit_log` table, read with a read-only
      database user. Example (SQLite):
      ```sql
      .open <data_root>/audit/audit_log.sqlite
      .headers on
      .mode csv
      SELECT * FROM audit_log
      WHERE timestamp >= '<incident_start>'
        AND (assessment_id IN (...affected ids...) OR action LIKE '%export%');
      ```
- [ ] Export the same rows from the Dart offline log if the incident is
      client-side (`LocalStore.auditLog(assessmentId: ...)`).
- [ ] Preserve the Supabase auth log window and the relevant Render log window.
- [ ] Hash the exported evidence files (e.g. `Get-FileHash`/`sha256sum`) and
      record the hashes in the incident log — tamper-evident copies for the
      post-incident review and any regulator.
- [ ] The audit log is append-only by design; do not "clean up" rows during an
      incident.

### T+6hr — CERT-In notification deadline (the notifier files this, no exceptions)
- [ ] Notifier submits the report via the real channels:
      - Email: **incident@cert-in.org.in**
      - Portal: **https://www.cert-in.org.in/**
      - Helpline: **1800-11-4949**
- [ ] Include (even if partial — complete in a follow-up): who is reporting
      (Varshini CB, varshinicb@predictera.com, +91 72594 26670, acting on
      behalf of AcademicOS), what happened,
      when noticed, systems/data affected, severity, steps already taken, and a
      timeline. Being incomplete is acceptable; being late is not.
- [ ] Record the submission (time, reference/ack number) in the incident log.
- [ ] **Do not overstate readiness** in the filing: AcademicOS is not a
      registered/notified entity with a standing IR team unless that is actually
      true on the day; file as the operating party under the Directions.

## Downstream obligations (after the T+6hr filing)

The deadlines below come from the DPDP Rules, 2025 as published (Rule 7).
**They need counsel to confirm** for AcademicOS's role: under the DPA the
school is the Data Fiduciary and AcademicOS its processor, so the duty to
notify the Board and the parents is the school's, and AcademicOS's duty is to
tell the school at once and supply what the notice needs.

- [ ] **The school, at once** (DPA §8.1). Tell the school's named
      data-protection contact as soon as the IC declares a reportable
      incident, in the same hour as the CERT-In filing if not before. Give:
      what happened, when it was noticed, the categories of data (see
      `docs/data-flows.md`), the number of students affected as far as known,
      what has been contained, and who to call. Record the time.
- [ ] **The Data Protection Board, without delay**: a first intimation of
      the breach (nature, extent, timing, location, likely impact). The school
      files it, or AcademicOS files it for the school if the school asks in
      writing. Record who filed and when.
- [ ] **The Data Protection Board, within 72 hours of awareness**: the
      detailed report (facts and circumstances, cause, what was done to
      mitigate, findings on who caused it, remedial measures, and what the
      affected people were told). Same filer as above. The Rules let the
      Board allow longer on request; ask in writing, never assume.
- [ ] **Each affected parent or guardian, without delay**: every data
      subject is a minor, so the notice goes to the guardian. The school sends
      it; AcademicOS drafts the facts. It says what happened, what it means
      for them, what has been done, what they can do, and who to contact.
- [ ] Record every notice (time, channel, reference) in the incident log.
- **6-month minimum ICT log retention.** CERT-In requires logs be kept for
  at least 180 days. On the GCP release the application's audit log is the
  Cloud SQL `audit_log` table, which nothing in the app deletes at any age
  (`operations/retention.py` has no rule over it;
  `tests/test_retention.py::test_the_audit_log_is_kept_at_every_age`).
  **Gap, owner to act:** request and refusal logs (every 401/403 is logged)
  go to Cloud Logging, whose default bucket keeps 30 days unless its
  retention is raised. Raising it is an infrastructure change for the owner.
  The DPDP Rules, 2025 as published may ask for one year of logs; **needs
  counsel.** Keep the exported incident evidence at least as long.

## Post-incident review (run within 5 working days, however small the incident)

Fill this out and file it in the incident log. The point is the control gap, not
the blame.

- **Timeline**: noticed → contained → notified → closed (reconstruct from the
  incident log).
- **Root cause**: what actually happened, in one or two sentences.
- **What the audit log showed**: which `audit_log` rows (or their absence)
  told the story — e.g. "the grading write at 14:03 had `actor=null`" or "an
  export row carries `watermarkId exp_…` that matches the leaked copy."
- **What control gap allowed it**: name the missing control explicitly (e.g.
  "plaintext key committed in `config/config.toml`", "no Supabase-backed audit
  trail in production", "no MFA on the school-admin login").
- **Follow-up action items**: concrete, owned, dated items — e.g. remove the
  key from `config/config.toml` and move to env/secrets; enable Supabase-backed
  `AuditLog` in production; add a runbook drill; review the incident-response
  roster. Track them to done, not just to "discussed."
- **Runbook improvement**: anything this incident proved the runbook got wrong
  (unreachable phone numbers, a role that wasn't filled) gets fixed in this
  file.

## Backups and restore (R-A2, NFR-4)

What protects the data, and how to prove it restores.

| Data | Where | Protection | Set up by |
|---|---|---|---|
| JSONB stores (users, sessions, audit log, consents, papers, marking, learner models) and, after the R-A1 cutover, the curriculum and operations stores | Cloud SQL `academicos-pg` | Daily automated backups at 19:00 UTC, point-in-time recovery (`--enable-point-in-time-recovery`) | `deploy/gcp/bootstrap.sh` |
| Curriculum and operations stores before the cutover | SQLite snapshots in the media bucket (`curriculum-snapshots/`, `operations-snapshots/`) | Only the object versioning below. Each save overwrites the snapshot, so without versioning a bad save cannot be undone | Owner, step 2 below |
| Uploads, scans, API keys | GCS media bucket | Object versioning, below | Owner, step 2 below |

**Owner steps, once billing is active.** These are changes to production infrastructure, so only the
owner runs them:

1. Check what is on now (creates nothing):
   `PROJECT_ID=vidyuthlabs bash scripts/restore_drill.sh --check`
2. If it reports media versioning off, turn it on and keep 30 days of old versions:

   ```bash
   gcloud storage buckets update gs://vidyuthlabs-academicos-media --versioning
   cat > /tmp/lifecycle.json <<'JSON'
   {"rule": [{"action": {"type": "Delete"},
              "condition": {"daysSinceNoncurrentTime": 30, "isLive": false}}]}
   JSON
   gcloud storage buckets update gs://vidyuthlabs-academicos-media --lifecycle-file=/tmp/lifecycle.json
   ```

   The same two settings belong in `deploy/gcp/bootstrap.sh` so a rebuilt project gets them; that is a
   deploy-file change for the owner to approve.
3. Run the drill: `PROJECT_ID=vidyuthlabs bash scripts/restore_drill.sh`. It clones `academicos-pg` to a
   scratch instance at a point ten minutes ago, times it, prints the query for row counts, and deletes the
   scratch instance when you say so. `MODE=backup` restores the latest automated backup instead.
4. Paste the line it prints into the log below. Repeat after the R-A1 cutover and then every quarter.

**Restoring for real.** Restore into a new instance first (step 3 with the point in time just before the
incident), check it, then point the service at it (`ACOS_POSTGRES_HOST`) or copy the affected rows back.
Never restore over `academicos-pg` in place: that discards everything written since the point. For a bad
snapshot, list versions with `gcloud storage ls -a gs://vidyuthlabs-academicos-media/curriculum-snapshots/`
and copy the good generation over the live object while the service is stopped.

### Restore drill log

| Date | Mode | Instance | Time to restore | Row counts | Media versioning |
|---|---|---|---|---|---|
| Not yet run | | | | | |

## Before this runbook is used for real

- [x] All `[NAME]` / `[PHONE]` brackets filled with people who have confirmed
      the role. (Done 30 Aug 2026 — one person, all three roles; recruit a
      real backup before treating this as durable.)
- [ ] The notifier has access to incident@cert-in.org.in from their mail client
      and has read https://www.cert-in.org.in/ once.
- [ ] A dry run of the T+0 → T+30min → T+1hr steps done at least once on a
      harmless simulated event (e.g. "a teammate finds an old key in a public
      gist").
- [ ] The plaintext `llm_api_key` in `config/config.toml` is rotated and moved
      to an env var / secret store.
- [ ] Production audit log confirmed Supabase-backed (durable past a Render
      restart).