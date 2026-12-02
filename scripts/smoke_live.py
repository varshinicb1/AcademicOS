"""Read-only smoke test for a running AcademicOS backend (live or staging). AGENTS.md 2.2 allows exactly
these checks and nothing more: it never signs in, registers or sends a credential.

    python scripts/smoke_live.py https://<backend-host> [--commit <sha>] [--web https://<web-host>]

Exit code 0 when every check passes, 1 otherwise. Each line says what was checked and what came back.
`--commit` makes /health's reported commit (prefix match) a hard check, for the post-deploy step.
"""
from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request

# One protected route per module this plan added; each must refuse an unsigned request, not answer or fail.
PROTECTED = [
    "/api/v1/curriculum/macro/settings",
    "/api/v1/curriculum/syllabus/class-tracker",
    "/api/v1/curriculum/academic-years",
]


def fetch(url: str, timeout: int = 20) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": "academicos-smoke"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - https URLs given by the operator
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def run(base: str, commit: str | None, web: str | None) -> list[tuple[bool, str]]:
    import json

    out: list[tuple[bool, str]] = []
    base = base.rstrip("/")
    try:
        status, body = fetch(base + "/health")
        info = json.loads(body) if status == 200 else {}
        out.append((status == 200 and info.get("status") == "ok", f"/health -> {status} {info.get('status')}"))
        got = str(info.get("commit", ""))
        if commit:
            out.append((bool(got) and (got.startswith(commit) or commit.startswith(got)),
                        f"/health commit {got!r} matches {commit!r}"))
        else:
            out.append((True, f"/health commit is {got!r} (not asserted; pass --commit to assert)"))
    except Exception as e:  # noqa: BLE001 - a smoke test reports every failure as a line
        out.append((False, f"/health unreachable: {type(e).__name__}"))
        return out
    for path in PROTECTED:
        status, _ = fetch(base + path)
        out.append((status in (401, 403), f"{path} unsigned -> {status} (want 401/403)"))
    status, body = fetch(base + "/api/v1/auth/providers")
    out.append((status == 200, f"/api/v1/auth/providers -> {status}"))
    if web:
        status, body = fetch(web.rstrip("/") + "/")
        out.append((status == 200 and b"<html" in body.lower(), f"web console {web} -> {status}"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("base")
    ap.add_argument("--commit")
    ap.add_argument("--web")
    args = ap.parse_args()
    results = run(args.base, args.commit, args.web)
    for ok, line in results:
        print(("PASS  " if ok else "FAIL  ") + line)
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
