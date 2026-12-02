"""UDISE-1: UDISE+ / APAAR readiness (operations/readiness.py, readiness_routes.py)."""
from __future__ import annotations

import pytest

from academicos.operations import readiness
from academicos.operations.student_profile import clean_apaar_id
from test_cover_routes import w  # noqa: F401 - `w` is a fixture

TODAY = "2026-06-01"
FULL = {"admission_no": "A1", "gender": "female", "dob": "2011-03-02", "father_name": "Ravi", "mother_name": "",
        "parent_phone": "9876543210", "status": "active", "apaar_id": "", "apaar_status": "consent_pending"}


def test_apaar_id_is_twelve_digits_or_refused():
    assert clean_apaar_id("1234 5678 9012") == ("123456789012", "")
    assert clean_apaar_id("") == ("", "")
    assert clean_apaar_id("12345")[1]
    assert clean_apaar_id("12345678901A")[1]


def test_a_complete_record_has_no_error():
    assert readiness.issues_for(FULL, grade=10, today=TODAY) == []


def test_each_missing_field_is_named():
    p = {**FULL, "admission_no": "", "dob": "", "gender": "", "father_name": "", "parent_phone": ""}
    codes = readiness.issues_for(p, grade=10, today=TODAY)
    assert {"no_admission_no", "no_dob", "no_gender", "no_parent_name", "no_parent_phone"} <= set(codes)
    assert readiness.issues_for(None, grade=10, today=TODAY) == ["no_profile"]


def test_age_for_class_is_a_warning_only_when_clearly_odd():
    assert "age_for_class" in readiness.issues_for({**FULL, "dob": "2020-01-01"}, grade=10, today=TODAY)
    assert "age_for_class" not in readiness.issues_for({**FULL, "dob": "2010-01-01"}, grade=10, today=TODAY)
    assert "age_for_class" not in readiness.issues_for({**FULL, "dob": "2020-01-01"}, grade=-1, today=TODAY)  # LKG
    assert readiness.ISSUES["age_for_class"][0] == "warning"


def test_apaar_states():
    assert "apaar_not_started" in readiness.issues_for({**FULL, "apaar_status": "not_started"}, grade=10, today=TODAY)
    assert "apaar_created_without_id" in readiness.issues_for({**FULL, "apaar_status": "created"}, grade=10,
                                                              today=TODAY)
    ok = {**FULL, "apaar_status": "created", "apaar_id": "123456789012"}
    assert readiness.issues_for(ok, grade=10, today=TODAY) == []
    assert "apaar_id_bad" in readiness.issues_for({**FULL, "apaar_id": "99"}, grade=10, today=TODAY)


def _s(sid, name, profile, grade=10, section="10-A"):
    return {"student_id": sid, "name": name, "grade": grade, "section": section, "profile": profile}


def test_school_tally_duplicates_and_inactive_students():
    a = _s("1", "Asha", {**FULL, "apaar_status": "created", "apaar_id": "111111111111"})
    b = _s("2", "Bina", {**FULL, "admission_no": "A2", "apaar_status": "created", "apaar_id": "111111111111"})
    c = _s("3", "Asha", {**FULL, "admission_no": "A3"})                         # same name, dob and father as a
    left = _s("4", "Gone", {**FULL, "admission_no": "A4", "status": "left"})
    none = _s("5", "New", None, section="10-B")
    r = readiness.assess_school([a, b, c, left, none], today=TODAY)
    assert r["total"] == 4  # the student who left is not assessed
    by = {x["student_id"]: x for x in r["students"]}
    assert "apaar_id_duplicate" in by["1"]["issues"] and "apaar_id_duplicate" in by["2"]["issues"]
    assert "possible_duplicate" in by["1"]["issues"] and "possible_duplicate" in by["3"]["issues"]
    assert by["5"]["issues"] == ["no_profile"] and not by["5"]["ready"]
    assert by["3"]["ready"]  # warnings do not stop a student being ready
    assert [c["section"] for c in r["classes"]] == ["10-A", "10-B"]


def test_the_route_reports_and_exports_and_is_scoped(w):
    me = w.c.get("/api/v1/auth/me", headers=w.stu).json()["id"]
    r = w.c.get("/api/v1/readiness", headers=w.p)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1 and body["ready"] == 0
    assert body["students"][0]["issues"][0]["code"] == "no_profile"
    put = w.c.put(f"/api/v1/admin/students/{me}/profile", headers=w.p,
                  json={"admissionNo": "A1", "gender": "female", "dob": "2011-03-02", "fatherName": "Ravi",
                        "parentPhone": "9876543210", "apaarStatus": "created", "apaarId": "1234 5678 9012"})
    assert put.status_code == 200 and put.json()["apaarId"] == "123456789012"
    assert w.c.put(f"/api/v1/admin/students/{me}/profile", headers=w.p, json={"apaarId": "12"}).status_code == 422
    after = w.c.get("/api/v1/readiness", headers=w.p).json()
    assert after["ready"] == 1 and after["students"] == [] and after["apaarDone"] == 1
    csv = w.c.get("/api/v1/readiness/export", headers=w.p)
    assert csv.status_code == 200
    lines = csv.text.strip().splitlines()
    assert lines[0].startswith("admission_no,name,class") and "123456789012" in lines[1] and ",yes," in lines[1]
    from academicos.assessment.audit_log import get_audit_log
    from academicos.operations.routes import _cfg
    assert get_audit_log(_cfg.data_root).for_action("readiness_sheet_exported")
    # another school sees nothing of this one, and a teacher or student sees nothing at all
    assert w.c.get("/api/v1/readiness", headers=w.p2).status_code in (200, 404)
    if w.c.get("/api/v1/readiness", headers=w.p2).status_code == 200:
        assert w.c.get("/api/v1/readiness", headers=w.p2).json()["total"] == 0
    for h in (w.t["ana"], w.stu):
        assert w.c.get("/api/v1/readiness", headers=h).status_code == 403
        assert w.c.get("/api/v1/readiness/export", headers=h).status_code == 403
