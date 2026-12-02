# ClamAV sidecar (ONB-3)

Every file a school uploads is scanned by ClamAV before it is read. In production this is
**required** (`ACOS_UPLOAD_SCAN=required` is the default under `ACOS_ENV=production`): if the
scanner is missing or does not answer, the upload is refused with "uploads are paused", never
accepted unscanned. See `operations/upload_harness.py`.

## How it is deployed
- `deploy/gcp/clamav/Dockerfile` pins the official `clamav/clamav` image. `deploy/gcp/cloudbuild.yaml`
  builds it on every deploy into the same Artifact Registry repo as the backend (`<repo>/clamav`).
- `deploy-gcp.yml` renders the service as a manifest (`deploy/gcp/render_service.py`) and applies it with
  `gcloud run services replace`: one Cloud Run service, two containers in one instance, `backend` (the app,
  the only one with a port) and `clamav`. They share a loopback network, so the app uses
  `ACOS_CLAMD_HOST=127.0.0.1`, `ACOS_CLAMD_PORT=3310`. Nothing is exposed to the internet.
  A manifest, not `gcloud run deploy --container` flags, because the live service began as one container
  with no name: the flags kept it and added ours, and Cloud Run refused two containers with ports.
- Both containers start together. clamd takes a minute or two to load signatures; until it answers,
  the app refuses uploads with "uploads are paused" (it never accepts them unscanned). There is no
  startup probe or start-order dependency; they can be added to the manifest if the first minutes' refusals matter.
- The sidecar has 1 vCPU and 3 GiB (clamd keeps about 1.5 GiB of signatures in memory).
  The instance now needs 2 vCPU and 4 GiB. `--no-cpu-throttling` keeps CPU between requests, which
  costs more than request-only billing; `min-instances=1` already keeps one instance running.

## How signatures update
1. Each deploy rebuilds the sidecar image with `--pull`, so it starts with the current database.
2. While an instance runs, the image's `freshclam` daemon downloads updates several times a day.
   This needs outbound HTTPS to `database.clamav.net`; if the environment's network policy blocks it,
   signatures only refresh on deploy. Check the sidecar logs (`freshclam`) after the first deploy.
3. If an instance runs for weeks without a deploy, freshclam is what keeps it current. An alert on
   freshclam errors in Cloud Logging is the owner's to add.

## Checks
- `tests/test_deploy_gcp_workflow.py` asserts the workflow wires the sidecar, loopback host, the
  startup dependency, and does not set `ACOS_UPLOAD_SCAN` to anything but required.
- tests/test_onboarding.py covers the clamd protocol, "FOUND", and fail-closed behaviour.
- Not verified without a deploy: that Cloud Run accepts the container flags, that clamd comes up in
  the probe window, and that freshclam can reach its mirror. Verify on the first deploy by
  `/health` and by one upload through the onboarding wizard on a throwaway school (signed-in flows are
  not checked on the live site; use a local run with `ACOS_CLAMD_HOST` pointed at a local clamd).
