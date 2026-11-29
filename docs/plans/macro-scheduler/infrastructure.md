# Macro-scheduler and portals: infrastructure and cost notes

## What this work adds to the running system

The macro-scheduler and the portals add **no new service, bucket, database or secret**. Everything runs
inside the existing backend and web console:

| Piece | Where it lives | Storage |
|-------|----------------|---------|
| Planning settings, versions | `curriculum/macro_plan_store.py` | `CurriculumStore` (SQLite snapshot to GCS) |
| Subtopic sign-off, syllabus locks | `curriculum/syllabus_progress.py` | `CurriculumStore` |
| Chapter-complete and scope-published notices | `operations/notifications.py` | `OperationsStore` |
| Audit of every save, lock and unlock | `assessment/audit_log.py` | Cloud SQL Postgres |
| Screens | `frontend/lib/presentation/workspace/` | Firebase Hosting (static) |

Because the new tables are in `CurriculumStore`, they inherit its single-instance limit. Cloud Run stays at
`--max-instances=1` until R-A1 (developer handover §7) moves that store to Cloud SQL. The new writes are
already safe for two instances:
- Sign-off claims its `opId` with `ON CONFLICT DO NOTHING` and checks the row's version.
- Lock, edit and unlock are single conditional updates (`... WHERE id=? AND status=?`). Of two at once,
  only one changes the row.

## The deployment shape (from `deploy/gcp/bootstrap.sh` and `.github/workflows/deploy-gcp.yml`)

- Region `asia-south1` (Mumbai).
- Cloud Run backend: 1 vCPU, 1 GiB, `--min-instances=1 --max-instances=1`. It is always warm, so the 5-minute
  automations job and the first morning request do not wait for a cold start.
- Cloud SQL Postgres 16, Enterprise edition, tier `db-custom-1-3840` (1 dedicated vCPU, 3.75 GB), 10 GB
  storage.
- GCS: the media bucket (uploads, scans, snapshots) and a CI scratch bucket.
- Firebase Hosting for the web console.
- Cloud Scheduler `acos-automations`, every 5 minutes.
- Artifact Registry for backend images; Cloud Build builds them.
- Deploys are keyless: GitHub Actions signs in through Workload Identity Federation.

## Cost (estimated, not measured)

These are **estimates** from list prices for one school. Nothing has been billed for this setup yet
because the new Google Cloud project is not created. Replace them with the first month's billing report.

| Item | Estimated monthly cost (USD) | Why |
|------|------------------------------|-----|
| Cloud SQL `db-custom-1-3840` + 10 GB | about 50-60 | The largest fixed cost: a dedicated core billed every hour |
| Cloud Run, 1 always-on instance | about 35-45 | `min-instances=1` keeps 1 vCPU / 1 GiB warm all month |
| GCS, Artifact Registry, Cloud Build, Scheduler | under 5 | Small for one school; old image tags add up if never pruned |
| Firebase Hosting | 0 at this traffic | Within the free tier |
| **Total, one school** | **about 90-110** | |

Ways to lower it, each a deploy change for the owner to decide (AGENTS.md 2.4):

- Cloud Run instances only during school hours (`docs/gcp-deployment.md` notes about $35 a month for a
  school-hours minimum instance). Automations then wake the service, at the cost of a cold start.
- A shared-core Cloud SQL tier. It is cheaper, but `bootstrap.sh` notes that point-in-time recovery may not
  be offered on shared-core tiers.
- An Artifact Registry clean-up policy for old image tags.

`docs/gcp-deployment.md` §7 has the wider ranges, from a lean setup to ten schools.

**Set a budget alert on the new billing account on day one.** The old project's deploys stopped because its
billing account was closed (`The billing account for the owning project is disabled in state closed`, CI
run 46253527213 on 2026-11-29).

## Moving to the new Google account ("start fresh")

1. In Cloud Shell of the new project, run `PROJECT_ID=<new-project> bash deploy/gcp/bootstrap.sh`. It
   enables the APIs, creates the service accounts, the WIF pool, Cloud SQL, the buckets and the placeholder
   secrets, then prints the `gh variable set` lines.
2. Set those GitHub Actions variables on the repository. Add `FRESH_INSTALL=1` for the first deploy only;
   it lets the deploy start with no curriculum history.
3. In Secret Manager, set `principal-bootstrap-key` and `acos-cfg-cron-key`. `deploy/gcp/scheduler-setup.html`
   has the commands, but they say `--project vidyuthlabs`, so replace that with the new project id.
4. Merge any PR, or re-run the latest `master` workflow. CI tests, builds, deploys, and checks `/health`
   reports the commit.
5. Remove `FRESH_INSTALL` after the first successful deploy.
6. Register the school through an invite link. Never copy data from the old project: the owner chose to
   start fresh.
