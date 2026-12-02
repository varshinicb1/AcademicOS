"""ONB-1 and ONB-2: the onboarding wizard's answers and readiness, and the upload harness.

A school gives us files from machines we do not control, so the harness is tested on what goes wrong:
a file that lies about its type, macros, zip bombs, PDFs that run scripts, an Excel that mangled a phone
number, a row that fails halfway, the same file twice, two presses of Apply at once. What a row does is
the planners' job (tests/test_bulk_import.py); here it is the files and the flow around them.
"""
from __future__ import annotations

import base64
import io
import struct
import zipfile
import zlib

import pytest

from academicos.operations import onboarding as ob
from academicos.operations import upload_harness as uh
from academicos.operations.xlsx import workbook

from test_homework import w  # noqa: F401 - `w` is a fixture

API = "/api/v1/admin/onboarding"


def _png(width: int = 8, height: int = 8) -> bytes:
    raw = b"".join(b"\x00" + b"\x20\x60\xa0" * width for _ in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _png_claiming(width: int, height: int) -> bytes:
    """A tiny file whose header claims a huge image: what a decompression bomb looks like."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr
            + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr)))


def _pdf(extra: bytes = b"") -> bytes:
    return b"%PDF-1.4\n1 0 obj<</Type/Catalog" + extra + b">>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def _send(w, kind, name, data: bytes, who=None, **extra):
    body = {"kind": kind, "filename": name, "contentBase64": base64.b64encode(data).decode(), **extra}
    return w.c.post(f"{API}/uploads", json=body, headers=who or w.p)


def _csv(w, kind, text, name=None, **extra):
    return _send(w, kind, name or f"{kind}.csv", text.encode(), **extra)


# ---------------------------------------------------------------- the file checks (pure)

def test_a_file_is_what_its_bytes_say_not_what_its_name_says():
    with pytest.raises(uh.UploadRefused) as e:
        uh.detect(b"MZ\x90\x00 program", "marks.pdf", ("pdf",))
    assert e.value.code == "program"
    d = uh.detect(_pdf(), "scan.txt", ("pdf",))
    assert d.family == "pdf" and "name ends in .txt" in d.notes[0]
    with pytest.raises(uh.UploadRefused, match="takes CSV or Excel"):
        uh.detect(_pdf(), "students.csv", ("csv", "xlsx"))
    with pytest.raises(uh.UploadRefused) as e:
        uh.detect(b"", "x.csv", ("csv",))
    assert e.value.code == "empty"


@pytest.mark.parametrize("data,name,code", [
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 20, "old.xls", "legacy_office"),
    (b"PK\x03\x04", "book.xlsm", "macro"),
    (b'<svg xmlns="x"><script/></svg>', "logo.svg", "svg"),
])
def test_legacy_macro_and_svg_files_are_refused_with_a_way_forward(data, name, code):
    with pytest.raises(uh.UploadRefused) as e:
        uh.detect(data, name, ("csv", "xlsx", "png"))
    assert e.value.code == code and ("Save As" in str(e.value) or "PNG" in str(e.value))


def _zip(parts: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in parts.items():
            z.writestr(n, b)
    return buf.getvalue()


def test_a_workbook_with_macros_a_bomb_or_a_bad_path_is_refused():
    d = uh.Detected("xlsx", uh.FAMILY_TYPES["xlsx"], "xlsx")
    for parts, code in (({"xl/workbook.xml": b"<x/>", "xl/vbaProject.bin": b"x"}, "macro"),
                        ({"xl/workbook.xml": b"<x/>", "../evil": b"x"}, "zip_path"),
                        ({"xl/workbook.xml": b"<x/>", "xl/big.xml": b"0" * 3_000_000}, "zip_bomb"),
                        ({"hello.txt": b"x"}, "bad_zip")):
        with pytest.raises(uh.UploadRefused) as e:
            uh.check_safe(_zip(parts), d)
        assert e.value.code == code, parts.keys()
    ok = workbook([("s", [["name", "email"], ["A", "a@b.co"]])])
    assert uh.check_safe(ok, d).scanned == "structural"


def test_pdfs_that_run_code_or_hide_files_or_are_cut_off_are_refused():
    d = uh.Detected("pdf", "application/pdf", "pdf")
    assert uh.check_safe(_pdf(), d).scanned == "structural"
    for data, code in ((_pdf(b"/OpenAction<</S/JavaScript/JS(app.alert(1))>>"), "pdf_active"),
                       (_pdf(b"/Names<</EmbeddedFiles 2 0 R>>/EmbeddedFile"), "pdf_active"),
                       (_pdf(b"/Encrypt 5 0 R"), "pdf_encrypted"),
                       (b"%PDF-1.4\n1 0 obj<<>>endobj", "pdf_truncated")):
        with pytest.raises(uh.UploadRefused) as e:
            uh.check_safe(data, d)
        assert e.value.code == code


def test_images_are_decoded_for_size_and_the_antivirus_test_file_is_blocked():
    png = uh.Detected("png", "image/png", "png")
    assert uh.check_safe(_png(120, 120), png).warnings == []
    assert "blurred" in uh.check_safe(_png(8, 8), png).warnings[0]
    with pytest.raises(uh.UploadRefused) as e:
        uh.check_safe(_png_claiming(50_000, 50_000), png)      # a bomb: tiny file, declared 2.5 gigapixels
    assert e.value.code == "image_huge"
    with pytest.raises(uh.UploadRefused) as e:
        uh.check_safe(_png()[:30], png)
    assert e.value.code in ("image_unreadable",)
    with pytest.raises(uh.UploadRefused) as e:
        uh.check_safe(b"a,b\n" + uh.EICAR, uh.Detected("csv", "text/csv", "csv"))
    assert e.value.code == "virus"
    with pytest.raises(uh.UploadRefused) as e:
        uh.check_safe(b"a" * (uh.MAX_SHEET_BYTES + 1), uh.Detected("csv", "text/csv", "csv"))
    assert e.value.code == "too_large" and "MB" in str(e.value)


def test_a_required_scanner_that_is_missing_refuses_rather_than_passes(monkeypatch):
    monkeypatch.setenv("ACOS_UPLOAD_SCAN", "required")
    with pytest.raises(uh.UploadRefused) as e:
        uh.check_safe(b"a,b\n1,2\n", uh.Detected("csv", "text/csv", "csv"))
    assert e.value.code == "scanner_missing"
    monkeypatch.setenv("ACOS_CLAMD_HOST", "127.0.0.1")
    monkeypatch.setenv("ACOS_CLAMD_PORT", "1")               # nothing listens
    with pytest.raises(uh.UploadRefused) as e:
        uh.check_safe(b"a,b\n1,2\n", uh.Detected("csv", "text/csv", "csv"))
    assert e.value.code == "scanner_down"
    monkeypatch.setenv("ACOS_UPLOAD_SCAN", "optional")
    assert "did not answer" in uh.check_safe(b"a,b\n1,2\n", uh.Detected("csv", "text/csv", "csv")).warnings[0]


def test_csv_encodings_delimiters_and_excels_damage_are_read():
    rows, notes = uh.table_rows("﻿name;phone\nRaj;9.87E+09\nMeena;N/A\n".encode("utf-8"), "csv")
    assert rows == [["name", "phone"], ["Raj", "9870000000"], ["Meena", ""]] and "separated by ';'" in notes[0]
    rows, notes = uh.table_rows("name,city\nZoë,Pune\n".encode("utf-16"), "csv")
    assert rows[1] == ["Zoë", "Pune"] and "UTF-16" in notes[0]
    rows, notes = uh.table_rows("name\nJosé\n".encode("cp1252"), "csv")
    assert rows[1] == ["José"] and "Windows-1252" in notes[0]
    rows, _ = uh.table_rows(b"name\tclass\nA\t10\xc2\xa0\n", "csv")
    assert rows[1] == ["A", "10"]


def test_header_names_schools_use_are_read_and_the_rest_are_reported():
    header, renamed, unknown = uh.map_header(["Student Name", "Class", "Division", "Mobile No", "Emial"],
                                             ["name", "email", "grade", "section"],
                                             {"name": ("student_name",), "grade": ("class",), "section": ("division",)})
    assert header[:3] == ["name", "grade", "section"] and len(renamed) == 3
    assert "column 'Mobile No' was not used" in unknown[0]
    assert "did you mean 'email'" in unknown[1]


# ---------------------------------------------------------------- answers and readiness (pure)

def test_answers_are_checked_per_field_and_unknown_ones_are_refused():
    with pytest.raises(ob.AnswersRefused) as e:
        ob.validate_answers("school", {"name": "", "pin": "12", "email": "nope", "board": "x", "bogus": 1})
    assert set(e.value.errors) == {"name", "pin", "email", "board", "bogus"}
    ok = ob.validate_answers("school", {"name": "  Sunrise   School ", "board": "icse", "pin": "560001",
                                        "medium": ["English", "English", "Hindi"]})
    assert ok["name"] == "Sunrise School" and ok["medium"] == ["English", "Hindi"] and ok["school_type"] == "coed"
    # a field that is hidden by another answer is neither required nor kept
    assert "board_other" not in ok
    assert "board_other" in ob.validate_answers("school", {"name": "S", "board": "other", "board_other": "Waldorf"})
    with pytest.raises(ob.AnswersRefused):
        ob.validate_answers("structure", {"grades": [], "sections_each": 99})


def test_setup_follows_the_answers_for_any_year_term_count_and_week():
    from datetime import date
    s = {"year_start_month": "6", "terms": "3", "grades": ["3", "1"], "sections_each": 3,
         "working_days": ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday"], "alt_saturdays": True,
         "day_starts": "07:45", "periods": 7, "period_minutes": 35, "break_after": 3, "break_minutes": 15}
    a = ob.setup_arguments(s, {"board": "icse"}, date(2026, 12, 1))
    assert (a["start_date"], a["end_date"], a["year_label_"]) == ("2026-06-01", "2027-05-31", "2026-27")
    assert [(t.start_date, t.end_date) for t in a["terms"]] == [("2026-06-01", "2026-09-30"), ("2026-10-01", "2027-01-31"),
                                                                 ("2027-02-01", "2027-05-31")]
    assert [(c.grade, c.sections) for c in a["classes"]] == [(1, ["A", "B", "C"]), (3, ["A", "B", "C"])]
    assert a["weekly_off_days"] == ["sunday"] and a["alternate_saturday_rule"] == "second_fourth"
    assert a["seed_syllabus"] is False and a["bell"].periods == 7
    jan = ob.setup_arguments({**s, "year_start_month": "1", "terms": "1"}, {}, date(2026, 12, 1))
    assert (jan["year_label_"], jan["start_date"], jan["seed_syllabus"], len(jan["terms"])) == ("2026", "2026-01-01", True, 1)


# ---------------------------------------------------------------- the wizard, through the API

def test_the_overview_lists_every_step_and_what_blocks_going_live(w):
    r = w.c.get(API, headers=w.p)
    assert r.status_code == 200, r.text
    o = r.json()
    assert [s["key"] for s in o["sections"]] == [s.key for s in ob.SECTIONS]
    school = next(s for s in o["sections"] if s["key"] == "school")
    assert next(f for f in school["fields"] if f["key"] == "board")["choices"][0] == {"value": "cbse", "label": "CBSE"}
    assert o["readyToLaunch"] is False and "school.name" in o["blockers"] and "privacy.agreement" in o["blockers"]
    assert w.c.post(f"{API}/launch", headers=w.p).status_code == 409
    sms = next(i for i in o["items"] if i["key"] == "operator.sms")
    assert sms["owner"] == "operator" and not sms["done"]               # the operator's, never asked of the school
    assert w.c.get(API, headers=w.ana).status_code == 403                # staff other than the principal
    assert w.c.get(API, headers=w.s1).status_code == 403


def test_saving_the_school_step_sets_the_papers_name_and_board_line(w):
    r = w.c.put(f"{API}/sections/school", headers=w.p, json={"answers": {
        "name": "Sunrise Public School", "address": "12 MG Road", "city": "Pune", "state": "Maharashtra",
        "pin": "411001", "board": "icse", "affiliation_no": "1234567"}, "baseVersion": 0})
    assert r.status_code == 200 and r.json()["version"] == 1, r.text
    p = w.c.get("/api/v1/curriculum/school-profile", headers=w.p).json()
    assert p["name"] == "Sunrise Public School" and p["affiliation"] == "ICSE / ISC Affiliation No. 1234567"
    assert p["address"] == "12 MG Road, Pune, Maharashtra - 411001"
    bad = w.c.put(f"{API}/sections/school", headers=w.p, json={"answers": {"name": "Default CBSE Template",
                                                                          "board": "cbse"}, "baseVersion": 1})
    assert bad.status_code == 422 and "placeholder" in bad.json()["detail"]["fields"]["name"]
    stale = w.c.put(f"{API}/sections/school", headers=w.p, json={"answers": {"name": "Other", "board": "cbse"},
                                                                 "baseVersion": 0})
    assert stale.status_code == 409 and "reload" in stale.json()["detail"]
    again = w.c.get(API, headers=w.p).json()
    school = next(s for s in again["sections"] if s["key"] == "school")
    assert school["version"] == 1 and school["answers"]["city"] == "Pune"
    assert "school.name" not in again["blockers"]
    assert w.c.put(f"{API}/sections/launch", headers=w.p, json={"answers": {}}).status_code == 404
    assert w.c.put(f"{API}/sections/school", headers=w.p2, json={"answers": {"name": "Other School", "board": "cbse"}}
                   ).status_code == 200                                   # another school's own answers
    assert w.c.get("/api/v1/curriculum/school-profile", headers=w.p).json()["name"] == "Sunrise Public School"


def test_setup_makes_a_non_cbse_school_without_borrowing_cbse_subjects(w):
    assert w.c.post(f"{API}/setup", headers=w.p2).status_code == 409        # nothing answered yet
    w.c.put(f"{API}/sections/school", headers=w.p2, json={"answers": {"name": "Lakeview", "board": "ib"}})
    saved = w.c.put(f"{API}/sections/structure", headers=w.p2, json={"answers": {
        "year_start_month": "4", "terms": "3", "grades": ["9", "10"], "sections_each": 2,
        "working_days": ["monday", "tuesday", "wednesday", "thursday", "friday"], "day_starts": "08:30",
        "periods": 6, "period_minutes": 45, "break_after": 3, "break_minutes": 20}})
    assert saved.status_code == 200, saved.text
    r = w.c.post(f"{API}/setup", headers=w.p2)
    assert r.status_code == 200, r.text
    assert any("Class 9" in c and "0 subjects" in c for c in r.json()["created"])
    store = w.store
    year = store.academic_years_for_school("school_2")[0]
    assert len(store.terms_for_year(year.id)) == 3
    grades = store.grades_for_year(year.id)
    assert sorted(g.number for g in grades) == [9, 10] and all(len(store.sections_for_grade(g.id)) == 2 for g in grades)
    assert not any(store.subjects_for_grade(g.id) for g in grades)          # the school adds its own
    assert set(store.get_calendar_for_year(year.id).weekly_off_days) == {"saturday", "sunday"}
    again = w.c.post(f"{API}/setup", headers=w.p2).json()
    assert again["created"] == [] and again["alreadyExisted"]               # pressing it again adds nothing


def test_a_non_required_item_can_be_set_aside_but_a_required_one_cannot(w):
    assert w.c.post(f"{API}/items/school.name/skip", headers=w.p, json={}).status_code == 422
    assert w.c.post(f"{API}/items/nope/skip", headers=w.p, json={}).status_code == 404
    r = w.c.post(f"{API}/items/school.logo/skip", headers=w.p, json={})
    assert r.status_code == 200 and r.json()["skipped"] is True
    items = {i["key"]: i for i in w.c.get(API, headers=w.p).json()["items"]}
    assert items["school.logo"]["skipped"] is True
    assert w.c.post(f"{API}/items/school.logo/skip", headers=w.p, json={"skipped": False}).json()["skipped"] is False


# ---------------------------------------------------------------- the harness, through the API

def test_templates_come_as_csv_and_as_excel_with_a_how_to_sheet(w):
    t = w.c.get(f"{API}/templates/students?format=csv", headers=w.p)
    assert t.text.splitlines()[0].startswith("name,email,grade,section,admission_no,gender")
    x = w.c.get(f"{API}/templates/students", headers=w.p)
    assert x.content[:2] == b"PK"
    names = zipfile.ZipFile(io.BytesIO(x.content)).read("xl/workbook.xml").decode()
    assert "How to fill this" in names
    assert w.c.get(f"{API}/templates/bogus", headers=w.p).status_code == 404
    kinds = {k["key"]: k for k in w.c.get(f"{API}/kinds", headers=w.p).json()}
    assert kinds["students"]["needs"] == ["sections"] and kinds["logo"]["kind"] == "image"
    assert kinds["fee_heads"]["requiredColumns"] == ["amount_rupees", "due_date", "name"]


def test_a_file_is_previewed_row_by_row_and_nothing_is_written_until_apply(w):
    r = _csv(w, "teachers", "Teacher Name,Email ID,Mobile\nAna,ana@example.com,98\nNew T,new.t@example.com,\n"
                            "Bad,not-an-email,\n")
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["upload"]["status"] == "has_errors" and p["counts"] == {"ok": 1, "skip": 1, "error": 1}
    assert p["renamed"] == ["read column 'Teacher Name' as 'name'", "read column 'Email ID' as 'email'"]
    assert any("Mobile" in x for x in p["ignored"]) and p["canApply"] is False and p["canApplyValidRows"] is True
    assert [(x["row"], x["status"]) for x in p["rows"]] == [(2, "skip"), (3, "ok"), (4, "error")]
    assert p["rows"][1]["cells"]["email"] == "new.t@example.com"
    assert all(i["email"] != "new.t@example.com" for i in w.c.get("/api/v1/auth/invites", headers=w.p).json())


def test_the_templates_example_row_is_not_imported_if_left_in(w):
    p = _csv(w, "teachers", "name,email\nAnita Rao,anita@school.example\nNew T,new.t@example.com\n").json()
    assert [(x["row"], x["status"]) for x in p["rows"]] == [(2, "skip"), (3, "ok")]
    assert "example row" in p["rows"][0]["message"]


def test_all_or_nothing_refuses_on_an_error_and_valid_rows_carries_on_and_the_rest_can_be_fixed(w):
    text = ("name,email,grade,section\nNina,nina@example.com,10,B\nZed,zed@example.com,10,Z\n"
            "Olu,olu@example.com,10,A\n")
    up = _csv(w, "students", text).json()["upload"]
    refused = w.c.post(f"{API}/uploads/{up['id']}/apply", json={}, headers=w.p)
    assert refused.status_code == 422 and "nothing was imported" in refused.json()["detail"]["message"]
    assert refused.json()["detail"]["rows"][0]["row"] == 3
    assert [i for i in w.c.get(f"{API}/uploads", headers=w.p).json()][0]["status"] == "has_errors"

    done = w.c.post(f"{API}/uploads/{up['id']}/apply", json={"mode": "valid_rows"}, headers=w.p)
    assert done.status_code == 200, done.text
    d = done.json()
    assert d["applied"] == 2 and d["leftWithErrors"] == 1 and d["finished"] is False and d["failed"] == []
    assert {i["email"] for i in d["invites"]} == {"nina@example.com", "olu@example.com"} and all(i["code"] for i in d["invites"])
    assert d["upload"]["status"] == "partly_applied" and d["upload"]["appliedTotal"] == 2

    fix = w.c.get(f"{API}/uploads/{up['id']}/errors.csv", headers=w.p)
    lines = fix.text.splitlines()
    assert "no section 10-Z" in lines[1] and len(lines) == 2

    # the section is created, then the same file is applied again: done rows are not done twice
    w.c.post(f"{API}/uploads", headers=w.p, json={"kind": "sections", "filename": "s.csv", "contentBase64":
             base64.b64encode(b"grade,section\n10,Z\n").decode()})
    sec = [u for u in w.c.get(f"{API}/uploads", headers=w.p).json() if u["kind"] == "sections"][0]
    assert w.c.post(f"{API}/uploads/{sec['id']}/apply", json={}, headers=w.p).json()["finished"] is True
    again = w.c.post(f"{API}/uploads/{up['id']}/apply", json={}, headers=w.p).json()
    assert again["applied"] == 1 and again["finished"] is True and again["upload"]["status"] == "applied"
    assert [i["email"] for i in again["invites"]] == ["zed@example.com"]
    users = w.c.get("/api/v1/auth/invites", headers=w.p).json()
    assert sorted(i["email"] for i in users if i["email"] in ("nina@example.com", "olu@example.com", "zed@example.com")) \
        == ["nina@example.com", "olu@example.com", "zed@example.com"]
    gone = w.c.post(f"{API}/uploads/{up['id']}/apply", json={}, headers=w.p)
    assert gone.status_code == 410                                        # finished: the file was deleted


def test_the_same_file_is_one_upload_and_a_second_press_changes_nothing(w):
    text = b"name,email\nNew T,new.t@example.com\n"
    first = _send(w, "teachers", "a.csv", text).json()
    second = _send(w, "teachers", "renamed.csv", text).json()
    assert second["upload"]["id"] == first["upload"]["id"] and second["upload"]["duplicate"] is True
    assert len(w.c.get(f"{API}/uploads", headers=w.p).json()) == 1
    id_ = first["upload"]["id"]
    a = w.c.post(f"{API}/uploads/{id_}/apply", json={}, headers=w.p).json()
    assert a["applied"] == 1 and a["finished"] is True
    third = _send(w, "teachers", "a.csv", text).json()
    assert third["upload"]["status"] == "applied" and "already imported" in third["problems"][0]
    assert w.c.delete(f"{API}/uploads/{id_}", headers=w.p).json() == {"removed": True}
    fresh = _send(w, "teachers", "a.csv", text).json()
    assert fresh["upload"]["id"] != id_ and fresh["counts"] == {"ok": 0, "skip": 1, "error": 0}
    assert fresh["upload"]["status"] == "nothing_new"
    assert len([i for i in w.c.get("/api/v1/auth/invites", headers=w.p).json() if i["email"] == "new.t@example.com"]) == 1


def test_two_presses_of_apply_at_once_cannot_both_run(w):
    text = b"name,email\nNew T,new.t@example.com\n"
    id_ = _send(w, "teachers", "a.csv", text).json()["upload"]["id"]
    ops = w.store  # noqa: F841
    from academicos.operations.routes import store as ops_store
    s = ops_store()
    assert s.claim_onboarding_apply(id_, "school_1", stale_before="2000-01-01T00:00:00+00:00") is True
    assert s.claim_onboarding_apply(id_, "school_1", stale_before="2000-01-01T00:00:00+00:00") is False
    r = w.c.post(f"{API}/uploads/{id_}/apply", json={}, headers=w.p)
    assert r.status_code == 409 and "right now" in r.json()["detail"]
    # a claim that has not moved for longer than the stale limit was a crash: it can be taken over
    assert s.claim_onboarding_apply(id_, "school_1", stale_before="2999-01-01T00:00:00+00:00") is True


def test_a_row_that_fails_while_applying_is_reported_and_the_others_carry_on(w, monkeypatch):
    from academicos.curriculum.store import CurriculumStore
    real = CurriculumStore.create_subject

    def flaky(self, *, grade_id, name, code=None):
        if name == "Poison":
            raise ValueError("the database refused it")
        return real(self, grade_id=grade_id, name=name, code=code)

    monkeypatch.setattr(CurriculumStore, "create_subject", flaky)
    up = _csv(w, "subjects", "grade,subject\n10,Visual Arts\n10,Poison\n10,Music\n").json()["upload"]
    d = w.c.post(f"{API}/uploads/{up['id']}/apply", json={}, headers=w.p).json()
    assert d["applied"] == 2 and d["failed"] == [{"row": 3, "message": "could not be applied: the database refused it"}]
    assert d["finished"] is False and d["upload"]["status"] == "partly_applied"
    monkeypatch.setattr(CurriculumStore, "create_subject", real)
    d = w.c.post(f"{API}/uploads/{up['id']}/apply", json={}, headers=w.p).json()
    assert d["applied"] == 1 and d["finished"] is True              # the retry does only what is left


def test_excel_workbooks_and_aliased_headers_import_like_csv(w):
    book = workbook([("Sheet1", [["Class", "Division", "Subject Name", "Teacher", "Periods"],
                                 ["10", "A", "Science", "ana@example.com", 5]])])
    p = _send(w, "allocations", "alloc.xlsx", book).json()
    assert p["counts"]["ok"] == 1 or p["counts"]["skip"] == 1, p
    assert p["renamed"] and not p["problems"]
    assert _send(w, "allocations", "alloc.xlsx", b"PK\x03\x04junk").status_code == 422


def test_fees_and_rooms_and_subjects_import_with_their_own_checks(w):
    fees = ("name,grade,amount,due\nTuition term 1,10,\"12,500\",2026-07-10\nBus,,Rs 3000.50,2026-07-10\n"
            "Lab,10,-5,2026-07-10\nBad,10,100,10/07/2026\n")
    p = _csv(w, "fee_heads", fees).json()
    assert [x["status"] for x in p["rows"]] == ["ok", "ok", "error", "error"]
    assert "Rs 12,500.00" in p["rows"][0]["message"] and "every class" in p["rows"][1]["message"]
    d = w.c.post(f"{API}/uploads/{p['upload']['id']}/apply", json={"mode": "valid_rows"}, headers=w.p).json()
    assert d["applied"] == 2
    heads = w.c.get("/api/v1/fees/heads", params={"academicYearId": w.year}, headers=w.p).json()
    assert sorted(h["amountPaise"] for h in heads) == [300050, 1250000]
    r = _csv(w, "rooms", "room,type,seats\nRobotics Lab,lab,40\nHall,castle,10\nRobotics Lab,lab,40\n").json()
    assert [x["status"] for x in r["rows"]] == ["ok", "error", "skip"]
    s = _csv(w, "subjects", "class,subject\n10,Science\n10,Visual Arts\n12,Maths\n").json()
    assert [x["status"] for x in s["rows"]] == ["skip", "ok", "error"]


def test_bad_files_are_refused_before_anything_is_kept(w):
    cases = [(b"MZ\x90 not a doc", "students.csv", "program"), (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 30, "s.xls", "legacy_office"),
             (b"", "empty.csv", "empty"), (b"a,b\x00\x01\x02" * 50, "bin.csv", "binary")]
    for data, name, code in cases:
        r = _send(w, "students", name, data)
        assert r.status_code == 422 and r.json()["detail"]["code"] == code, (name, r.text)
    assert w.c.get(f"{API}/uploads", headers=w.p).json() == []
    bad64 = w.c.post(f"{API}/uploads", headers=w.p, json={"kind": "students", "filename": "a.csv", "contentBase64": "***"})
    assert bad64.status_code == 422 and bad64.json()["detail"]["code"] == "base64"
    assert _send(w, "nonsense", "a.csv", b"a").status_code == 404
    assert _send(w, "students", "a.csv", b"a,b\n", academicYearId="nope").status_code in (403, 404)


def test_a_file_missing_its_columns_says_what_is_expected(w):
    p = _csv(w, "students", "full name,mobile\nA,9\n").json()
    assert p["upload"]["status"] == "has_errors" and "missing grade, section" in p["problems"][0]
    assert "template" in p["problems"][0] and p["canApply"] is False
    assert w.c.post(f"{API}/uploads/{p['upload']['id']}/apply", json={"mode": "valid_rows"}, headers=w.p).status_code == 422
    assert "problem" in w.c.get(f"{API}/uploads/{p['upload']['id']}/errors.csv", headers=w.p).text


def test_documents_are_checked_kept_downloaded_and_removed(w):
    pdf = _pdf()
    r = _send(w, "affiliation_certificate", "../../evil\x00.pdf", pdf)
    assert r.status_code == 200, r.text
    up = r.json()["upload"]
    assert up["status"] == "stored" and "/" not in up["filename"] and up["scanned"] == "structural"
    got = w.c.get(f"{API}/uploads/{up['id']}/file", headers=w.p)
    assert got.content == pdf and got.headers["x-content-type-options"] == "nosniff"
    assert got.headers["content-disposition"].startswith("attachment")
    assert _send(w, "affiliation_certificate", "x.pdf", _pdf(b"/JavaScript")).status_code == 422
    assert _send(w, "principal_signature", "sig.pdf", pdf).json()["detail"]["code"] == "wrong_type"
    assert w.c.get(f"{API}/uploads/{up['id']}/file", headers=w.p2).status_code == 404       # another school's
    assert w.c.post(f"{API}/uploads/{up['id']}/apply", json={}, headers=w.p).status_code == 422
    items = {i["key"]: i for i in w.c.get(API, headers=w.p).json()["items"]}
    assert items["documents.affiliation_certificate"]["done"] is True
    assert w.c.delete(f"{API}/uploads/{up['id']}", headers=w.p).status_code == 200
    assert w.c.get(f"{API}/uploads/{up['id']}", headers=w.p).status_code == 404


def test_a_logo_goes_through_the_same_checks_and_becomes_the_schools_logo(w):
    w.c.put(f"{API}/sections/school", headers=w.p, json={"answers": {"name": "Sunrise", "board": "cbse"}})
    assert _send(w, "logo", "logo.png", _pdf()).status_code == 422
    r = _send(w, "logo", "logo.png", _png(200, 200))
    assert r.status_code == 200, r.text
    assert w.c.get("/api/v1/curriculum/school-profile", headers=w.p).json()["hasLogo"] is True
    assert w.c.get("/api/v1/curriculum/school-profile/logo", headers=w.p).content[:4] == b"\x89PNG"
    assert w.c.delete(f"{API}/uploads/{r.json()['upload']['id']}", headers=w.p).status_code == 200
    assert w.c.get("/api/v1/curriculum/school-profile", headers=w.p).json()["hasLogo"] is False
    assert _send(w, "logo", "l.png", _png(200, 200), who=w.p2).status_code == 409          # name first


def test_one_school_cannot_see_or_touch_anothers_uploads(w):
    id_ = _csv(w, "rooms", "name\nHall A\n").json()["upload"]["id"]
    for method, path in (("get", f"{API}/uploads/{id_}"), ("post", f"{API}/uploads/{id_}/preview"),
                         ("post", f"{API}/uploads/{id_}/apply"), ("get", f"{API}/uploads/{id_}/errors.csv"),
                         ("delete", f"{API}/uploads/{id_}")):
        kw = {"json": {}} if method == "post" else {}
        assert getattr(w.c, method)(path, headers=w.p2, **kw).status_code == 404, path
    assert w.c.get(f"{API}/uploads", headers=w.p2).json() == []
    for who in (w.ana, w.s1):
        assert _csv(w, "rooms", "name\nHall B\n").status_code == 200       # (principal's own call, unchanged)
        assert _send(w, "rooms", "r.csv", b"name\nHall C\n", who=who).status_code == 403


def test_an_unapplied_spreadsheet_is_deleted_after_two_weeks_and_says_so(w):
    from academicos.operations.routes import store as ops_store
    id_ = _csv(w, "rooms", "name\nHall A\n").json()["upload"]["id"]
    ops_store()._exec("UPDATE onboarding_uploads SET updated_at='2020-01-01T00:00:00+00:00' WHERE id=?", (id_,))
    listed = w.c.get(f"{API}/uploads", headers=w.p).json()
    assert listed[0]["status"] == "expired" and listed[0]["filePresent"] is False
    p = w.c.post(f"{API}/uploads/{id_}/preview", headers=w.p).json()
    assert "waited more than 14 days" in p["problems"][0]
    assert w.c.post(f"{API}/uploads/{id_}/apply", json={}, headers=w.p).status_code == 410


def test_a_school_with_everything_required_can_go_live_once(w):
    from academicos.operations.pilot_agreement import VERSION, text_sha256
    w.c.put(f"{API}/sections/school", headers=w.p, json={"answers": {"name": "Sunrise", "board": "cbse"}})
    w.c.put(f"{API}/sections/academics", headers=w.p, json={"answers": {"assessment": "pa_summative", "grading": "grades9",
                                                                       "pass_percent": 33}})
    w.c.put(f"{API}/sections/privacy", headers=w.p, json={"answers": {
        "consent_method": "both", "grievance_name": "Mr Rao", "grievance_email": "rao@school.example"}})
    w.c.post("/api/v1/pilot-agreement/accept", headers=w.p, json={
        "version": VERSION, "sha256": text_sha256(), "schoolLegalName": "Sunrise Trust", "signatoryName": "Priya",
        "designation": "Principal", "agree": True}).raise_for_status()
    w.store.create_term(academic_year_id=w.year, name="Term 1", start_date="2026-04-01", end_date="2027-03-31")
    from academicos.curriculum.school_setup import BellSpec, bell_slots
    w.store.create_bell_schedule(academic_year_id=w.year, name="Main", slots=bell_slots(BellSpec()), days=[0, 1, 2, 3, 4])
    o = w.c.get(API, headers=w.p).json()
    assert o["blockers"] == [], o["blockers"]
    first = w.c.post(f"{API}/launch", headers=w.p)
    assert first.status_code == 200 and w.c.post(f"{API}/launch", headers=w.p).json() == first.json()
    assert w.c.get(API, headers=w.p).json()["launchedAt"] == first.json()["launchedAt"]


# ---------------------------------------------------------------- ONB-3: the decisions on the open questions

def test_a_student_with_no_email_gets_a_pin_login_once_and_can_sign_in(w):
    text = "name,grade,section,admission_no\nTiny One,10,B,A-1042\nTiny Two,10,B,\n"
    p = _csv(w, "students", text).json()
    assert p["counts"] == {"ok": 1, "skip": 0, "error": 1}
    assert "admission number" in p["rows"][1]["message"]
    up = p["upload"]
    done = w.c.post(f"{API}/uploads/{up['id']}/apply", json={"mode": "valid_rows"}, headers=w.p).json()
    pins = [i for i in done["invites"] if i["kind"] == "pin"]
    assert len(pins) == 1 and pins[0]["email"].startswith("a-1042@students.") and len(pins[0]["code"]) == 8
    ok = w.c.post("/api/v1/auth/login", json={"email": pins[0]["email"], "password": pins[0]["code"]})
    assert ok.status_code == 200, ok.text
    bad = w.c.post("/api/v1/auth/login", json={"email": pins[0]["email"], "password": "WRONGPIN"})
    assert bad.status_code == 401
    # The same file again changes nothing and shows no second PIN.
    again = _csv(w, "students", text, name="again.csv").json()
    assert again["counts"]["ok"] == 0 and again["rows"][0]["status"] == "skip"


def test_production_refuses_uploads_without_a_scanner_unless_the_operator_opts_out(monkeypatch):
    monkeypatch.delenv("ACOS_UPLOAD_SCAN", raising=False)
    monkeypatch.delenv("ACOS_ENV", raising=False)
    assert uh.scan_required() is False
    monkeypatch.setenv("ACOS_ENV", "production")
    assert uh.scan_required() is True
    monkeypatch.setenv("ACOS_UPLOAD_SCAN", "structural")
    assert uh.scan_required() is False


def test_classes_11_and_12_can_be_set_up_without_a_syllabus(w):
    w.c.put(f"{API}/sections/school", headers=w.p2, json={"answers": {"name": "Hill School", "board": "state"}})
    saved = w.c.put(f"{API}/sections/structure", headers=w.p2, json={"answers": {
        "year_start_month": "6", "terms": "3", "grades": ["11", "12"], "sections_each": 1,
        "working_days": ["monday", "tuesday", "wednesday", "thursday", "friday"], "day_starts": "08:00",
        "periods": 7, "period_minutes": 45, "break_after": 3, "break_minutes": 20}})
    assert saved.status_code == 200, saved.text
    r = w.c.post(f"{API}/setup", headers=w.p2)
    assert r.status_code == 200, r.text
    year = w.store.academic_years_for_school("school_2")[0]
    assert sorted(g.number for g in w.store.grades_for_year(year.id)) == [11, 12]


# ---------------------------------------------------------------- ONB-4: the student's office record

def test_a_roster_with_the_reference_schools_columns_and_junk_loads_and_keeps_the_profile(w):
    text = ("Adm No,Student Name,Class,Division,Sex,Date of Birth,Father,Mobile,Status,Bus\n"
            "PDTR000774,Kid One,10,B,F,30/06/2011,Ravi,98470 12345,Active,yes\n"
            "PDTR000775,Kid Two,10,B,M,2012-01-02,Ravi,#ERROR!,,no\n"
            "PDTR000774,Kid Dup,10,B,M,,,,,\n")
    p = _csv(w, "students", text).json()
    assert p["counts"] == {"ok": 2, "skip": 1, "error": 0}, p
    assert "already earlier in this file" in p["rows"][2]["message"]
    assert "parent_phone ignored" in p["rows"][1]["message"]            # the damaged mobile is dropped, the row loads
    done = w.c.post(f"{API}/uploads/{p['upload']['id']}/apply", json={"mode": "valid_rows"}, headers=w.p).json()
    assert done["applied"] == 2 and all(i["kind"] == "pin" for i in done["invites"])
    profiles = {r["admissionNo"]: r for r in w.c.get("/api/v1/admin/students/profiles", headers=w.p).json()}
    one = profiles["PDTR000774"]
    assert (one["gender"], one["dob"], one["parentPhone"], one["transport"], one["status"]) == \
        ("female", "2011-06-30", "9847012345", True, "active")
    assert profiles["PDTR000775"]["parentPhone"] == "" and profiles["PDTR000775"]["transport"] is False
    # Another school sees none of it, and cannot reach one by id.
    assert w.c.get("/api/v1/admin/students/profiles", headers=w.p2).json() == []
    sid = one["studentId"]
    assert w.c.get(f"/api/v1/admin/students/{sid}/profile", headers=w.p2).status_code == 404
    # Changing it by hand, and a second student cannot take the admission number.
    r = w.c.put(f"/api/v1/admin/students/{sid}/profile", json={"status": "left", "parentPhone": "bad"}, headers=w.p)
    assert r.status_code == 422
    r = w.c.put(f"/api/v1/admin/students/{sid}/profile", json={"status": "left"}, headers=w.p)
    assert r.status_code == 200 and r.json()["status"] == "left" and r.json()["admissionNo"] == "PDTR000774"
    other = profiles["PDTR000775"]["studentId"]
    assert w.c.put(f"/api/v1/admin/students/{other}/profile", json={"admissionNo": "PDTR000774"},
                   headers=w.p).status_code == 409
    # The same file again changes nothing except what differs.
    again = _csv(w, "students", text.rsplit("PDTR000774,Kid Dup", 1)[0], name="again.csv").json()
    assert again["counts"]["ok"] == 1 and "update the record" in again["rows"][0]["message"]   # status was set to left by hand


# ---------------------------------------------------------------- ONB-5: parent sign-in by phone

@pytest.fixture
def otp(w, monkeypatch):
    from academicos.operations import phone_otp as po
    sent = []
    monkeypatch.setenv("ACOS_PHONE_OTP", "on")
    monkeypatch.setenv("ACOS_SMS_AUTHKEY", "test-key-not-real")
    monkeypatch.setenv("ACOS_SMS_OTP_TEMPLATE_ID", "tpl1")
    monkeypatch.setattr(po, "_sender", lambda phone, code, tpl: (sent.append((phone, code, tpl)) or ("sent", None)))
    for lim in (po._request_limiter, po._ip_limiter, po._daily_send_limiter, po._verify_limiter, po._daily_verify_limiter):
        lim.reset()
    return sent


def _roster(w, phone="9847012345"):
    text = f"admission_no,name,grade,section,parent_phone\nP1,Kid A,10,B,{phone}\nP2,Kid B,9,A,{phone}\n"
    up = _csv(w, "students", text).json()["upload"]
    r = w.c.post(f"{API}/uploads/{up['id']}/apply", json={"mode": "valid_rows"}, headers=w.p)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_parent_signs_in_with_a_code_to_the_mobile_the_school_holds_and_gets_all_their_children(w, otp):
    _roster(w)
    r = w.c.post("/api/v1/auth/phone/request", json={"phone": "98470 12345"})
    assert r.status_code == 200 and len(otp) == 1 and otp[0][0] == "9847012345" and otp[0][2] == "tpl1"
    bad = w.c.post("/api/v1/auth/phone/verify", json={"phone": "9847012345", "code": "000000" if otp[0][1] != "000000" else "111111"})
    assert bad.status_code == 401
    ok = w.c.post("/api/v1/auth/phone/verify", json={"phone": "9847012345", "code": otp[0][1]})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["user"]["role"] == "parent"
    kids = w.c.get("/api/v1/my-children", headers={"Authorization": f"Bearer {body['token']}"})
    assert kids.status_code == 200 and len(kids.json()) == 2, kids.text
    # A code works once.
    again = w.c.post("/api/v1/auth/phone/verify", json={"phone": "9847012345", "code": otp[0][1]})
    assert again.status_code == 401


def test_a_number_nobody_holds_is_sent_nothing_and_the_answer_is_the_same(w, otp):
    _roster(w)
    known = w.c.post("/api/v1/auth/phone/request", json={"phone": "9847012345"}).json()
    unknown = w.c.post("/api/v1/auth/phone/request", json={"phone": "9000000001"}).json()
    assert known == unknown and len(otp) == 1


def test_five_wrong_codes_burn_the_code_and_the_feature_is_off_unless_switched_on(w, otp, monkeypatch):
    _roster(w)
    w.c.post("/api/v1/auth/phone/request", json={"phone": "9847012345"})
    real = otp[0][1]
    for _ in range(5):
        w.c.post("/api/v1/auth/phone/verify", json={"phone": "9847012345", "code": "000000" if real != "000000" else "111111"})
    assert w.c.post("/api/v1/auth/phone/verify", json={"phone": "9847012345", "code": real}).status_code == 401
    monkeypatch.setenv("ACOS_PHONE_OTP", "off")
    assert w.c.post("/api/v1/auth/phone/request", json={"phone": "9847012345"}).status_code == 503


def test_a_number_at_two_schools_is_refused_rather_than_guessed(w, otp):
    _roster(w)
    ops = w.ops if hasattr(w, "ops") else None
    from academicos.operations.routes import store
    store().save_student_profile("school_2", "stu_other", {"parent_phone": "9847012345", "admission_no": "Z9"}, user_id="t")
    w.c.post("/api/v1/auth/phone/request", json={"phone": "9847012345"})
    assert otp == []                                            # ambiguous: no code is sent


def test_a_student_pin_can_be_reset_once_shown_and_the_old_one_stops_working(w):
    done = _roster(w, phone="9847011111")
    pin = next(i for i in done["invites"] if i["kind"] == "pin")
    sid = w.c.post("/api/v1/auth/login", json={"email": pin["email"], "password": pin["code"]}).json()["user"]["id"]
    r = w.c.post(f"/api/v1/admin/students/{sid}/reset-pin", headers=w.p)
    assert r.status_code == 200 and r.json()["pin"] != pin["code"] and r.json()["login"] == pin["email"]
    assert w.c.post("/api/v1/auth/login", json={"email": pin["email"], "password": pin["code"]}).status_code == 401
    assert w.c.post("/api/v1/auth/login", json={"email": pin["email"], "password": r.json()["pin"]}).status_code == 200
    assert w.c.post(f"/api/v1/admin/students/{sid}/reset-pin", headers=w.p2).status_code == 404


# ---------------------------------------------------------------- ONB-6: national holidays

def test_the_national_holiday_button_adds_only_fixed_dates_once(w):
    w.c.put(f"{API}/sections/school", headers=w.p2, json={"answers": {"name": "Hill School", "board": "state"}})
    w.c.put(f"{API}/sections/structure", headers=w.p2, json={"answers": {
        "year_start_month": "4", "terms": "2", "grades": ["9"], "sections_each": 1,
        "working_days": ["monday", "tuesday", "wednesday", "thursday", "friday"], "day_starts": "08:00",
        "periods": 6, "period_minutes": 45, "break_after": 3, "break_minutes": 20}})
    assert w.c.post(f"{API}/setup", headers=w.p2).status_code == 200
    first = w.c.post("/api/v1/admin/holidays/national", headers=w.p2)
    assert first.status_code == 200, first.text
    a = first.json()
    assert a["notDone"] == [] and any("Republic Day" in x for x in a["added"]) and "Diwali" in a["note"]
    assert not any("Diwali" in x for x in a["added"])
    second = w.c.post("/api/v1/admin/holidays/national", headers=w.p2).json()
    assert second["added"] == [] and len(second["alreadyThere"]) == len(a["added"]) + len(a["alreadyThere"])
    assert w.c.post("/api/v1/admin/holidays/national", headers=w.ana).status_code == 403
