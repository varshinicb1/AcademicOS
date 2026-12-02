"""HPC-1: the Holistic Progress Card (operations/hpc.py, hpc_routes.py). Built on test_report_cards.rc:
10-A has Asha (s1) and Bhavna (s2), consent on record for both; Ana is not 10-A's class teacher until made so."""
from __future__ import annotations

import pytest

from academicos.operations import hpc
from test_guardians import _h, _parent
from test_homework import w  # noqa: F401 - `w` is a fixture
from test_report_cards import rc  # noqa: F401 - `rc` is a fixture

# Stand-in competencies for the tests only. The product ships none (hpc.py).
ITEMS = [{"area": "Area one", "competency": "Test competency alpha"},
         {"area": "Area one", "competency": "Test competency beta"}]


def _framework(rc, stage="secondary", items=ITEMS):
    return rc.c.put(f"/api/v1/hpc/framework/{stage}", json={"competencies": items}, headers=rc.p)


def _ids(rc):
    return [c["id"] for c in rc.c.get("/api/v1/hpc/framework", headers=rc.p).json()["stages"]["secondary"]]


def _class_teacher(rc):
    rc.store.update_section(rc.a10, class_teacher_id=rc.store.allocation_for(rc.a10, rc.sci10).teacher_id)


def test_stages_follow_the_5_3_3_4_structure():
    assert [hpc.stage_for_grade(g) for g in (-2, 0, 2, 3, 5, 6, 8, 9, 12)] == [
        "foundational", "foundational", "foundational", "preparatory", "preparatory", "middle", "middle",
        "secondary", "secondary"]


def test_with_no_framework_the_card_says_so_and_invents_nothing(rc):
    card = rc.c.get(f"/api/v1/hpc/students/{rc.ids['s1']}", headers=rc.p).json()
    assert card["frameworkLoaded"] is False and card["rows"] == [] and "official" in card["note"]
    assert rc.c.get("/api/v1/hpc/framework", headers=rc.p).json()["stages"]["secondary"] == []


def test_only_the_principal_loads_the_framework_and_a_repeat_is_refused(rc):
    assert rc.c.put("/api/v1/hpc/framework/secondary", json={"competencies": ITEMS}, headers=rc.ana).status_code == 403
    assert _framework(rc, items=ITEMS + [ITEMS[0]]).status_code == 422
    assert _framework(rc, stage="nonsense").status_code == 422
    ok = _framework(rc)
    assert ok.status_code == 200 and len(ok.json()["stages"]["secondary"]) == 2
    assert rc.c.get("/api/v1/hpc/framework", headers=rc.ana).status_code == 200  # staff may read it


def test_the_class_teacher_records_levels_and_the_card_shows_every_viewpoint(rc):
    _framework(rc)
    _class_teacher(rc)
    a, b = _ids(rc)
    s1 = rc.ids["s1"]
    r = rc.c.put(f"/api/v1/hpc/sections/{rc.a10}/entries", headers=rc.ana, json={
        "entries": [{"studentId": s1, "competencyId": a, "level": "progressing", "note": " keeps  trying "}],
        "teacherReflections": [{"studentId": s1, "text": "A thoughtful term."}]})
    assert r.status_code == 200, r.text
    sheet = {s["name"]: s for s in r.json()["students"]}
    assert sheet["Asha"]["entries"][a] == {"level": "progressing", "note": "keeps trying"}
    assert sheet["Asha"]["teacherReflection"] == "A thoughtful term." and sheet["Bhavna"]["entries"] == {}
    own = rc.c.put(f"/api/v1/hpc/students/{s1}/mine", headers=rc.s1, json={
        "entries": [{"studentId": s1, "competencyId": a, "level": "proficient"}], "reflection": "I like science."})
    assert own.status_code == 200, own.text
    mum = _h(_parent(rc))
    fam = rc.c.put(f"/api/v1/hpc/students/{s1}/mine", headers=mum, json={
        "entries": [{"studentId": s1, "competencyId": b, "level": "beginner"}]})
    assert fam.status_code == 200
    card = rc.c.get(f"/api/v1/hpc/students/{s1}", headers=mum).json()
    row = {r["competency"]: r for r in card["rows"]}["Test competency alpha"]
    assert row["views"]["teacher"]["level"] == "progressing" and row["views"]["self"]["level"] == "proficient"
    assert card["rows"][1]["views"]["parent"]["level"] == "beginner"
    assert card["reflections"] == {"teacher": "A thoughtful term.", "self": "I like science."}
    assert card["stage"] == "secondary" and card["section"] == "10-A"


def test_an_empty_level_removes_an_entry(rc):
    _framework(rc)
    _class_teacher(rc)
    a, _ = _ids(rc)
    s1 = rc.ids["s1"]
    url = f"/api/v1/hpc/sections/{rc.a10}/entries"
    rc.c.put(url, headers=rc.ana, json={"entries": [{"studentId": s1, "competencyId": a, "level": "beginner"}]})
    r = rc.c.put(url, headers=rc.ana, json={"entries": [{"studentId": s1, "competencyId": a, "level": ""}]})
    assert r.json()["students"][0]["entries"] == {}


def test_bad_batches_are_refused_whole(rc):
    _framework(rc)
    _class_teacher(rc)
    a, _ = _ids(rc)
    s1, s3 = rc.ids["s1"], rc.ids["s3"]  # s3 is in 10-B
    url = f"/api/v1/hpc/sections/{rc.a10}/entries"
    good = {"studentId": s1, "competencyId": a, "level": "beginner"}
    assert rc.c.put(url, headers=rc.ana, json={"entries": [good, {**good, "studentId": s3}]}).status_code == 422
    assert rc.c.put(url, headers=rc.ana, json={"entries": [good, {**good, "competencyId": "hpc_nope"}]}).status_code == 422
    assert rc.c.put(url, headers=rc.ana, json={"entries": [{**good, "level": "excellent"}]}).status_code == 422
    assert rc.c.get(f"/api/v1/hpc/sections/{rc.a10}", headers=rc.ana).json()["students"][0]["entries"] == {}


def test_who_may_write_and_read(rc):
    _framework(rc)
    a, _ = _ids(rc)
    s1, s2 = rc.ids["s1"], rc.ids["s2"]
    entry = {"entries": [{"studentId": s1, "competencyId": a, "level": "beginner"}]}
    # Ana is not 10-A's class teacher yet, a student cannot write the teacher's part, a teacher cannot write "mine"
    assert rc.c.put(f"/api/v1/hpc/sections/{rc.a10}/entries", headers=rc.ana, json=entry).status_code == 403
    assert rc.c.put(f"/api/v1/hpc/sections/{rc.a10}/entries", headers=rc.s1, json=entry).status_code == 403
    assert rc.c.put(f"/api/v1/hpc/students/{s1}/mine", headers=rc.ana, json=entry).status_code == 403
    # a student writes only their own, a parent only their own child's
    assert rc.c.put(f"/api/v1/hpc/students/{s2}/mine", headers=rc.s1,
                    json={"entries": [{**entry["entries"][0], "studentId": s2}]}).status_code == 403
    mum = _h(_parent(rc))
    assert rc.c.put(f"/api/v1/hpc/students/{s2}/mine", headers=mum,
                    json={"entries": [{**entry["entries"][0], "studentId": s2}]}).status_code == 403
    assert rc.c.get(f"/api/v1/hpc/students/{s2}", headers=mum).status_code == 403
    assert rc.c.get(f"/api/v1/hpc/students/{s1}", headers=rc.s1).status_code == 200
    assert rc.c.get(f"/api/v1/hpc/students/{s1}", headers=rc.p2).status_code == 403
    assert rc.c.get(f"/api/v1/hpc/sections/{rc.a10}", headers=rc.s1).status_code == 403
    # the entry a student writes about a classmate is refused
    assert rc.c.put(f"/api/v1/hpc/students/{s1}/mine", headers=rc.s1,
                    json={"entries": [{**entry["entries"][0], "studentId": s2}]}).status_code == 422


def test_no_consent_no_entry(rc):
    from academicos.assessment.consent import get_consent_store
    from academicos.curriculum import routes as cr
    _framework(rc)
    _class_teacher(rc)
    a, _ = _ids(rc)
    s1 = rc.ids["s1"]
    get_consent_store(cr._cfg.data_root).revoke_consent("school_1", s1, revoked_by="principal")
    r = rc.c.put(f"/api/v1/hpc/sections/{rc.a10}/entries", headers=rc.ana,
                 json={"entries": [{"studentId": s1, "competencyId": a, "level": "beginner"}]})
    assert r.status_code in (403, 409), r.text
    own = rc.c.put(f"/api/v1/hpc/students/{s1}/mine", headers=rc.s1, json={"reflection": "hello"})
    assert own.status_code in (403, 409), own.text


def test_reads_are_logged_and_removing_a_competency_takes_its_entries(rc):
    from academicos.assessment.audit_log import get_audit_log
    from academicos.curriculum import routes as cr
    _framework(rc)
    _class_teacher(rc)
    a, b = _ids(rc)
    s1 = rc.ids["s1"]
    rc.c.put(f"/api/v1/hpc/sections/{rc.a10}/entries", headers=rc.ana,
             json={"entries": [{"studentId": s1, "competencyId": a, "level": "beginner"}]})
    rc.c.get(f"/api/v1/hpc/students/{s1}", headers=rc.p)
    log = get_audit_log(cr._cfg.data_root)
    assert log.for_action("hpc_entries_saved")
    # re-saving the list keeps the entry; dropping the competency drops it
    _framework(rc)
    assert rc.c.get(f"/api/v1/hpc/sections/{rc.a10}", headers=rc.ana).json()["students"][0]["entries"].get(a)
    _framework(rc, items=[ITEMS[1]])
    assert rc.c.get(f"/api/v1/hpc/sections/{rc.a10}", headers=rc.ana).json()["students"][0]["entries"] == {}
    assert log.for_action("hpc_framework_saved")[0]["details"]["removed"] == 1


def test_new_tables_are_classed_for_erasure():
    import re
    from academicos.operations import forget
    from academicos.operations.store import OperationsStore
    tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", OperationsStore.schema()))
    for t in ("hpc_competencies", "hpc_entries", "hpc_reflection_notes"):
        assert t in tables and (t in forget.ERASED or t in forget.KEPT)
