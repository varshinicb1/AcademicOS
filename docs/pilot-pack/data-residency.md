# Data residency

Read from `deploy/gcp/bootstrap.sh`, `docs/gcp-deployment.md`, `docs/data-flows.md` and `docs/dpa-template.md` on
2026-12-02. This is a description of the build, not a promise: check the live project's settings before quoting it.

## Where it is stored
- **Region `asia-south1` (Mumbai)** is the default for Cloud Run, Cloud SQL (Postgres), Artifact Registry and the
  Cloud Storage buckets (`--location="$REGION"` in the bootstrap script). Student records, marks, consent, the audit log
  and uploaded scans live there.
- Two relational stores are SQLite files saved to the media bucket as whole-file snapshots, in the same region, until
  they move to Cloud SQL (R-A1).
- **Backups** (`pg_dump` exports) go to a second bucket in the same region.

## What leaves India or the school's project
- **Firebase Hosting** serves the web app's static files from a global CDN. Those files contain no student data; the app
  fetches data from the API in Mumbai.
- **AI providers.** Student work goes to an outside AI service only where a key is set: Sarvam AI (`api.sarvam.ai`) for
  reading handwriting and marking. **Where Sarvam processes the data is not verified here.** Ask Sarvam in writing,
  and have it in the DPA's sub-processor list, before a government pilot sends it any child's work. With no key set,
  nothing is sent.
- **Messaging.** MSG91 (SMS), the WhatsApp Business Platform and Firebase Cloud Messaging receive a recipient's number
  or device token and a short notice, only when their keys are set. Their locations are not verified here.
- Email goes through the school's configured SMTP relay or Composio.

## If a state requires its own hosting
The product is a container, a Postgres database and a bucket, with the cloud pieces behind small interfaces. Moving it
inside a state data centre or another cloud means: a Postgres, an object store, a container runtime, and replacing the
GCS and Cloud SQL adapters (`storage/blobs.py`, `storage/pg_sqlite.py`). It has not been done or estimated. It is a
project, not a switch.

## Open
- Confirm the live project's regions with `gcloud` (the owner), not from these scripts.
- Sarvam's and MSG91's processing locations, in writing.
