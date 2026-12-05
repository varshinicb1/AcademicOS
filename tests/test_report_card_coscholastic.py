"""Co-scholastic A-E grades on the report card (EX-8, India fit). Built on test_report_cards.rc."""
from __future__ import annotations

from test_homework import w  # noqa: F401 - `w` is a fixture
from test_report_cards import _card, rc  # noqa: F401 - `rc` is a fixture


def _url(rc):
    return f"/api/v1/report-cards/sections/{rc.a10}/coscholastic"


def test_grades_are_saved_for_the_term_shown_on_the_card_and_its_pdf_and_audited(rc, tmp_path):
    import fitz
    from academicos.assessment.audit_log import get_audit_log
    from academicos.curriculum import routes as cr
    s1 = rc.ids["s1"]
    d = rc.c.get(_url(rc), headers=rc.p).json()
    assert d["areas"] == ["Work education", "Art education", "Health and physical education", "Discipline"]
    assert d["gradeScale"] == ["A", "B", "C", "D", "E"]
    assert [r["grades"] for r in d["rows"]] == [{}, {}]
    assert _card(rc, rc.p).json()["coscholastic"] == {}
    r = rc.c.put(_url(rc), headers=rc.p, json={"entries": [
        {"studentId": s1, "grades": {"Art education": "A", "Discipline": "B"}}]})
    assert r.status_code == 200, r.text
    assert _card(rc, rc.p).json()["coscholastic"] == {"Art education": "A", "Discipline": "B"}
    assert _card(rc, rc.s1).json()["coscholastic"]["Discipline"] == "B", "the student sees their own"
    assert len(get_audit_log(cr._cfg.data_root).for_action("report_card_coscholastic_saved")) == 1
    rc.c.put(_url(rc), headers=rc.p, json={"entries": [{"studentId": s1, "grades": {"Discipline": ""}}]})
    assert _card(rc, rc.p).json()["coscholastic"] == {"Art education": "A"}, "an empty grade removes the area"
    pdf = rc.c.get(f"/api/v1/report-cards/students/{s1}/pdf", headers=rc.p)
    path = tmp_path / "c.pdf"
    path.write_bytes(pdf.content)
    text = "".join(p.get_text() for p in fitz.open(path))
    assert "Art education: A" in text


def test_a_bad_area_a_bad_grade_or_a_stranger_refuses_the_whole_batch(rc):
    s1, s3 = rc.ids["s1"], rc.ids["s3"]
    for body in ({"entries": [{"studentId": s1, "grades": {"Cooking": "A"}}]},
                 {"entries": [{"studentId": s1, "grades": {"Discipline": "F"}}]},
                 {"entries": [{"studentId": s1, "grades": {"Discipline": "A"}}, {"studentId": s3, "grades": {"Discipline": "A"}}]}):
        assert rc.c.put(_url(rc), headers=rc.p, json=body).status_code == 422, body
    assert _card(rc, rc.p).json()["coscholastic"] == {}, "nothing landed"


def test_who_may_read_and_write_coscholastic_grades(rc):
    body = {"entries": [{"studentId": rc.ids["s1"], "grades": {"Discipline": "A"}}]}
    assert rc.c.put(_url(rc), headers=rc.ana, json=body).status_code == 403, "not the class teacher"
    assert rc.c.get(_url(rc), headers=rc.s1).status_code == 403, "a student"
    assert rc.c.put(_url(rc), headers=rc.p2, json=body).status_code in (403, 404), "another school"
    rc.store.update_section(rc.a10, class_teacher_id=rc.store.allocation_for(rc.a10, rc.sci10).teacher_id)
    assert rc.c.put(_url(rc), headers=rc.ana, json=body).status_code == 200, "the class teacher"
