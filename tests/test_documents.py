"""DOC-1: verifiable school documents (operations/documents.py, documents_routes.py). Built on
test_report_cards.rc (10-A: Asha s1, Bhavna s2; consent on record; Term 1 marks)."""
from __future__ import annotations

import hashlib

from academicos.operations import documents as docs
from test_homework import w  # noqa: F401 - `w` is a fixture
from test_report_cards import rc  # noqa: F401 - `rc` is a fixture


def _issue(rc, kind="bonafide", student="s1", headers=None, **extra):
    return rc.c.post("/api/v1/documents", json={"kind": kind, "studentId": rc.ids[student], **extra},
                     headers=headers or rc.p)


def test_codes_are_readable_and_normalised():
    c = docs.new_code()
    assert len(c) == 14 and c.count("-") == 2 and not set(c) & set("01OI")
    assert docs.normalise_code(c.lower().replace("-", " ")) == c
    assert docs.normalise_code("short") == ""
    assert docs.short_name("Asha Rao Kumar") == "Asha K." and docs.short_name("Asha") == "Asha"


def test_a_bonafide_is_numbered_coded_and_hashed_over_what_it_states(rc):
    r = _issue(rc)
    assert r.status_code == 201, r.text
    d = r.json()
    assert (d["kind"], d["number"], d["status"], d["pushedTo"]) == ("bonafide", 1, "valid", "")
    from academicos.operations.routes import store
    row = store().document("school_1", d["id"])
    assert hashlib.sha256(row["facts_json"].encode()).hexdigest() == d["factsSha256"]
    assert '"studentName":"Asha"' in row["facts_json"] and "dob" not in row["facts_json"].lower()
    assert _issue(rc, student="s2").json()["number"] == 2
    assert _issue(rc, kind="report_card").json()["number"] == 1  # a separate sequence per kind


def test_anyone_with_the_code_can_verify_and_learns_little(rc):
    code = _issue(rc).json()["code"]
    v = rc.c.get(f"/api/v1/verify/{code}")  # no sign-in
    assert v.status_code == 200
    body = v.json()
    assert body["valid"] is True and body["status"] == "valid" and body["student"] == "Asha"
    assert body["title"] == "Bonafide certificate" and body["number"] == 1
    text = v.text.lower()
    assert "dob" not in text and "birth" not in text and "admission" not in text and "marks" not in text
    assert rc.c.get(f"/api/v1/verify/{code.lower().replace('-', '')}").json()["valid"] is True
    unknown = rc.c.get("/api/v1/verify/ZZZZ-ZZZZ-ZZZZ").json()
    assert unknown == {"valid": False, "status": "unknown", "kind": None, "title": None, "school": None,
                       "number": None, "issuedOn": None, "student": None, "revokedOn": None, "note": unknown["note"]}


def test_a_revoked_document_stops_verifying_and_its_reason_is_kept(rc):
    d = _issue(rc).json()
    url = f"/api/v1/documents/{d['id']}/revoke"
    assert rc.c.post(url, json={"reason": "x"}, headers=rc.p).status_code == 422
    r = rc.c.post(url, json={"reason": "issued to the wrong student"}, headers=rc.p)
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    assert rc.c.post(url, json={"reason": "again please"}, headers=rc.p).status_code == 409
    v = rc.c.get(f"/api/v1/verify/{d['code']}").json()
    assert v["valid"] is False and v["status"] == "revoked" and v["revokedOn"]
    from academicos.assessment.audit_log import get_audit_log
    from academicos.curriculum import routes as cr
    assert get_audit_log(cr._cfg.data_root).for_action("document_revoked")


def test_a_report_card_carries_the_marks_and_needs_consent(rc):
    from academicos.assessment.consent import get_consent_store
    from academicos.curriculum import routes as cr
    r = _issue(rc, kind="report_card", termId=rc.term)
    assert r.status_code == 201, r.text
    from academicos.operations.routes import store
    facts = store().document("school_1", r.json()["id"])["facts_json"]
    assert '"band":"B1"' in facts and "Mathematics" in facts
    get_consent_store(cr._cfg.data_root).revoke_consent("school_1", rc.ids["s1"], revoked_by="principal")
    assert _issue(rc, kind="report_card", termId=rc.term).status_code in (403, 409)
    assert _issue(rc, kind="bonafide").status_code == 201  # a bonafide reads no marks


def test_the_pdf_prints_the_code_and_the_facts(rc, tmp_path):
    import fitz
    d = _issue(rc).json()
    pdf = rc.c.get(f"/api/v1/documents/{d['id']}/pdf", headers=rc.p)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    (tmp_path / "d.pdf").write_bytes(pdf.content)
    with fitz.open(str(tmp_path / "d.pdf")) as doc:
        text = doc[0].get_text()
    assert d["code"] in text and "Asha" in text and "bonafide student" in text
    rc_pdf = rc.c.get(f"/api/v1/documents/{_issue(rc, kind='report_card', termId=rc.term).json()['id']}/pdf",
                      headers=rc.p)
    assert rc_pdf.status_code == 200


def test_roles_and_schools_are_separate(rc):
    d = _issue(rc).json()
    for h in (rc.ana, rc.s1):
        assert _issue(rc, headers=h).status_code == 403
        assert rc.c.get("/api/v1/documents", headers=h).status_code == 403
    assert rc.c.get("/api/v1/documents", headers=rc.p2).json() == []
    assert rc.c.get(f"/api/v1/documents/{d['id']}/pdf", headers=rc.p2).status_code == 404
    assert rc.c.post(f"/api/v1/documents/{d['id']}/revoke", json={"reason": "not yours"},
                     headers=rc.p2).status_code == 404
    assert _issue(rc, student="s3", headers=rc.p2).status_code == 404  # another school's student
    assert [x["id"] for x in rc.c.get("/api/v1/documents", headers=rc.p).json()] == [d["id"]]


def test_erasing_a_student_removes_their_documents():
    import re
    from academicos.operations import forget
    from academicos.operations.store import OperationsStore
    assert "issued_documents" in set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", OperationsStore.schema()))
    assert "issued_documents" in forget.ERASED


def test_the_public_check_is_rate_limited(rc, monkeypatch):
    monkeypatch.setenv("ACOS_TEST_RATE_LIMIT", "1")
    from academicos.operations.documents_routes import verify_limiter
    verify_limiter.reset()
    codes = [rc.c.get("/api/v1/verify/AAAA-AAAA-AAAA").status_code for _ in range(35)]
    assert codes[:30] == [200] * 30 and 429 in codes[30:]
    verify_limiter.reset()
