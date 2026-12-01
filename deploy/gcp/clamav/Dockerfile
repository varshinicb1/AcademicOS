# ClamAV sidecar for the AcademicOS Cloud Run service (ONB-3, docs/clamav-sidecar.md).
#
# The app sends every upload to clamd over the instance's own network (127.0.0.1:3310, the
# INSTREAM protocol in operations/upload_harness.py). Cloud Run runs this container beside the
# app in the same instance, so no port is exposed to the internet.
#
# The official image starts clamd and freshclam. Signatures baked in at build are the floor;
# freshclam (running while the instance lives, hence --no-cpu-throttling in the deploy) refreshes
# them, and every deploy rebuilds the image with fresh ones. Pin the tag; bump it on purpose.
FROM clamav/clamav:1.4.2
