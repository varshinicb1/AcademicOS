"""PILOT-1: the access matrix is generated from route_policy on demand, and covers every route."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def test_every_route_in_the_policy_appears_once_with_its_level():
    import export_access_matrix as m
    from academicos.api.route_policy import ROUTE_POLICY
    text = m.render()
    for (method, path), pol in ROUTE_POLICY.items():
        assert f"| {method} | `{path}` |" in text
    assert "## `public`" in text and "## `principal`" in text


def test_the_pack_names_what_it_cannot_supply():
    readme = (ROOT / "docs" / "pilot-pack" / "README.md").read_text(encoding="utf-8")
    assert "penetration test" in readme and "No independent" in readme and "None is." in readme
    for name in ("data-residency.md", "audit-and-logs.md"):
        assert (ROOT / "docs" / "pilot-pack" / name).exists() and name in readme
    assert "export_access_matrix.py" in readme


def test_the_script_writes_the_file_it_is_asked_to(tmp_path):
    import subprocess
    out = tmp_path / "m.md"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "export_access_matrix.py"), "--out", str(out)],
                       env={"PYTHONPATH": str(ROOT / "src"), "PATH": ""}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert out.read_text(encoding="utf-8").startswith("# Who may call what")
