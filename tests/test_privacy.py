"""COMP-1: the DPDP request register, the breach clock and the data inventory
(operations/privacy.py, privacy_routes.py, privacy_inventory.py)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from test_cover_routes import w  # noqa: F401 - `w` is a fixture

BASE = "/api/v1/privacy"


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr("academicos.operations.privacy_routes.school_today", lambda: "2026-12-10")
    return "2026-12-10"


def _req(w, **body):
    return w.c.post(f"{BASE}/requests", json={"kind": "access", "requesterRole": "parent", **body}, headers=w.p)


def test_due_dates_count_from_the_day_it_arrived(w, today):
    r = _req(w, receivedOn="2026-12-01")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["dueOn"] == "2026-12-31" and body["status"] == "open" and body["daysLeft"] == 21
    g = _req(w, kind="grievance", receivedOn="2026-12-01").json()
    assert g["dueOn"] == "2027-03-01"  # 90 days
    e = _req(w, kind="erasure", receivedOn="2026-10-01").json()
    assert e["status"] == "overdue" and e["daysLeft"] < 0
    listing = w.c.get(f"{BASE}/requests", headers=w.p).json()
    assert listing["open"] == 2 and listing["overdue"] == 1 and listing["today"] == today


def test_a_request_cannot_be_dated_in_the_future_or_badly(w, today):
    assert _req(w, receivedOn="2026-12-11").status_code == 422
    assert _req(w, receivedOn="soon").status_code == 422
    assert w.c.post(f"{BASE}/requests", json={"kind": "access", "requesterRole": "parent", "surprise": 1},
                    headers=w.p).status_code == 422
    assert _req(w, kind="sell-it").status_code == 422


def test_the_subject_must_be_in_the_school(w, today):
    own = _req(w, subjectUserId=w.uid["ana"])
    assert own.status_code == 201 and own.json()["subjectUserId"] == w.uid["ana"]
    assert _req(w, subjectUserId="user_nobody").status_code == 404


def test_closing_a_request_once_and_audited(w, today):
    rid = _req(w, receivedOn="2026-12-01").json()["id"]
    url = f"{BASE}/requests/{rid}/resolve"
    assert w.c.post(url, json={"outcome": "done", "outcomeNote": "x"}, headers=w.p).status_code == 422
    ok = w.c.post(url, json={"outcome": "done", "outcomeNote": "summary sent to the parent"}, headers=w.p)
    assert ok.status_code == 200 and ok.json()["status"] == "closed" and ok.json()["closedOn"] == today
    again = w.c.post(url, json={"outcome": "refused", "outcomeNote": "changed our mind"}, headers=w.p)
    assert again.status_code == 409
    assert w.c.get(f"{BASE}/requests", headers=w.p).json()["requests"][0]["outcome"] == "done"
    from academicos.assessment.audit_log import get_audit_log
    from academicos.operations.routes import _cfg
    log = get_audit_log(_cfg.data_root)
    assert log.for_action("privacy_request_recorded") and log.for_action("privacy_request_closed")


def test_schools_and_roles_are_separate(w, today):
    rid = _req(w).json()["id"]
    assert w.c.get(f"{BASE}/requests", headers=w.p2).json()["requests"] == []
    assert w.c.post(f"{BASE}/requests/{rid}/resolve", json={"outcome": "done", "outcomeNote": "done ok"},
                    headers=w.p2).status_code == 404
    for h in (w.t["ana"], w.stu):
        assert w.c.get(f"{BASE}/requests", headers=h).status_code == 403
        assert w.c.get(f"{BASE}/breaches", headers=h).status_code == 403
    assert w.c.get(f"{BASE}/inventory", headers=w.stu).status_code == 403
    assert w.c.get(f"{BASE}/inventory", headers=w.t["ana"]).status_code == 200


def _ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")


def test_the_breach_clock_runs_from_awareness(w):
    aware = _ago(2)
    r = w.c.post(f"{BASE}/breaches", json={"kind": "data_leak", "awareAt": aware, "studentsAffected": 12}, headers=w.p)
    assert r.status_code == 201, r.text
    b = r.json()
    t = datetime.fromisoformat(aware)
    assert datetime.fromisoformat(b["certInDueAt"]) == t + timedelta(hours=6)
    assert datetime.fromisoformat(b["boardReportDueAt"]) == t + timedelta(hours=72)
    assert b["status"] == "open" and [s["step"] for s in b["steps"]][0] == "cert_in_reported"


def test_a_missed_cert_in_window_shows_overdue_until_reported_late(w):
    b = w.c.post(f"{BASE}/breaches", json={"kind": "phishing", "awareAt": _ago(7)}, headers=w.p).json()
    assert b["status"] == "overdue"
    after = w.c.post(f"{BASE}/breaches/{b['id']}/steps", json={"step": "cert_in_reported"}, headers=w.p)
    assert after.status_code == 200
    step = next(s for s in after.json()["steps"] if s["step"] == "cert_in_reported")
    assert step["late"] is True  # reported, but late: kept on the record
    listing = w.c.get(f"{BASE}/breaches", headers=w.p).json()
    assert listing[0]["status"] == "open"  # nothing still owed past its time


def test_a_step_is_recorded_once_and_a_skip_needs_a_reason(w):
    b = w.c.post(f"{BASE}/breaches", json={"kind": "data_breach"}, headers=w.p).json()
    url = f"{BASE}/breaches/{b['id']}/steps"
    assert w.c.post(url, json={"step": "guardians_informed", "notNeeded": True}, headers=w.p).status_code == 422
    ok = w.c.post(url, json={"step": "guardians_informed", "notNeeded": True, "reason": "no child's data involved"},
                  headers=w.p)
    assert ok.status_code == 200
    assert w.c.post(url, json={"step": "guardians_informed"}, headers=w.p).status_code == 409


def test_an_incident_closes_only_when_every_step_is_recorded(w):
    b = w.c.post(f"{BASE}/breaches", json={"kind": "unauthorised_access"}, headers=w.p).json()
    close = f"{BASE}/breaches/{b['id']}/close"
    refused = w.c.post(close, headers=w.p)
    assert refused.status_code == 409 and "cert_in_reported" in refused.text
    from academicos.operations.privacy import BREACH_STEPS
    for s in BREACH_STEPS:
        assert w.c.post(f"{BASE}/breaches/{b['id']}/steps", json={"step": s}, headers=w.p).status_code == 200
    done = w.c.post(close, headers=w.p)
    assert done.status_code == 200 and done.json()["status"] == "closed"
    assert w.c.post(close, headers=w.p).status_code == 409
    assert w.c.post(f"{BASE}/breaches/{b['id']}/steps", json={"step": "school_informed"},
                    headers=w.p).status_code == 409
    assert w.c.get(f"{BASE}/breaches", headers=w.p2).json() == []
    assert w.c.post(f"{BASE}/breaches/{b['id']}/close", headers=w.p2).status_code == 404


def test_an_awareness_time_in_the_future_is_refused(w):
    future = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat(timespec="seconds")
    assert w.c.post(f"{BASE}/breaches", json={"kind": "data_leak", "awareAt": future}, headers=w.p).status_code == 422
    assert w.c.post(f"{BASE}/breaches", json={"kind": "data_leak", "awareAt": "yesterday"},
                    headers=w.p).status_code == 422


def test_the_inventory_matches_the_approved_providers_and_says_what_is_unset(w):
    from academicos.config import APPROVED_LLM_HOSTS
    from academicos.operations.privacy_inventory import INVENTORY
    inv = w.c.get(f"{BASE}/inventory", headers=w.t["ana"]).json()
    ids = [i["id"] for i in inv["items"]]
    assert len(ids) == len(set(ids)) and "answer_sheets" in ids and "audit_log" in ids
    for host in APPROVED_LLM_HOSTS:  # every approved AI host is named wherever student work goes to it
        assert any(host in p for c in INVENTORY if c.id in ("answer_sheets", "homework") for p in c.processors)
    mentioned = {p for c in INVENTORY for p in c.processors if "(" in p and ".ai" in p}
    assert all(any(h in m for h in APPROVED_LLM_HOSTS) for m in mentioned)
    assert inv["retentionUnset"] == sum(1 for i in inv["items"] if not i["retentionSet"]) > 0
    assert any("Aadhaar" in n for n in inv["never"])


def test_new_tables_are_classed_for_erasure():
    from academicos.operations import forget
    from academicos.operations.store import OperationsStore
    import re
    tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", OperationsStore.schema()))
    for t in ("privacy_requests", "breach_incidents", "breach_steps"):
        assert t in tables and (t in forget.ERASED or t in forget.KEPT)
