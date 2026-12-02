#!/usr/bin/env python3
"""Render the Cloud Run service (app + ClamAV sidecar) as a Knative service manifest.

Why a manifest and not `gcloud run deploy --container ...` flags: the live service was first deployed
with ONE container that has no name. The flag-based deploy keeps it and adds ours beside it, and Cloud
Run refuses a template with two containers that have ports ("exactly one container with an exposed
port"); it cannot be removed by name because it has none. `gcloud run services replace` takes the
whole template, so the result is exactly the containers written here (docs/clamav-sidecar.md).

Inputs are environment variables so the workflow's existing shell stays the single source of the
settings: SERVICE, SQL_CONNECTION, RUNTIME_SA, APP_IMAGE, CLAM_IMAGE,
SECRETS ("ENV=secret-id:version,..."), ENV_VARS ("A=1@B=2", '@'-separated because values hold commas).
Prints JSON, which is valid YAML, so no YAML library is needed on the runner.
"""
from __future__ import annotations

import json
import os
import sys


def parse_secrets(spec: str) -> list[dict]:
    out = []
    for item in filter(None, (s.strip() for s in spec.split(","))):
        env_name, _, ref = item.partition("=")
        secret, _, version = ref.partition(":")
        if not (env_name and secret):
            raise ValueError(f"bad secret entry {item!r}; expected ENV=secret-id:version")
        out.append({"name": env_name,
                    "valueFrom": {"secretKeyRef": {"name": secret, "key": version or "latest"}}})
    return out


def parse_env(spec: str) -> list[dict]:
    out = []
    for item in filter(None, spec.split("@")):
        name, sep, value = item.partition("=")
        if not name or not sep:
            raise ValueError(f"bad env entry {item!r}; expected NAME=value")
        out.append({"name": name, "value": value})
    return out


def render(*, service: str, sql_connection: str, runtime_sa: str, app_image: str, clam_image: str,
           secrets: str, env_vars: str) -> dict:
    env = parse_env(env_vars)
    names = {e["name"] for e in env}
    secret_env = parse_secrets(secrets)
    clash = names & {e["name"] for e in secret_env}
    if clash:
        raise ValueError(f"set both as plain env and secret: {sorted(clash)}")
    return {
        "apiVersion": "serving.knative.dev/v1",
        "kind": "Service",
        "metadata": {"name": service},
        "spec": {"template": {
            "metadata": {"annotations": {
                # One instance: CurriculumStore's SQLite snapshot is single-writer (deploy-gcp.yml).
                "autoscaling.knative.dev/minScale": "1",
                "autoscaling.knative.dev/maxScale": "1",
                "run.googleapis.com/cloudsql-instances": sql_connection,
                "run.googleapis.com/startup-cpu-boost": "true",
                # CPU between requests, so freshclam can refresh the scanner's signatures.
                "run.googleapis.com/cpu-throttling": "false",
            }},
            "spec": {
                "serviceAccountName": runtime_sa,
                "containerConcurrency": 40,
                "timeoutSeconds": 300,
                "containers": [
                    {   # the only container with a port: Cloud Run's ingress container
                        "name": "backend",
                        "image": app_image,
                        "ports": [{"containerPort": 8080}],
                        "env": env + secret_env,
                        "resources": {"limits": {"cpu": "1", "memory": "1Gi"}},
                    },
                    {   # ClamAV: reached by the app on 127.0.0.1:3310, no port exposed
                        "name": "clamav",
                        "image": clam_image,
                        "resources": {"limits": {"cpu": "1", "memory": "3Gi"}},
                    },
                ],
            },
        }},
    }


def main() -> int:
    need = ("SERVICE", "SQL_CONNECTION", "RUNTIME_SA", "APP_IMAGE", "CLAM_IMAGE")
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        print(f"missing environment: {', '.join(missing)}", file=sys.stderr)
        return 2
    doc = render(service=os.environ["SERVICE"], sql_connection=os.environ["SQL_CONNECTION"],
                 runtime_sa=os.environ["RUNTIME_SA"], app_image=os.environ["APP_IMAGE"],
                 clam_image=os.environ["CLAM_IMAGE"], secrets=os.environ.get("SECRETS", ""),
                 env_vars=os.environ.get("ENV_VARS", ""))
    json.dump(doc, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
