"""AGENTS.md §3.1, NFR-2: a principal of one school can write nothing that belongs to another.

test_cross_school_sweep.py walks every signed-in GET. This walks every signed-in POST/PUT/PATCH/DELETE
whose path holds ids this world can fill (a route with no id acts on the caller's own
records, e.g. their notifications, and is outside this sweep), as the principal of school_2 against school_1's real ids with
`school_id=school_1` in the query and in the body. A refusal (4xx) or a 503 for a service this boot has
not loaded is fine; a 2xx is a write into another school and fails. A 422 only shows the body was
rejected before the handler ran, so it proves less than a 403/404: the sweep's reach is the 2xx check.
"""
from __future__ import annotations

import re

import pytest

from academicos.api.route_policy import API_KEY, OWNER, PUBLIC, ROUTE_POLICY
from test_cross_school_sweep import FILLED, _fill, world  # noqa: F401  (world is a fixture)

WRITES = sorted(
    (m, p) for (m, p), pol in ROUTE_POLICY.items()
    if m in ("POST", "PUT", "PATCH", "DELETE") and pol.level not in (PUBLIC, API_KEY, OWNER)
    and re.findall(r"\{(\w+)\}", p) and set(re.findall(r"\{(\w+)\}", p)) <= FILLED)


@pytest.mark.parametrize("method,path", WRITES)
def test_another_schools_principal_writes_nothing_into_school_1(world, method, path):  # noqa: F811
    client, other, ids, _ = world
    body = {"school_id": "school_1", "schoolId": "school_1"}
    r = client.request(method, _fill(path, ids), params=body,
                       json=None if method == "DELETE" else body, headers=other)
    assert r.status_code >= 400, f"{method} {path} -> {r.status_code} {r.text[:200]}"


def test_the_write_sweeps_reach():
    assert len(WRITES) >= 40, len(WRITES)
