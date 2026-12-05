"""Admission enquiries (ADM-1), on the homework world: p is a principal, p2 another school's, ana a teacher."""
from __future__ import annotations

from test_homework import w  # noqa: F401 - `w` is a fixture

URL = "/api/v1/admissions/enquiries"


def _add(w, who=None, **over):
    body = {"opId": "op_enquiry_001", "childName": "Riya Sharma", "gradeSought": 1, "parentName": "Anil Sharma",
            "parentPhone": "98765 43210", "source": "walk-in", **over}
    return w.c.post(URL, json=body, headers=who or w.p)


def test_an_enquiry_is_recorded_once_moved_along_and_counted(w):
    from academicos.assessment.audit_log import get_audit_log
    from academicos.curriculum import routes as cr
    r = _add(w, nextFollowUp="2000-01-05")
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["status"], e["parentPhone"], e["nextFollowUp"]) == ("new", "9876543210", "2000-01-05")
    assert _add(w).json()["id"] == e["id"], "a retry with the same opId is the same enquiry"
    d = w.c.get(URL, headers=w.p).json()
    assert len(d["enquiries"]) == 1 and d["counts"]["new"] == 1 and d["followUpsDue"] == 1
    p = w.c.patch(f"{URL}/{e['id']}", json={"status": "visited", "nextFollowUp": "2999-01-01"}, headers=w.p)
    assert p.status_code == 200 and p.json()["status"] == "visited", p.text
    d = w.c.get(URL, headers=w.p).json()
    assert d["counts"]["visited"] == 1 and d["counts"]["new"] == 0 and d["followUpsDue"] == 0
    log = get_audit_log(cr._cfg.data_root)
    assert len(log.for_action("admission_enquiry_added")) == 1
    assert "9876543210" not in str(log.for_action("admission_enquiry_added")), "no family details in the audit log"


def test_deleting_erases_it_and_schools_are_separate(w):
    e = _add(w).json()
    assert w.c.get(URL, headers=w.p2).json()["enquiries"] == [], "another school sees none"
    assert w.c.patch(f"{URL}/{e['id']}", json={"status": "lost"}, headers=w.p2).status_code == 404
    assert w.c.delete(f"{URL}/{e['id']}", headers=w.p2).status_code == 404
    assert w.c.delete(f"{URL}/{e['id']}", headers=w.p).json() == {"deleted": True}
    assert w.c.get(URL, headers=w.p).json()["enquiries"] == []
    assert w.c.delete(f"{URL}/{e['id']}", headers=w.p).status_code == 404


def test_who_may_use_it_and_what_is_refused(w):
    assert _add(w, who=w.ana).status_code == 403, "a teacher"
    assert w.c.get(URL, headers=w.s1).status_code == 403, "a student"
    assert _add(w, opId="op_enquiry_002", parentPhone="12345").status_code == 422, "not an Indian mobile"
    assert _add(w, opId="op_enquiry_003", nextFollowUp="soon").status_code == 422
    assert _add(w, opId="op_enquiry_004", gradeSought=13).status_code == 422
    assert _add(w, opId="op_enquiry_005", extra="x").status_code == 422
    assert w.c.get(URL, headers=w.p).json()["enquiries"] == [], "nothing refused was kept"


def test_admitting_makes_a_pin_student_in_the_class_with_the_parent_mobile(w):
    from academicos.assessment.audit_log import get_audit_log
    from academicos.curriculum import routes as cr
    from academicos.operations.routes import store
    e = _add(w).json()
    r = w.c.post(f"{URL}/{e['id']}/admit", json={"sectionId": w.a10, "admissionNo": "A-2027-01"}, headers=w.p)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["enquiry"]["status"] == "admitted" and len(d["pin"]) == 8 and d["login"].startswith("a-2027-01@students.")
    assert [x for x in cr._require().enrollments_for_section(w.a10) if x.student_id == d["studentId"]], "in 10-A"
    prof = store().student_profile("school_1", d["studentId"])
    assert (prof["admission_no"], prof["parent_phone"]) == ("A-2027-01", "9876543210")
    signin = w.c.post("/api/v1/auth/login", json={"email": d["login"], "password": d["pin"]})
    assert signin.status_code == 200, signin.text
    assert d["pin"] not in str(get_audit_log(cr._cfg.data_root).for_action("admission_enquiry_admitted"))


def test_admitting_twice_a_taken_number_or_a_strangers_class_makes_nothing(w):
    e1, e2 = _add(w).json(), _add(w, opId="op_enquiry_002", childName="Dev").json()
    ok = w.c.post(f"{URL}/{e1['id']}/admit", json={"sectionId": w.a10, "admissionNo": "A1"}, headers=w.p)
    assert ok.status_code == 200
    again = w.c.post(f"{URL}/{e1['id']}/admit", json={"sectionId": w.a10, "admissionNo": "A9"}, headers=w.p)
    assert again.status_code == 409, "already admitted"
    taken = w.c.post(f"{URL}/{e2['id']}/admit", json={"sectionId": w.a10, "admissionNo": "A1"}, headers=w.p)
    assert taken.status_code == 409, "the number is in use"
    assert w.c.post(f"{URL}/{e2['id']}/admit", json={"sectionId": w.a10, "admissionNo": "A2"}, headers=w.p2).status_code == 404
    other = w.c.post(f"{URL}/{e2['id']}/admit", json={"sectionId": "sec_nobody", "admissionNo": "A2"}, headers=w.p)
    assert other.status_code == 404
    assert w.c.post(f"{URL}/{e2['id']}/admit", json={"sectionId": w.a10, "admissionNo": "A2"}, headers=w.ana).status_code == 403
    assert w.c.get(URL, headers=w.p).json()["counts"]["admitted"] == 1
