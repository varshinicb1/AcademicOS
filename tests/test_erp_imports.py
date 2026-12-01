"""ERP-3: the office sheets of the reference ERP come in through the same upload path as every other
sheet: a preview with row errors first, nothing written until it is applied, and a second upload
adds nothing. Synthetic rows only. A password column is refused, salaries never appear in a preview,
and the staff and salary sheets are for the principal or a payroll holder. Cover fixture: school_1,
10-B, today 2026-06-01."""
from __future__ import annotations

import base64

from test_cover_routes import w  # noqa: F401 - `w` is a fixture

API = "/api/v1/admin/onboarding"


def _sheet(w, kind, text, *, who=None):
    """Send a sheet through the school onboarding upload, as the school's principal does, and return the preview."""
    body = {"kind": kind, "filename": f"{kind}.csv", "contentBase64": base64.b64encode(text.encode()).decode(),
            "academicYearId": w.year}
    r = w.c.post(f"{API}/uploads", json=body, headers=who or w.p)
    assert r.status_code == 200, r.text
    return r.json()


def _apply(w, preview, mode="all_or_nothing"):
    return w.c.post(f"{API}/uploads/{preview['upload']['id']}/apply", json={"mode": mode}, headers=w.p)


def _rows(preview):
    return {r["row"]: r for r in preview["rows"]}


def _student(w, name, adm, section=None):
    from academicos.curriculum import routes as cr
    u, _pin = cr._require_users().register_managed_student(school_id="school_1", name=name, admission_no=adm)
    w.store.enroll_student(school_id="school_1", student_id=u.id, section_id=section or w.b10)
    from academicos.operations import routes as ops
    ops.store().save_student_profile("school_1", u.id, {"admission_no": adm}, user_id="t")
    return u.id


def _statement(w, sid):
    return w.c.get(f"/api/v1/fees/students/{sid}", headers=w.p).json()


MASTER = "Class,Tuition Fee,Transport Fee,Other Fee,Due\n10th,20000,6000,1000,2026-07-10\nLKG,9000,0,500,2026-07-10\n"


def test_the_fee_master_sheet_previews_applies_once_and_names_what_it_adds(w):
    # the LKG row needs its class first; the sections sheet makes it
    assert _apply(w, _sheet(w, "sections", "Class,Section\nLKG,TULIP\n")).status_code == 200
    pre = _sheet(w, "fee_master", MASTER)
    assert pre["counts"] == {"ok": 2, "skip": 0, "error": 0}, pre
    assert set(pre["renamed"]) >= {"Class", "Tuition Fee"} or pre["renamed"], "his column names are understood"
    assert "add tuition, add transport, add other charges" in _rows(pre)[2]["message"]
    assert w.c.get("/api/v1/fees/heads", params={"academicYearId": w.year}, headers=w.p).json() == [], "a preview writes nothing"
    done = _apply(w, pre)
    assert done.status_code == 200 and done.json()["applied"] == 2, done.text
    heads = w.c.get("/api/v1/fees/heads", params={"academicYearId": w.year}, headers=w.p).json()
    assert sorted((h["grade"], h["name"], h["appliesTo"], h["amountPaise"]) for h in heads) == [
        (-1, "Other charges", "all", 500_00), (-1, "Tuition", "all", 9_000_00),
        (10, "Other charges", "all", 1_000_00), (10, "Transport", "transport", 6_000_00),
        (10, "Tuition", "all", 20_000_00)]
    again = _sheet(w, "fee_master", MASTER.replace("20000", "20000"))
    assert again["counts"]["ok"] == 0 and again["counts"]["skip"] == 2, "the same file adds nothing"
    changed = _sheet(w, "fee_master", MASTER.replace("20000", "22000"))
    assert "change tuition" in _rows(changed)[2]["message"]


def test_a_class_that_does_not_exist_is_an_error_with_a_sentence(w):
    pre = _sheet(w, "fee_master", "Class,Tuition,Transport,Other,Due\nHall,100,0,0,2026-07-10\n")
    row = _rows(pre)[2]
    assert row["status"] == "error" and "Nursery, LKG, UKG or a class from 1 to 12" in row["message"]


def test_the_ERP_fee_master_has_no_due_date_and_the_row_says_what_to_add(w):
    pre = _sheet(w, "fee_master", "Class,Tuition Fee,Transport Fee,Other Fee\n10th,20000,6000,1000\n")
    row = _rows(pre)[2]
    assert row["status"] == "error" and "due_date" in row["message"]


def test_opening_fee_position_loads_dues_concession_and_payments_once(w):
    sid = _student(w, "Asha Test", "PDTR000001")
    w.c.put("/api/v1/fees/master", json={"academicYearId": w.year, "dueDate": "2026-07-10",
                                          "rows": [{"grade": 10, "tuitionPaise": 20_000_00, "otherPaise": 1_000_00}]},
            headers=w.p)
    sheet = ("AdmNo,Previous Due,Concession,Paid,Last Paid\n"
             "PDTR000001,1500,1000,8000,2026-05-20\n"
             "PDTR999999,0,0,10,\n")
    pre = _sheet(w, "fee_dues", sheet)
    rows = _rows(pre)
    assert rows[2]["status"] == "ok" and rows[3]["status"] == "error"
    assert "no student with admission number PDTR999999" in rows[3]["message"]
    assert _apply(w, pre).status_code == 422, "an error row stops an all-or-nothing apply"
    done = _apply(w, pre, "valid_rows")
    assert done.status_code == 200 and done.json()["applied"] == 1, done.text
    st = _statement(w, sid)
    names = {r["head"]["name"]: r for r in st["rows"]}
    assert names["Previous year dues"]["head"]["amountPaise"] == 1_500_00
    assert names["Tuition"]["concessionPaise"] == 1_000_00
    assert st["paidPaise"] == 8_000_00
    assert st["balancePaise"] == (1_500_00 + 20_000_00 + 1_000_00) - 1_000_00 - 8_000_00
    assert {r["method"] for r in st["receipts"]} == {"other"} and st["receipts"][0]["remarks"].startswith("Brought from")
    again = _sheet(w, "fee_dues", sheet.splitlines()[0] + "\n" + sheet.splitlines()[1] + "\n")
    assert _rows(again)[2]["status"] == "skip", "a second upload adds nothing"
    assert _statement(w, sid)["paidPaise"] == 8_000_00


def test_paying_more_than_the_fees_or_conceding_without_a_master_is_refused(w):
    _student(w, "Asha Test", "PDTR000001")
    pre = _sheet(w, "fee_dues", "AdmNo,Concession\nPDTR000001,500\n")
    assert "load the fee master first" in _rows(pre)[2]["message"]
    w.c.put("/api/v1/fees/master", json={"academicYearId": w.year, "dueDate": "2026-07-10",
                                          "rows": [{"grade": 10, "tuitionPaise": 1_000_00}]}, headers=w.p)
    pre = _sheet(w, "fee_dues", "AdmNo,Paid\nPDTR000001,5000\n")
    assert _rows(pre)[2]["status"] == "error" and "more than" in _rows(pre)[2]["message"]


def test_staff_and_salary_sheets_load_drafts_and_never_echo_a_salary(w):
    staff = ("StaffID,Name,Department,Designation,Phone,JoiningDate\n"
             "T-001,Meena Rao,Science,Teacher,98765 43210,10/06/2019\n"
             "T-002,Ravi Kumar,Office,Accountant,#ERROR!,2020-01-01\n")
    pre = _sheet(w, "staff", staff)
    rows = _rows(pre)
    assert rows[2]["status"] == "ok" and rows[3]["status"] == "error" and "mobile number" in rows[3]["message"]
    assert _apply(w, pre, "valid_rows").status_code == 200
    [s] = w.c.get("/api/v1/payroll/staff", headers=w.p).json()
    assert s["staffCode"] == "T-001" and s["joiningDate"] == "2019-06-10" and s["phone"] == "9876543210"
    pay = "StaffID,Month,BasicPay,Allowances,Deductions\nT-001,2026-05,30000,5000,2000\nT-009,2026-05,1,0,0\n"
    pre = _sheet(w, "payroll", pay)
    messages = " ".join(r["message"] for r in pre["rows"])
    assert "30000" not in messages and "5000" not in messages and "3300000" not in messages, "no salary in a message"
    assert {r: v["status"] for r, v in _rows(pre).items()} == {2: "ok", 3: "error"}
    assert _apply(w, pre, "valid_rows").status_code == 200
    [m] = w.c.get("/api/v1/payroll/months", params={"month": "2026-05"}, headers=w.p).json()
    assert m["status"] == "draft" and m["netPaise"] == 33_000_00
    again = _sheet(w, "payroll", pay.splitlines()[0] + "\n" + pay.splitlines()[1] + "\n")
    assert _rows(again)[2]["status"] == "skip"


def test_only_the_principal_or_a_payroll_holder_can_upload_staff_and_pay(w):
    w.c.post("/api/v1/admin/grants", json={"userId": w.uid["bala"], "capability": "users"}, headers=w.p)
    for kind, text in (("staff", "staff_id,name\nT-1,A\n"), ("payroll", "staff_id,month,basic_rupees\nT-1,2026-05,1\n")):
        for who in (w.t["bala"], w.t["ana"]):
            r = w.c.post(f"/api/v1/admin/import/{kind}", params={"dryRun": "true"}, json={"csv": text}, headers=who)
            assert r.status_code == 403, "a people-admin is not a payroll holder"
        assert w.c.post(f"{API}/uploads", headers=w.t["bala"], json={"kind": kind, "filename": "a.csv",
                                                                     "contentBase64": base64.b64encode(text.encode()).decode()}
                        ).status_code == 403, "the wizard is the principal's"
    w.c.post("/api/v1/admin/grants", json={"userId": w.uid["bala"], "capability": "payroll"}, headers=w.p)
    r = w.c.post("/api/v1/admin/import/staff", params={"dryRun": "true"}, json={"csv": "staff_id,name\nT-1,A\n"},
                 headers=w.t["bala"])
    assert r.status_code == 200, r.text


def test_a_file_with_a_password_column_is_refused_everywhere(w):
    pre = _sheet(w, "staff", "StaffID,Name,Username,Password\nT-1,A,t1,secret\n")
    assert any("never needs the old system's passwords" in p for p in pre["problems"])
    assert "secret" not in str(pre), "the password is not echoed back"
    assert pre["rows"] == [] and pre["canApply"] is False
    r = w.c.post("/api/v1/admin/import/fee_dues", params={"dryRun": "true"},
                 json={"csv": "admission_no,paid_rupees,pin\nX,1,1234\n"}, headers=w.p)
    assert r.status_code == 422 and "never needs the old system's passwords" in r.text and "1234" not in r.text


def test_the_templates_for_the_new_sheets_download(w):
    for kind, first in (("fee_master", "grade"), ("fee_dues", "admission_no"), ("staff", "staff_id"),
                        ("payroll", "staff_id")):
        r = w.c.get(f"{API}/templates/{kind}", params={"format": "csv"}, headers=w.p)
        assert r.status_code == 200 and r.text.splitlines()[0].startswith(first), kind
    assert {k["key"] for k in w.c.get(f"{API}/kinds", headers=w.p).json()} >= {"fee_master", "fee_dues", "staff", "payroll"}


def test_lkg_and_ukg_classes_and_named_sections_come_in_from_a_sheet(w):
    pre = _sheet(w, "sections", "Class,Section\nLKG,TULIP\nUKG,BERRIES\n2nd,UTKARSH\n")
    assert pre["counts"]["ok"] == 3, pre
    assert _apply(w, pre).status_code == 200
    labels = sorted(w.store._section_label(s) for s in w.store.sections_for_year(w.year))
    assert "LKG-TULIP" in labels and "UKG-BERRIES" in labels and "2-UTKARSH" in labels
    pre = _sheet(w, "fee_master", "Class,Tuition,Due\nLKG,9000,2026-07-10\n")
    assert _apply(w, pre).status_code == 200
    heads = w.c.get("/api/v1/fees/heads", params={"academicYearId": w.year}, headers=w.p).json()
    assert [(h["grade"], h["name"]) for h in heads] == [(-1, "Tuition")]
