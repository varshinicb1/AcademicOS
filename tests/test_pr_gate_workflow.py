"""The pull-request gate (mandate section 13): a PR is tested before it can merge and the gate holds no
deploy rights. These read the workflow files; they do not run GitHub Actions."""
from __future__ import annotations

import pathlib
import re

import yaml

WF = pathlib.Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _load(name: str) -> dict:
    return yaml.safe_load((WF / name).read_text(encoding="utf-8"))


def _on(doc: dict) -> dict:
    return doc.get("on") or doc.get(True)  # YAML reads a bare `on` key as True


def test_prs_into_master_run_the_backend_and_flutter_suites() -> None:
    ci = _load("ci.yml")
    # No branch filter: a PR based on a non-master branch used to get no run at all (2026-12-05).
    assert "branches" not in (_on(ci)["pull_request"] or {})
    for name, job in ci["jobs"].items():
        assert job.get("timeout-minutes"), f"{name} has no timeout; a hung job holds the runner for 6 hours"
    assert {"backend-tests", "flutter-tests", "secret-scan", "dependency-audit"} <= set(ci["jobs"])


def test_the_pr_gate_cannot_deploy() -> None:
    text = (WF / "ci.yml").read_text(encoding="utf-8")
    ci = _load("ci.yml")
    assert ci["permissions"] == {"contents": "read"}
    assert "id-token" not in text and "gcloud" not in text and "${{ secrets." not in text


def test_the_gate_uses_the_same_toolchain_as_the_deploy_gate() -> None:
    ci = (WF / "ci.yml").read_text(encoding="utf-8")
    deploy = (WF / "deploy-gcp.yml").read_text(encoding="utf-8")
    for pin in (r"flutter-version: '([\d.]+)'", r"python-version: '([\d.]+)'", r"image: (postgres:\d+)"):
        assert re.findall(pin, ci)[0] == re.findall(pin, deploy)[0]


def test_only_the_advisory_audit_may_fail_without_failing_the_gate() -> None:
    ci = _load("ci.yml")
    soft = {k for k, v in ci["jobs"].items() if v.get("continue-on-error")}
    assert soft == {"dependency-audit"}


def test_the_staging_smoke_workflow_is_read_only() -> None:
    st = _load("staging.yml")
    assert st["permissions"] == {"contents": "read"}
    smoke = (WF.parents[1] / "deploy" / "smoke.sh").read_text(encoding="utf-8")
    assert "401" in smoke and "POST" not in smoke
