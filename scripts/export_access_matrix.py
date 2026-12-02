"""Print every route and who may call it, from api/route_policy.py (PILOT-1).

Generated on demand and NOT checked in: a checked-in copy goes stale whenever any PR adds a route, and a stale-file test
would then block every deploy for a documentation reason. Hand it to a reviewer fresh:

    PYTHONPATH=src python scripts/export_access_matrix.py --out access-matrix.md
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

WHO = {
    "public": ("Anyone, no sign-in. No route here returns a child's records. The one that names a student, "
               "`/verify/{code}`, returns a short name for a code the holder already has."),
    "api_key": "A school's scoped API key (question-bank API). No student data.",
    "any_user": "Any signed-in account; the handler narrows it (own data, linked child, own class). The reason column says how.",
    "self_or_staff": "The person themselves, or staff of their school.",
    "staff": "A teacher or the principal of the school.",
    "principal": "The school's principal only.",
    "owner": "A multi-campus owner account.",
}


def render() -> str:
    from academicos.api.route_policy import ADMIN, PARENT_PATHS, ROUTE_POLICY
    by_level: dict[str, list] = defaultdict(list)
    for (method, path), pol in ROUTE_POLICY.items():
        by_level[pol.level].append((path, method, pol.why))
    admin_names = {v: k for k, v in ADMIN.items()}
    lines = [
        "# Who may call what (generated)", "",
        "Generated from `src/academicos/api/route_policy.py` by `scripts/export_access_matrix.py`. Do not edit by hand.", "",
        "Every query is scoped by the signed-in user's school, taken from their account and never from the request.",
        "A level is the minimum check made before the handler runs; the **why** column says what the handler adds.", "",
        f"Routes in the table: **{sum(len(v) for v in by_level.values())}**. "
        f"A parent account may call only these {len(PARENT_PATHS)} paths (`PARENT_PATHS`), whatever else a route allows.", "",
        "## Levels", "",
    ]
    for lvl in sorted(by_level):
        label = WHO.get(lvl)
        if label is None and lvl in admin_names:
            label = (f"The principal, or a teacher the principal has granted the **{admin_names[lvl]}** permission.")
        lines.append(f"- `{lvl}` ({len(by_level[lvl])} routes): {label or ''}")
    for lvl in sorted(by_level):
        lines += ["", f"## `{lvl}`", "", "| Method | Path | Why / what the handler adds |", "|---|---|---|"]
        for path, method, why in sorted(by_level[lvl]):
            lines.append(f"| {method} | `{path}` | {why.replace('|', '/')} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    text = render()
    if "--out" in sys.argv:
        path = Path(sys.argv[sys.argv.index("--out") + 1])
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path} ({len(text.splitlines())} lines)", file=sys.stderr)
    else:
        sys.stdout.write(text)
