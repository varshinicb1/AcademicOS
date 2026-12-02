"""deploy-gcp.yml must not ship storage whose GCS semantics were never verified.

Why this exists: storage/blobs.py's single-writer guarantee for the curriculum
snapshot (generation preconditions, a real 412, md5 format, the pinned
download) had only ever run against an in-memory fake. The workflow ran the
real-bucket test only when GCS_TEST_BUCKET was set, and otherwise emitted a
::warning:: and deployed anyway -- "never verified" shipped green. For a
school deployment that must block. An operator can still deploy without the
check, but only by saying so: ALLOW_UNVERIFIED_GCS=true.

The `if:` expressions are evaluated here for every combination of the two
variables, so the test checks the decision the workflow actually makes, not
just that some string is present in the file.
"""
from __future__ import annotations

import ast
import itertools
import re
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "deploy-gcp.yml"


def _backend_steps() -> list[dict]:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return doc["jobs"]["backend"]["steps"]


def _evaluate(expr: str, variables: dict[str, str]) -> bool:
    """The small subset of GitHub expression syntax these steps use:
    `vars.NAME`, string literals, ==, !=, &&, ||, parentheses. Anything else
    fails loudly rather than being guessed at."""
    expr = expr.strip()
    if expr.startswith("${{") and expr.endswith("}}"):
        expr = expr[3:-2].strip()
    leftover = re.sub(r"vars\.[A-Z_]+|'[^']*'|==|!=|&&|\|\||[()\s]", "", expr)
    assert not leftover, f"unsupported expression syntax in {expr!r}: {leftover!r}"
    py = re.sub(r"vars\.([A-Z_]+)", lambda m: repr(variables.get(m.group(1), "")), expr)
    py = py.replace("&&", " and ").replace("||", " or ")
    return bool(_walk(ast.parse(py, mode="eval").body))


def _walk(node: ast.AST):
    """Evaluate the parsed expression by hand -- string constants, ==/!=,
    and/or -- instead of eval()."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BoolOp):
        values = [_walk(v) for v in node.values]
        return all(values) if isinstance(node.op, ast.And) else any(values)
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        left, right = _walk(node.left), _walk(node.comparators[0])
        if isinstance(node.ops[0], ast.Eq):
            return left == right
        if isinstance(node.ops[0], ast.NotEq):
            return left != right
    raise AssertionError(f"unsupported expression node: {ast.dump(node)}")


def _steps_before_build(variables: dict[str, str]) -> list[dict]:
    """The steps that run, in order, before the image is built -- i.e. the
    ones that can stop a deploy before anything ships."""
    ran = []
    for step in _backend_steps():
        if step.get("name", "").startswith("Build + push image"):
            return ran
        cond = step.get("if")
        if cond is None or _evaluate(str(cond), variables):
            ran.append(step)
    raise AssertionError("no 'Build + push image' step found in the backend job")


def _fails(step: dict) -> bool:
    return bool(re.search(r"(?m)^\s*exit 1\s*$", step.get("run", "")))


@pytest.mark.parametrize("bucket,allow", list(itertools.product(
    ["", "vidyuthlabs-academicos-ci-test"], ["", "true", "false", "yes"])))
def test_unverified_gcs_blocks_the_deploy_unless_explicitly_allowed(bucket: str, allow: str) -> None:
    variables = {"GCP_PROJECT_ID": "vidyuthlabs", "GCS_TEST_BUCKET": bucket,
                 "ALLOW_UNVERIFIED_GCS": allow}
    ran = _steps_before_build(variables)
    integration = [s for s in ran if "test_gcs_blob_integration.py" in s.get("run", "")]
    blockers = [s for s in ran if _fails(s) and "ALLOW_UNVERIFIED_GCS" in s.get("run", "")
                and "test_gcs_blob_integration.py" not in s.get("run", "")]

    if bucket:
        # A configured bucket always runs the real test, override or not.
        assert len(integration) == 1
        assert not blockers
    elif allow == "true":
        # The explicit override, and only the exact value `true`.
        assert not integration
        assert not blockers
        assert any("::warning::" in s.get("run", "") and "ALLOW_UNVERIFIED_GCS" in s.get("run", "")
                   for s in ran), "an allowed unverified deploy must still say so"
    else:
        assert not integration
        assert len(blockers) == 1, "no bucket and no override must fail the job"
        run = blockers[0]["run"]
        assert "::error::" in run
        assert "ALLOW_UNVERIFIED_GCS" in run, "the message must name the override"


def test_the_integration_run_treats_a_skip_as_failure() -> None:
    ran = _steps_before_build({"GCP_PROJECT_ID": "p", "GCS_TEST_BUCKET": "b"})
    (step,) = [s for s in ran if "test_gcs_blob_integration.py" in s.get("run", "")]
    assert step["env"]["ACOS_GCS_TEST_BUCKET"] == "${{ vars.GCS_TEST_BUCKET }}"
    run = step["run"]
    assert "set -o pipefail" in run, "without it `| tee` hides a pytest failure"
    assert re.search(r"pytest\s+tests/test_gcs_blob_integration\.py[^\n]*-rs", run)
    assert "SKIPPED" in run and _fails(step)
    # Zero tests passing (e.g. every test deselected) is not a verification either.
    assert "passed" in run


def test_the_gate_runs_before_anything_is_built_or_deployed() -> None:
    names = [s.get("name", "") for s in _backend_steps()]
    build = next(i for i, n in enumerate(names) if n.startswith("Build + push image"))
    deploy = next(i for i, n in enumerate(names) if n == "Deploy to Cloud Run")
    gate = [i for i, s in enumerate(_backend_steps())
            if "test_gcs_blob_integration.py" in s.get("run", "")
            or ("ALLOW_UNVERIFIED_GCS" in s.get("run", "") and _fails(s))]
    assert len(gate) == 2
    assert max(gate) < build < deploy


# ---- ClamAV sidecar (ONB-3, docs/clamav-sidecar.md) ----------------------------------------------

import importlib.util
import json
import sys

_RENDER = Path(__file__).resolve().parents[1] / "deploy" / "gcp" / "render_service.py"


def _render_module():
    spec = importlib.util.spec_from_file_location("render_service", _RENDER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["render_service"] = mod
    spec.loader.exec_module(mod)
    return mod


def _deploy_script() -> str:
    for step in _backend_steps():
        if step.get("id") == "deploy":
            return step["run"]
    raise AssertionError("no deploy step")


def _sample(**over):
    kw = dict(service="svc", sql_connection="p:r:db", runtime_sa="sa@p.iam.gserviceaccount.com",
              app_image="r/app:1", clam_image="r/clamav:1",
              secrets="ACOS_KEY=key-secret:latest,B=other:3", env_vars="ACOS_ENV=production@X=a=b,c@Y=")
    kw.update(over)
    return _render_module().render(**kw)


def test_the_service_manifest_has_exactly_one_container_with_a_port():
    """Cloud Run refused the flag-built revision: 'exactly one container with an exposed port'."""
    cs = _sample()["spec"]["template"]["spec"]["containers"]
    assert [c["name"] for c in cs] == ["backend", "clamav"]
    assert [bool(c.get("ports")) for c in cs] == [True, False]
    assert cs[0]["ports"] == [{"containerPort": 8080}]


def test_the_manifest_keeps_the_settings_the_flag_deploy_had():
    d = _sample()
    t = d["spec"]["template"]
    a = t["metadata"]["annotations"]
    assert (a["autoscaling.knative.dev/minScale"], a["autoscaling.knative.dev/maxScale"]) == ("1", "1")
    assert a["run.googleapis.com/cloudsql-instances"] == "p:r:db"
    assert a["run.googleapis.com/startup-cpu-boost"] == "true" and a["run.googleapis.com/cpu-throttling"] == "false"
    assert t["spec"]["serviceAccountName"] == "sa@p.iam.gserviceaccount.com"
    assert (t["spec"]["containerConcurrency"], t["spec"]["timeoutSeconds"]) == (40, 300)
    env = {e["name"]: e for e in t["spec"]["containers"][0]["env"]}
    assert env["ACOS_ENV"]["value"] == "production"
    assert env["X"]["value"] == "a=b,c", "values may hold '=' and ','"
    assert env["Y"]["value"] == ""
    assert env["ACOS_KEY"]["valueFrom"]["secretKeyRef"] == {"name": "key-secret", "key": "latest"}
    assert env["B"]["valueFrom"]["secretKeyRef"] == {"name": "other", "key": "3"}
    assert t["spec"]["containers"][1]["resources"]["limits"]["memory"] == "3Gi"


def test_the_manifest_refuses_bad_input_loudly():
    mod = _render_module()
    with pytest.raises(ValueError):
        mod.render(**{**dict(service="s", sql_connection="c", runtime_sa="a", app_image="i", clam_image="c"),
                      "secrets": "NOEQUALS", "env_vars": ""})
    with pytest.raises(ValueError):
        _sample(secrets="ACOS_ENV=s:latest")      # the same name as a plain env var


def test_the_deploy_applies_the_manifest_and_keeps_uploads_scan_required():
    run = _deploy_script()
    assert "render_service.py" in run and "gcloud run services replace service.yaml" in run
    assert "--container=" not in run, "flag-built containers kept the unnamed original container"
    assert "roles/run.invoker" in run, "the site is public; the invoker binding is not in the manifest"
    assert "ACOS_CLAMD_HOST=127.0.0.1" in run and "ACOS_CLAMD_PORT=3310" in run
    assert "ACOS_UPLOAD_SCAN" not in run, "the deploy must not opt out of scanning; production defaults to required"
    wf = WORKFLOW.read_text(encoding="utf-8")
    assert '_CLAM_IMAGE="${AR_IMAGE%/*}/clamav"' in wf
    build = (WORKFLOW.parents[2] / "deploy" / "gcp" / "cloudbuild.yaml").read_text(encoding="utf-8")
    assert "_CLAM_IMAGE" in build and "deploy/gcp/clamav" in build
    dockerfile = (WORKFLOW.parents[2] / "deploy" / "gcp" / "clamav" / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM clamav/clamav:\d+\.\d+\.\d+$", dockerfile, re.M), "pin the ClamAV image tag"
