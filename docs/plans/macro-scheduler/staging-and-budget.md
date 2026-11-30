# Staging environment and budget alert: plan for the owner

Both touch `deploy/`, `.github/workflows/` or billing, which AGENTS.md 2.4 leaves to the owner. This
page is the plan and the exact steps. Nothing here has been done yet.

## Budget alert (do this first; one command)

`deploy/gcp/bootstrap.sh` creates the alert when it is given the billing account. It is safe to run
again: it skips what exists (`budget 'AcademicOS monthly' already exists`). In Cloud Shell:

```bash
gcloud config set project vidyuthlabs-514315
export CLOUDSDK_CORE_DISABLE_PROMPTS=1
gcloud billing projects describe vidyuthlabs-514315 --format='value(billingAccountName)'   # the account id
PROJECT_ID=vidyuthlabs-514315 BILLING_ACCOUNT=<that id, without "billingAccounts/"> BUDGET_AMOUNT=100 \
  bash deploy/gcp/bootstrap.sh
```

`BUDGET_AMOUNT` is in the billing currency; `infrastructure.md` estimates 90-110 USD a month for one
school, so choose what the owner is willing to see before being warned. **A budget alert warns by
email; it does not stop spending.** Cap the risk with the resource limits below.

## Staging: what it should be

Production data must never be in staging, and staging must not add a second always-on bill.

| Piece | Production | Staging | Added monthly cost (estimated) |
|-------|------------|---------|--------------------------------|
| Cloud Run | `academicos-backend`, 1 instance always on | `academicos-backend-staging`, `--min-instances=0 --max-instances=1` | about 0 when idle; cents when used |
| Postgres | database `academicos` | a second database `academicos_staging` on the **same** instance, its own user and password secret | 0 (the instance is shared; staging load is tiny) |
| Bucket | `...-academicos-media` | `...-academicos-media-staging`, private | under 1 |
| Web | Firebase Hosting live channel | a Firebase Hosting **preview channel** (`staging`, expires and is renewed) | 0 |
| Data | the school's | synthetic school only (`tests/` fixtures; the demo script) | 0 |

The one thing that would raise the bill materially is a second Cloud SQL instance (about 50-60 USD).
It is not needed for a pilot, so it is **not** proposed. If the owner wants hard isolation from
production later, that is a separate approval.

Staging runs with `ACOS_ENV=production` rules off only where a demo account is needed, and never with
production secrets: its own `principal-bootstrap-key-staging` and `postgres-password-staging`.

## The workflow change (owner decision; not made here)

`.github/workflows/deploy-gcp.yml` today deploys on a push to `master`. Staging needs:

1. A job `staging` before `backend`, run for pull requests labelled `deploy-staging`: it builds the same
   image, deploys `academicos-backend-staging` with `ACOS_POSTGRES_DB=academicos_staging` and the
   staging secrets, and runs the post-deploy smoke test against it.
2. The production job needs the staging job's smoke test to have passed for the same commit when the
   change touches `deploy/`, `Dockerfile` or a store schema.
3. A post-deploy smoke test script (`deploy/smoke.sh`): `/health` reports the commit, a protected route
   answers 401, the public pages load. It is read-only and signs in nowhere (AGENTS.md 2.2).

## Resource limits that cap the risk

Set on the Cloud Run service (already in the workflow: `--max-instances=1`); add on the others:

- Cloud Run: concurrency, memory and timeout stay as the workflow sets them; staging `--max-instances=1`.
- Cloud Scheduler: the one job, every 5 minutes.
- Cloud Build: image builds only from `master` and labelled pull requests.
- Artifact Registry: a clean-up policy keeping the last 10 image tags.

## Rollback

Production: `gcloud run services update-traffic academicos-backend --region=asia-south1 --to-revisions=<previous>=100`
(each deploy is a revision; list them with `gcloud run revisions list`). Web: Firebase Hosting keeps
releases; roll back from the console's Hosting page. Database: point-in-time recovery is on
(`SQL_PITR=1`, the default in `bootstrap.sh`); the restore steps are in `docs/incident-response-runbook.md`.
