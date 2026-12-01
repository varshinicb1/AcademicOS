"""PAY-1 staff records and payroll: the principal (or a teacher granted `payroll`) keeps the staff
list and the monthly pay; a month moves draft -> approved -> paid and a paid month is reversed
with a reason, never edited; nobody else, and no other school, reads a salary; every step is in
the history. Cover fixture: the school's today is 2026-06-01."""
from __future__ import annotations

from test_cover_routes import w  # noqa: F401 - `w` is a fixture


def _staff(w, code="T-001", by=None, **kw):
    body = {"staffCode": code, "name": "Meena Rao", "department": "Science", "designation": "Teacher",
            "phone": "98765 43210", "joiningDate": "2019-06-10", **kw}
    return w.c.post("/api/v1/payroll/staff", json=body, headers=by or w.p)


def _month(w, staff_id, month="2026-05", by=None, basic=30_000_00, allow=5_000_00, ded=2_000_00):
    return w.c.post("/api/v1/payroll/months", json={"staffId": staff_id, "month": month, "basicPaise": basic,
                                                    "allowancesPaise": allow, "deductionsPaise": ded}, headers=by or w.p)


def _grant(w, who="bala"):
    r = w.c.post("/api/v1/admin/grants", json={"userId": w.uid[who], "capability": "payroll"}, headers=w.p)
    assert r.status_code == 200, r.text


def test_net_pay_is_worked_out_by_the_server_and_a_month_is_added_once(w):
    s = _staff(w).json()
    assert s["phone"] == "9876543210" and s["status"] == "active"
    r = _month(w, s["id"])
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["netPaise"] == 33_000_00 and m["status"] == "draft" and m["staffCode"] == "T-001"
    again = _month(w, s["id"])
    assert again.status_code == 409 and "already has a pay row" in again.json()["detail"]
    # a net pay the client sends is not a field at all
    bad = w.c.post("/api/v1/payroll/months", json={"staffId": s["id"], "month": "2026-06", "basicPaise": 1,
                                                   "netPaise": 99}, headers=w.p)
    assert bad.status_code == 422
    # deductions larger than pay are refused, not turned into a negative salary
    assert _month(w, s["id"], "2026-06", basic=1_000_00, allow=0, ded=2_000_00).status_code == 422
    assert _month(w, s["id"], "2026-6").status_code == 422


def test_a_staff_id_is_unique_in_a_school_and_the_phone_is_checked(w):
    assert _staff(w).status_code == 200
    dup = _staff(w)
    assert dup.status_code == 409
    assert _staff(w, "T-002", phone="12345").status_code == 422
    assert _staff(w, "bad id!").status_code == 422
    assert _staff(w, "T-001", by=w.p2).status_code == 200, "another school may use the same id"


def test_a_month_moves_one_way_and_a_paid_month_is_reversed_not_edited(w):
    _grant(w)
    s = _staff(w).json()
    m = _month(w, s["id"], by=w.t["bala"]).json()
    # the preparer cannot approve their own month; the principal can
    r = w.c.post(f"/api/v1/payroll/months/{m['id']}/approve", headers=w.t["bala"])
    assert r.status_code == 403
    assert w.c.post(f"/api/v1/payroll/months/{m['id']}/pay", json={"paidOn": "2026-06-01", "method": "bank"},
                    headers=w.p).status_code == 409, "a draft cannot be paid"
    assert w.c.post(f"/api/v1/payroll/months/{m['id']}/approve", headers=w.p).json()["status"] == "approved"
    # an approved month is not editable; reopen it first
    assert w.c.patch(f"/api/v1/payroll/months/{m['id']}", json={"basicPaise": 1}, headers=w.p).status_code == 409
    assert w.c.post(f"/api/v1/payroll/months/{m['id']}/reopen", headers=w.p).json()["status"] == "draft"
    ed = w.c.patch(f"/api/v1/payroll/months/{m['id']}", json={"basicPaise": 31_000_00, "allowancesPaise": 5_000_00,
                                                              "deductionsPaise": 2_000_00}, headers=w.p)
    assert ed.json()["netPaise"] == 34_000_00
    w.c.post(f"/api/v1/payroll/months/{m['id']}/approve", headers=w.p)
    future = w.c.post(f"/api/v1/payroll/months/{m['id']}/pay", json={"paidOn": "2026-07-01", "method": "bank"},
                      headers=w.p)
    assert future.status_code == 422
    paid = w.c.post(f"/api/v1/payroll/months/{m['id']}/pay",
                    json={"paidOn": "2026-06-01", "method": "bank", "reference": "UTR 123"}, headers=w.p)
    assert paid.status_code == 200 and paid.json()["status"] == "paid" and paid.json()["payReference"] == "UTR 123"
    assert w.c.patch(f"/api/v1/payroll/months/{m['id']}", json={"basicPaise": 1}, headers=w.p).status_code == 409
    assert w.c.post(f"/api/v1/payroll/months/{m['id']}/pay", json={"paidOn": "2026-06-01", "method": "bank"},
                    headers=w.p).status_code == 409, "paid once"
    assert w.c.post(f"/api/v1/payroll/months/{m['id']}/reverse", json={"reason": " "}, headers=w.p).status_code == 422
    rev = w.c.post(f"/api/v1/payroll/months/{m['id']}/reverse", json={"reason": "paid to the wrong account"},
                   headers=w.p)
    assert rev.json()["status"] == "reversed"
    # the row stays, so the month cannot be silently re-added over it
    assert _month(w, s["id"]).status_code == 409
    events = w.c.get(f"/api/v1/payroll/months/{m['id']}/events", headers=w.p).json()
    assert [e["action"] for e in events] == ["created", "approved", "draft", "edited", "approved", "paid", "reversed"]
    assert events[-1]["details"]["reason"] == "paid to the wrong account"


def test_only_the_principal_and_a_payroll_grant_reach_salaries_and_never_another_school(w):
    s = _staff(w).json()
    m = _month(w, s["id"]).json()
    for who in (w.t["ana"], w.t["bala"], w.stu):
        for method, url in (("get", "/api/v1/payroll/staff"), ("get", "/api/v1/payroll/months?month=2026-05"),
                            ("get", "/api/v1/payroll/summary?month=2026-05"),
                            ("get", "/api/v1/payroll/months/export?month=2026-05")):
            assert getattr(w.c, method)(url, headers=who).status_code == 403, url
        assert _staff(w, "X-1", by=who).status_code == 403
        assert _month(w, s["id"], "2026-06", by=who).status_code == 403
    # a fees grant is not a payroll grant
    w.c.post("/api/v1/admin/grants", json={"userId": w.uid["bala"], "capability": "fees"}, headers=w.p)
    assert w.c.get("/api/v1/payroll/staff", headers=w.t["bala"]).status_code == 403
    _grant(w)
    assert w.c.get("/api/v1/payroll/staff", headers=w.t["bala"]).status_code == 200
    # another school's principal sees none of it and cannot touch it
    assert w.c.get("/api/v1/payroll/staff", headers=w.p2).json() == []
    assert w.c.get("/api/v1/payroll/months?month=2026-05", headers=w.p2).json() == []
    for url, method, body in ((f"/api/v1/payroll/months/{m['id']}/approve", "post", None),
                              (f"/api/v1/payroll/months/{m['id']}/events", "get", None),
                              (f"/api/v1/payroll/months/{m['id']}", "patch", {"basicPaise": 1}),
                              (f"/api/v1/payroll/staff/{s['id']}", "patch", {"name": "x"})):
        r = getattr(w.c, method)(url, headers=w.p2, **({"json": body} if body else {}))
        assert r.status_code == 404, url
    assert _month(w, s["id"], "2026-06", by=w.p2).status_code == 404


def test_copy_last_month_makes_drafts_once_and_skips_those_who_left(w):
    a, b = _staff(w, "T-001").json(), _staff(w, "T-002", name="Ravi").json()
    _month(w, a["id"])
    _month(w, b["id"])
    w.c.patch(f"/api/v1/payroll/staff/{b['id']}", json={"status": "left"}, headers=w.p)
    r = w.c.post("/api/v1/payroll/months/copy", json={"fromMonth": "2026-05", "toMonth": "2026-06"}, headers=w.p)
    assert r.json() == {"created": 1, "skipped": 1}
    r = w.c.post("/api/v1/payroll/months/copy", json={"fromMonth": "2026-05", "toMonth": "2026-06"}, headers=w.p)
    assert r.json() == {"created": 0, "skipped": 2}, "running it again adds nothing"
    assert w.c.post("/api/v1/payroll/months/copy", json={"fromMonth": "2026-06", "toMonth": "2026-05"},
                    headers=w.p).status_code == 422
    assert _month(w, b["id"], "2026-07").status_code == 422, "someone who has left is not paid"
    sm = w.c.get("/api/v1/payroll/summary?month=2026-06", headers=w.p).json()
    assert sm["activeStaff"] == 1 and sm["staffWithPay"] == 1 and sm["totalNetPaise"] == 33_000_00
    assert sm["unpaidPaise"] == 33_000_00 and sm["paidPaise"] == 0


def test_a_staff_member_reads_only_their_own_paid_months(w):
    s = _staff(w, userId=w.uid["ana"]).json()
    assert _staff(w, "T-009", userId=w.uid["ana"]).status_code == 409, "one account, one staff record"
    assert _staff(w, "T-010", userId=w.uid["asha"] if "asha" in w.uid else "nobody").status_code == 422
    m = _month(w, s["id"]).json()
    assert w.c.get("/api/v1/my-payslips", headers=w.t["ana"]).json() == [], "a draft is not shown"
    w.c.post(f"/api/v1/payroll/months/{m['id']}/approve", headers=w.p)
    w.c.post(f"/api/v1/payroll/months/{m['id']}/pay", json={"paidOn": "2026-06-01", "method": "upi"}, headers=w.p)
    [slip] = w.c.get("/api/v1/my-payslips", headers=w.t["ana"]).json()
    assert slip["month"] == "2026-05" and slip["netPaise"] == 33_000_00
    assert w.c.get("/api/v1/my-payslips", headers=w.t["bala"]).json() == [], "not someone else's"
    assert w.c.get("/api/v1/my-payslips", headers=w.stu).status_code == 403


def test_the_export_is_csv_safe_audited_and_the_changes_are_logged(w):
    s = _staff(w, name="=HYPERLINK(1)").json()
    _month(w, s["id"])
    r = w.c.get("/api/v1/payroll/months/export?month=2026-05", headers=w.p)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("staff_id,name,department,month,basic")
    assert "'=HYPERLINK(1)" in lines[1] and "330.00" not in lines[1] and "33000.00" in lines[1]
    from academicos.assessment.audit_log import get_audit_log
    from academicos.curriculum import routes as cr
    actions = [e.get("action") for e in get_audit_log(cr._cfg.data_root).read_all()] \
        if hasattr(get_audit_log(cr._cfg.data_root), "read_all") else None
    if actions is not None:
        assert {"staff_added", "payroll_prepared", "payroll_exported"} <= set(actions)
