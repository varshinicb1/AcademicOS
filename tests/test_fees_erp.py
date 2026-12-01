"""ERP-2: the fee model the reference ERP's office uses every day, done safely. A fee master per
class (tuition, transport, other), transport charged only to students who use the bus, a charge
for one student (previous dues), carrying dues into a new year once, Card as a payment mode and
remarks on a receipt. Cover fixture: Asha is in 10-B; the school's today is 2026-06-01."""
from __future__ import annotations

from test_cover_routes import w  # noqa: F401 - `w` is a fixture
from test_fees import _head, _pay
from test_parent_notices import _parent


def _master(w, **kw):
    body = {"academicYearId": w.year, "dueDate": "2026-07-10",
            "rows": [{"grade": 10, "tuitionPaise": 20_000_00, "transportPaise": 6_000_00, "otherPaise": 1_000_00},
                     {"grade": 9, "tuitionPaise": 18_000_00}], **kw}
    return w.c.put("/api/v1/fees/master", json=body, headers=w.p)


def _statement(w, sid):
    r = w.c.get(f"/api/v1/fees/students/{sid}", headers=w.p)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_fee_master_charges_a_class_and_transport_only_to_bus_students(w):
    sid, _ = _parent(w)
    r = _master(w)
    assert r.status_code == 200, r.text
    assert sorted((h["grade"], h["name"], h["appliesTo"]) for h in r.json()) == [
        (9, "Tuition", "all"), (10, "Other charges", "all"), (10, "Transport", "transport"), (10, "Tuition", "all")]
    st = _statement(w, sid)
    assert {x["head"]["name"] for x in st["rows"]} == {"Tuition", "Other charges"}, "no bus, no transport fee"
    assert st["totalPaise"] == 21_000_00
    # the office marks Asha as a bus student: the transport fee now applies
    assert w.c.put(f"/api/v1/admin/students/{sid}/profile", json={"transport": True}, headers=w.p).status_code == 200
    st = _statement(w, sid)
    assert {x["head"]["name"] for x in st["rows"]} == {"Tuition", "Other charges", "Transport"}
    assert st["totalPaise"] == 27_000_00
    # a second run changes amounts in place and adds nothing
    again = _master(w, rows=[{"grade": 10, "tuitionPaise": 22_000_00, "transportPaise": 6_000_00, "otherPaise": 1_000_00}])
    assert again.status_code == 200
    assert len(w.c.get("/api/v1/fees/heads", params={"academicYearId": w.year}, headers=w.p).json()) == 4
    assert _statement(w, sid)["totalPaise"] == 29_000_00
    assert _master(w, rows=[{"grade": 10, "tuitionPaise": 1}, {"grade": 10, "tuitionPaise": 2}]).status_code == 422


def test_a_transport_fee_is_refused_for_a_student_who_does_not_use_the_bus(w):
    sid, _ = _parent(w)
    h = _head(w, "Bus fee", 6_000_00, "2026-07-01")
    r = w.c.patch(f"/api/v1/fees/heads/{h['id']}", json={"name": "Bus fee", "amountPaise": 6_500_00,
                                                         "dueDate": "2026-07-01"}, headers=w.p)
    assert r.status_code == 200 and r.json()["amountPaise"] == 6_500_00
    _master(w)
    transport = next(x for x in w.c.get("/api/v1/fees/heads", params={"academicYearId": w.year}, headers=w.p).json()
                     if x["name"] == "Transport")
    r = _pay(w, sid, transport, 100)
    assert r.status_code == 422 and "school transport" in r.json()["detail"]
    w.c.put(f"/api/v1/admin/students/{sid}/profile", json={"transport": True}, headers=w.p)
    assert _pay(w, sid, transport, 100).status_code == 200


def test_a_charge_for_one_student_shows_on_their_statement_only(w):
    sid, _ = _parent(w)
    _master(w)
    r = w.c.post(f"/api/v1/fees/students/{sid}/heads", json={"name": "Previous year dues", "amountPaise": 3_500_00,
                                                            "dueDate": "2026-06-15"}, headers=w.p)
    assert r.status_code == 200, r.text
    rows = {x["head"]["name"]: x for x in r.json()["rows"]}
    assert rows["Previous year dues"]["balancePaise"] == 3_500_00 and rows["Previous year dues"]["head"]["studentId"] == sid
    assert "Previous year dues" not in {h["name"] for h in w.c.get(
        "/api/v1/fees/heads", params={"academicYearId": w.year}, headers=w.p).json()}, "not in the class fee list"
    receipt = _pay(w, sid, rows["Previous year dues"]["head"], 1_000_00, method="card", remarks="part now, rest in July",
                   reference="POS 7781")
    assert receipt.status_code == 200 and receipt.json()["remarks"] == "part now, rest in July"
    assert w.c.post(f"/api/v1/fees/students/{sid}/heads", json={"name": "x", "amountPaise": 1, "dueDate": "2026-06-15"},
                    headers=w.p2).status_code in (403, 404)
    assert w.c.post(f"/api/v1/fees/students/{sid}/heads", json={"name": "x", "amountPaise": 1, "dueDate": "2026-06-15"},
                    headers=w.t["ana"]).status_code == 403


def test_dues_are_carried_into_the_new_year_once(w):
    sid, _ = _parent(w)
    tuition = _head(w, "Tuition", 20_000_00, "2026-05-01")
    assert _pay(w, sid, tuition, 15_000_00).status_code == 200
    w.c.put("/api/v1/fees/concessions", json={"studentId": sid, "feeHeadId": tuition["id"], "amountPaise": 1_000_00,
                                              "reason": "Sibling"}, headers=w.p)
    new = w.store.create_academic_year(school_id="school_1", label="2027-28", start_date="2027-04-01",
                                       end_date="2028-03-31")
    body = {"fromYearId": w.year, "toYearId": new.id}
    pre = w.c.post("/api/v1/fees/rollover", json=body, headers=w.p)
    assert pre.status_code == 200, pre.text
    assert pre.json() == {"dryRun": True, "studentsWithDues": 1, "carried": 1, "alreadyCarried": 0,
                          "carriedPaise": 4_000_00}
    assert w.c.post("/api/v1/fees/rollover", json=body, headers=w.p).json()["alreadyCarried"] == 0, "a preview claims nothing"
    done = w.c.post("/api/v1/fees/rollover", json={**body, "dryRun": False}, headers=w.p).json()
    assert done["carried"] == 1 and done["carriedPaise"] == 4_000_00 and done["dryRun"] is False
    again = w.c.post("/api/v1/fees/rollover", json={**body, "dryRun": False}, headers=w.p).json()
    assert again["carried"] == 0 and again["alreadyCarried"] == 1, "a second run carries nobody twice"
    # promoted into next year, Asha's statement opens with the carried dues
    g = w.store.create_grade(academic_year_id=new.id, number=11)
    [sec] = w.store.sections_for_grade(g.id)
    w.store.enroll_student(school_id="school_1", student_id=sid, section_id=sec.id)
    st = _statement(w, sid)
    [row] = st["rows"]
    assert row["head"]["name"] == "Previous year dues" and row["head"]["amountPaise"] == 4_000_00
    assert row["head"]["dueDate"] == "2027-04-01"
    # the dues cannot be removed once carried, and the school's own old fees stay
    assert w.c.delete(f"/api/v1/fees/heads/{row['head']['id']}", headers=w.p).status_code == 409
    assert w.c.post("/api/v1/fees/rollover", json={"fromYearId": new.id, "toYearId": w.year}, headers=w.p).status_code == 422
    assert w.c.post("/api/v1/fees/rollover", json=body, headers=w.p2).status_code in (403, 404)


def test_the_detailed_fee_report_has_the_columns_the_office_reads_and_filters_by_status(w):
    sid, _ = _parent(w)
    w.c.put(f"/api/v1/admin/students/{sid}/profile", json={"admissionNo": "PDTR000001", "parentPhone": "9876543210",
                                                           "transport": True}, headers=w.p)
    _master(w)
    w.c.post(f"/api/v1/fees/students/{sid}/heads", json={"name": "Previous year dues", "amountPaise": 1_000_00,
                                                         "dueDate": "2026-06-15"}, headers=w.p)
    tuition = next(h for h in w.c.get("/api/v1/fees/heads", params={"academicYearId": w.year}, headers=w.p).json()
                   if h["name"] == "Tuition" and h["grade"] == 10)
    assert _pay(w, sid, tuition, 5_000_00).status_code == 200
    r = w.c.get("/api/v1/fees/report/export", headers=w.p)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv"), r.text
    head, row = r.text.strip().splitlines()
    assert head == ("admission_no,name,class,parent_phone,previous_due_rupees,tuition_rupees,transport_rupees,"
                    "other_rupees,total_rupees,concession_rupees,net_rupees,paid_rupees,due_rupees,last_paid_on,status")
    assert row == "PDTR000001,Asha,10-B,9876543210,1000.0,20000.0,6000.0,1000.0,28000.0,0.0,28000.0,5000.0,23000.0,2026-06-01,Partial"
    assert len(w.c.get("/api/v1/fees/report/export", params={"status": "partial"}, headers=w.p).text.strip().splitlines()) == 2
    assert len(w.c.get("/api/v1/fees/report/export", params={"status": "paid"}, headers=w.p).text.strip().splitlines()) == 1
    assert w.c.get("/api/v1/fees/report/export", params={"sectionId": w.b10}, headers=w.p).status_code == 200
    assert w.c.get("/api/v1/fees/report/export", params={"sectionId": w.b10}, headers=w.p2).status_code in (403, 404)
    assert w.c.get("/api/v1/fees/report/export", headers=w.t["ana"]).status_code == 403
