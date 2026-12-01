"""Scale probe for the macro-scheduler reads (a measurement, not a model).

Builds N synthetic schools in a throwaway data root (each: a principal, a year, a calendar, a grade, saved
macro settings), then times the school-facing routes as each school's own principal, one request at a time
through the in-process app. Reports p50, p95 and max per route, the store sizes, and the process memory.

    PYTHONPATH=src python scripts/load_probe.py --schools 100 --rounds 3

What it does NOT show: concurrent load, network time, Cloud Run cold starts or Cloud SQL. Those need a
deployed staging service (docs/plans/macro-scheduler/staging-and-budget.md). Nothing here touches a real
school or any deployed service; it refuses to run unless the data root is empty.
"""
from __future__ import annotations

import argparse
import os
import resource
import statistics
import sys
import tempfile
import time
from pathlib import Path

CAL_TEXT = "\n".join(f"{d} 2026 Holiday {i}" for i, d in enumerate(
    ["15 Aug", "2 Oct", "20 Oct", "9 Nov", "5 Dec", "25 Dec", "14 Jan", "26 Jan", "4 Mar", "2 Apr"]))


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--schools", type=int, default=10)
    ap.add_argument("--rounds", type=int, default=3)
    args = ap.parse_args()

    root = Path(tempfile.mkdtemp(prefix="acos-load-"))
    os.environ["ACOS_DATA_ROOT"] = str(root)
    os.environ["ACOS_PRINCIPAL_BOOTSTRAP_KEY"] = "load-probe-local-key"
    from fastapi.testclient import TestClient

    from academicos.api.main import app
    from academicos.curriculum import routes as cr

    config = {"norms": {"workingDaysPerWeek": 6, "periodsPerDay": 8, "periodMinutes": 40},
              "subjects": [{"name": "Science", "periodsPerWeek": "6", "dailyCap": 2},
                           {"name": "Maths", "periodsPerWeek": "6", "dailyCap": 2}],
              "buffer": {"teach": 5, "buffer": 1}}
    with TestClient(app) as c:
        store = cr._require()
        tokens: list[dict] = []
        t0 = time.perf_counter()
        for n in range(args.schools):
            sid = f"load_school_{n}"
            if n and n % 100 == 0:
                time.sleep(61)      # the app's own registration limit is 120 a minute; the probe respects it
            r = c.post("/api/v1/auth/register", json={"name": "Principal", "email": f"p{n}@example.com",
                                                     "password": "correct horse battery", "schoolId": sid,
                                                     "principalKey": "load-probe-local-key"})
            assert r.status_code == 200, r.text
            h = {"Authorization": f"Bearer {r.json()['token']}"}
            y = store.create_academic_year(school_id=sid, label="2026-27", start_date="2026-04-01",
                                           end_date="2027-03-31")
            store.create_calendar(academic_year_id=y.id, weekly_off_days=["sunday"], alternate_saturday_rule="none")
            store.create_grade(academic_year_id=y.id, number=10)
            s = c.put("/api/v1/curriculum/macro/settings", json={"grade": 10, "expectedVersion": 0, "config": config},
                      headers=h)
            assert s.status_code == 200, s.text
            tokens.append(h)
        seed = time.perf_counter() - t0

        routes = {
            "GET macro/settings": lambda h: c.get("/api/v1/curriculum/macro/settings", params={"grade": 10}, headers=h),
            "GET macro/calendar-summary": lambda h: c.get("/api/v1/curriculum/macro/calendar-summary",
                                                          params={"grade": 10}, headers=h),
            "POST macro/calendar-import/read": lambda h: c.post("/api/v1/curriculum/macro/calendar-import/read",
                                                                json={"text": CAL_TEXT}, headers=h),
        }
        times: dict[str, list[float]] = {k: [] for k in routes}
        for _ in range(args.rounds):
            for h in tokens:
                for name, call in routes.items():
                    t = time.perf_counter()
                    r = call(h)
                    times[name].append((time.perf_counter() - t) * 1000)
                    assert r.status_code == 200, (name, r.status_code, r.text[:200])

    print(f"schools={args.schools} rounds={args.rounds} seeded in {seed:.1f}s (one at a time, in process)")
    print(f"{'route':36} {'n':>5} {'p50 ms':>8} {'p95 ms':>8} {'max ms':>8}")
    for name, xs in times.items():
        print(f"{name:36} {len(xs):>5} {statistics.median(xs):>8.1f} {pct(xs, .95):>8.1f} {max(xs):>8.1f}")
    def tree(d: Path) -> int:
        return sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) if d.exists() else 0

    print(f"data on disk: curriculum {tree(root / 'curriculum') / 1e6:.1f} MB, users {tree(root / 'users') / 1e6:.1f} MB,"
          f" whole root {tree(root) / 1e6:.1f} MB")
    print(f"peak RSS: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
