"""Monthly cost model for AcademicOS by number of schools (mandate section 5). ESTIMATED, never billed.

Every price and every usage figure below is an ASSUMPTION written down so it can be argued with and
replaced; none was read from a bill. The shape of the model is the useful part: which cost is fixed, which
grows per school, and where the architecture has to change (the two SQLite stores pin Cloud Run to one
instance until R-A1 moves them to Cloud SQL, AGENTS.md 5.5).

    python scripts/cost_model.py                    # the table used in docs/plans/macro-scheduler/scale-and-cost.md
    python scripts/cost_model.py --schools 250      # one size
    python scripts/cost_model.py --json             # machine-readable, with the assumptions

Replace the numbers in ASSUMPTIONS with the billing export's after the first full month.
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass

# USD unless the name says otherwise. Source column: where the number comes from today.
ASSUMPTIONS = {
    # fixed floor, from docs/plans/macro-scheduler/infrastructure.md (estimated there from list prices)
    "cloud_sql_small_usd": 55.0,          # shared-core / 1 vCPU instance, one school and up to ~10
    "cloud_sql_ha_2vcpu_usd": 150.0,      # 2 vCPU with a standby: assumed from the small tier x ~2.7
    "cloud_sql_ha_4vcpu_usd": 330.0,      # 4 vCPU with a standby
    "cloud_run_instance_usd": 40.0,       # one always-on 1 vCPU instance (infrastructure.md: 35-45)
    "cloud_run_concurrency": 20,          # requests one instance serves at once (assumed; load test owed)
    "peak_concurrent_per_school": 0.5,    # requests in flight at the busiest minute (assumed)
    "fixed_misc_usd": 5.0,                # scheduler, secrets, registry, logging floor
    # per school
    "storage_gb_per_school": 3.0,          # uploads, scans, snapshots (assumed)
    "storage_usd_per_gb": 0.03,
    "logging_usd_per_school": 0.40,
    "sms_per_school_month": 600,           # OTPs and urgent notices (assumed; MSG91 template pending)
    "sms_usd_each": 0.0035,                # about 0.3 INR (assumed; replace with the MSG91 invoice)
    "ai_prompt_tokens_per_school_month": 2_000_000,       # marking, paper review, doubts (assumed)
    "ai_completion_tokens_per_school_month": 500_000,
    "ai_usd_per_million_prompt": 0.60,     # placeholder price; the provider's rate card is the source
    "ai_usd_per_million_completion": 2.00,
}
LOW, HIGH = 0.75, 1.6                      # the range around the point estimate, for what is unknown


@dataclass
class Line:
    name: str
    usd: float
    note: str


def estimate(schools: int, a: dict = ASSUMPTIONS) -> dict:
    if schools < 1:
        raise ValueError("schools must be at least 1")
    # Until R-A1 the stores are SQLite snapshots on ONE Cloud Run instance; past ~10 schools that is the limit.
    needs_r_a1 = schools > 10
    peak = schools * a["peak_concurrent_per_school"]
    instances = 1 if not needs_r_a1 else max(2, math.ceil(peak / a["cloud_run_concurrency"]))
    sql = a["cloud_sql_small_usd"] if schools <= 10 else (
        a["cloud_sql_ha_2vcpu_usd"] if schools <= 200 else a["cloud_sql_ha_4vcpu_usd"])
    lines = [
        Line("Cloud SQL", sql, "small tier up to 10 schools, then a 2 vCPU HA instance, 4 vCPU past 200"),
        Line("Cloud Run", instances * a["cloud_run_instance_usd"],
             f"{instances} always-on instance(s); more than one needs R-A1" if needs_r_a1 else "1 instance (the pinned limit)"),
        Line("Storage", schools * a["storage_gb_per_school"] * a["storage_usd_per_gb"], "uploads, scans, snapshots"),
        Line("Logging and monitoring", a["fixed_misc_usd"] + schools * a["logging_usd_per_school"], "floor plus per school"),
        Line("SMS", schools * a["sms_per_school_month"] * a["sms_usd_each"], "OTPs and urgent notices"),
        Line("AI provider", schools * (a["ai_prompt_tokens_per_school_month"] / 1e6 * a["ai_usd_per_million_prompt"]
                                       + a["ai_completion_tokens_per_school_month"] / 1e6 * a["ai_usd_per_million_completion"]),
             "marking, paper review, doubts; tokens as the provider reports them"),
    ]
    total = sum(l.usd for l in lines)
    return {"schools": schools, "needsRA1": needs_r_a1, "totalUsd": round(total, 2),
            "lowUsd": round(total * LOW, 2), "highUsd": round(total * HIGH, 2),
            "perSchoolUsd": round(total / schools, 2), "lines": [l.__dict__ | {"usd": round(l.usd, 2)} for l in lines]}


def table(sizes=(1, 10, 100, 1000)) -> str:
    rows = ["| Schools | Estimated monthly total (USD) | Per school | Needs R-A1 | Largest line |",
            "|---------|-------------------------------|------------|------------|--------------|"]
    for n in sizes:
        e = estimate(n)
        top = max(e["lines"], key=lambda l: l["usd"])
        rows.append(f"| {n} | {e['lowUsd']:.0f}-{e['highUsd']:.0f} (point {e['totalUsd']:.0f}) | {e['perSchoolUsd']:.2f} | "
                    f"{'yes' if e['needsRA1'] else 'no'} | {top['name']} ({top['usd']:.0f}) |")
    return "\n".join(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--schools", type=int)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.schools:
        e = estimate(args.schools)
        print(json.dumps({**e, "assumptions": ASSUMPTIONS}, indent=2) if args.json else
              "\n".join(f"{l['name']:<24}{l['usd']:>10.2f}  {l['note']}" for l in e["lines"])
              + f"\n{'Total':<24}{e['totalUsd']:>10.2f}  (range {e['lowUsd']}-{e['highUsd']})")
    elif args.json:
        print(json.dumps({"assumptions": ASSUMPTIONS, "estimates": [estimate(n) for n in (1, 10, 100, 1000)]}, indent=2))
    else:
        print(table())


if __name__ == "__main__":
    main()
