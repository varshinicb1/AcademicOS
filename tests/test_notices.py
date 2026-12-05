"""School notices / circulars (NOTICE-1). Built on the homework world: 10-A has Asha (s1) and Bhavna (s2),
10-B has Charu (s3); Ana teaches Science to 10-A; p is the principal, p2 another school's."""
from __future__ import annotations

from test_guardians import _h, _parent
from test_homework import w  # noqa: F401 - `w` is a fixture


def _send(w, who=None, **over):
    body = {"opId": "op_notice_0001", "title": "PTM on Saturday", "body": "Parent-teacher meeting, 10 am.",
            "audience": "everyone", **over}
    return w.c.post("/api/v1/notices", json=body, headers=who or w.p)


def _titles(w, who):
    return [i["title"] for i in w.c.get("/api/v1/notifications", headers=who).json()["items"]]


def test_a_notice_reaches_students_parents_and_staff_once_and_is_audited(w):
    from academicos.assessment.audit_log import get_audit_log
    from academicos.curriculum import routes as cr
    mum = _h(_parent(w))
    r = _send(w)
    assert r.status_code == 200, r.text
    assert r.json()["recipients"] >= 3
    assert "PTM on Saturday" in _titles(w, w.s1) and "PTM on Saturday" in _titles(w, mum)
    assert "PTM on Saturday" in _titles(w, w.ana), "staff"
    again = _send(w)
    assert again.json()["id"] == r.json()["id"], "the same opId is the same notice"
    assert _titles(w, w.s1).count("PTM on Saturday") == 1, "a retry notifies nobody twice"
    assert len(get_audit_log(cr._cfg.data_root).for_action("school_notice_sent")) == 1
    assert [n["title"] for n in w.c.get("/api/v1/notices", headers=w.p).json()] == ["PTM on Saturday"]


def test_a_notice_to_one_class_reaches_only_that_class(w):
    r = _send(w, audience="students", sectionId=w.a10)
    assert r.status_code == 200, r.text
    assert "PTM on Saturday" in _titles(w, w.s1)
    assert "PTM on Saturday" not in _titles(w, w.s3), "10-B is not 10-A"
    assert "PTM on Saturday" not in _titles(w, w.ana), "students only"


def test_who_may_send_and_what_is_refused(w):
    assert _send(w, who=w.ana).status_code == 403, "a teacher"
    assert _send(w, who=w.s1).status_code == 403, "a student"
    assert w.c.get("/api/v1/notices", headers=w.s1).status_code == 403
    assert _send(w, who=w.p2, opId="op_notice_0002", audience="students", sectionId=w.a10).status_code == 403, \
        "another school's class"
    assert _send(w, opId="op_notice_0003", audience="staff", sectionId=w.a10).status_code == 422
    assert _send(w, opId="op_notice_0004", body="x" * 601).status_code == 422
    assert _send(w, opId="op_notice_0005", extra="x").status_code == 422, "unknown fields are refused"
    assert w.c.get("/api/v1/notices", headers=w.p).json() == [], "nothing refused was kept"
    assert w.c.get("/api/v1/notices", headers=w.p2).json() == []
