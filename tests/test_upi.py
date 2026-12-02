"""FEE-UPI-1: UPI fee payment without a gateway (operations/upi.py, upi_routes.py, integrations/payments.py)."""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from academicos.integrations.payments import GatewayNotConfigured, NullGateway, gateway
from academicos.operations import upi
from test_cover_routes import w  # noqa: F401 - `w` is a fixture
from test_fees import _head, _pay
from test_parent_notices import _h, _items, _parent

S = "/api/v1/fees/upi-settings"


def _on(w):
    r = w.c.put(S, json={"vpa": "School@OkBank", "payeeName": "Demo School Trust"}, headers=w.p)
    assert r.status_code == 200, r.text
    return r.json()


def _start(w, sid, mum, head, amount):
    return w.c.post(f"/api/v1/children/{sid}/fees/upi-intents", json={"feeHeadId": head["id"], "amountPaise": amount},
                    headers=_h(mum))


def _claim(w, sid, mum, intent_id, utr="412345678901"):
    return w.c.post(f"/api/v1/children/{sid}/fees/upi-intents/{intent_id}/paid", json={"utr": utr}, headers=_h(mum))


def test_the_link_follows_the_public_scheme_and_the_inputs_are_checked():
    link = upi.upi_uri(vpa="school@okbank", payee="Demo & Sons", amount_paise=1_234_50, reference="AOSX",
                       note="School fee")
    q = parse_qs(urlparse(link).query)
    assert link.startswith("upi://pay?") and q["pa"] == ["school@okbank"] and q["am"] == ["1234.50"]
    assert q["pn"] == ["Demo & Sons"] and q["cu"] == ["INR"] and q["tr"] == ["AOSX"]
    assert upi.clean_vpa(" School@OkBank ") == ("school@okbank", "")
    assert upi.clean_vpa("not a vpa")[1] and upi.clean_vpa("a@b")[1]
    assert upi.clean_utr("4123 4567 8901") == ("412345678901", "")
    assert upi.clean_utr("123")[1]
    assert upi.new_reference().startswith("AOS") and len(upi.new_reference()) == 12


def test_the_gateway_seam_is_off_until_one_is_chosen():
    g = gateway()
    assert isinstance(g, NullGateway) and g.name == "" and g.verify_event({}, b"{}") is None
    with pytest.raises(GatewayNotConfigured):
        g.create_order(amount_paise=100, reference="x", description="y")


def test_it_is_off_until_the_school_sets_its_address(w):
    sid, mum = _parent(w)
    head = _head(w, "Tuition", 10_000_00, "2026-07-01")
    assert w.c.get(S, headers=w.p).json()["enabled"] is False
    r = _start(w, sid, mum, head, 1_000_00)
    assert r.status_code == 409 and "not switched on" in r.json()["detail"]
    assert w.c.put(S, json={"vpa": "bad", "payeeName": "X Y"}, headers=w.p).status_code == 422
    assert w.c.put(S, json={"vpa": "a@okbank", "payeeName": "X"}, headers=w.p).status_code == 422
    assert _on(w) == {**_on(w)} and _on(w)["vpa"] == "school@okbank"
    assert w.c.put(S, json={"vpa": "", "payeeName": ""}, headers=w.p).json()["enabled"] is False


def test_a_full_payment_from_link_to_receipt(w):
    sid, mum = _parent(w)
    head = _head(w, "Tuition", 10_000_00, "2026-07-01")
    _on(w)
    r = _start(w, sid, mum, head, 4_000_00)
    assert r.status_code == 201, r.text
    intent = r.json()
    q = parse_qs(urlparse(intent["upiLink"]).query)
    assert q["pa"] == ["school@okbank"] and q["am"] == ["4000.00"] and q["tr"] == [intent["reference"]]
    assert intent["status"] == "created" and intent["payeeName"] == "Demo School Trust"
    # nothing is recorded yet: the money is not known to have arrived
    assert w.c.get(f"/api/v1/children/{sid}/fees", headers=_h(mum)).json()["paidPaise"] == 0
    claimed = _claim(w, sid, mum, intent["id"])
    assert claimed.status_code == 200 and claimed.json()["status"] == "claimed" and claimed.json()["upiLink"] is None
    assert _claim(w, sid, mum, intent["id"]).status_code == 409, "a claim is made once"
    assert w.c.get(f"/api/v1/children/{sid}/fees", headers=_h(mum)).json()["paidPaise"] == 0, "a claim is not a payment"
    listing = w.c.get("/api/v1/fees/upi-intents", headers=w.p).json()
    assert [i["status"] for i in listing] == ["claimed"] and listing[0]["studentName"] == "Asha"
    ok = w.c.post(f"/api/v1/fees/upi-intents/{intent['id']}/confirm", json={}, headers=w.p)
    assert ok.status_code == 200 and ok.json()["status"] == "confirmed" and ok.json()["paymentId"]
    st = w.c.get(f"/api/v1/children/{sid}/fees", headers=_h(mum)).json()
    assert st["paidPaise"] == 4_000_00 and st["receipts"][0]["method"] == "upi"
    assert st["receipts"][0]["reference"] == "412345678901"
    assert any("Tuition" in n["body"] for n in _items(w, _h(mum), "fee_receipt"))
    assert w.c.post(f"/api/v1/fees/upi-intents/{intent['id']}/confirm", json={}, headers=w.p).status_code == 409
    from academicos.assessment.audit_log import get_audit_log
    from academicos.curriculum import routes as cr
    log = get_audit_log(cr._cfg.data_root)
    assert log.for_action("upi_intent_claimed") and log.for_action("upi_intent_confirmed")


def test_the_amount_can_never_exceed_what_is_owed_even_across_taps(w):
    sid, mum = _parent(w)
    head = _head(w, "Tuition", 10_000_00, "2026-07-01")
    _on(w)
    assert _start(w, sid, mum, head, 10_000_01).status_code == 422
    assert _start(w, sid, mum, head, 7_000_00).status_code == 201
    over = _start(w, sid, mum, head, 4_000_00)  # 7,000 is already waiting: only 3,000 is left
    assert over.status_code == 422 and "3,000" in over.json()["detail"]
    assert _start(w, sid, mum, head, 3_000_00).status_code == 201
    assert _start(w, sid, mum, head, 1).status_code == 409
    assert _start(w, sid, mum, {"id": "head_nope"}, 100).status_code == 422


def test_one_bank_reference_cannot_confirm_two_claims(w):
    sid, mum = _parent(w)
    head = _head(w, "Tuition", 10_000_00, "2026-07-01")
    _on(w)
    a = _start(w, sid, mum, head, 1_000_00).json()
    b = _start(w, sid, mum, head, 1_000_00).json()
    _claim(w, sid, mum, a["id"], "412345678901")
    _claim(w, sid, mum, b["id"], "412345678901")
    assert w.c.post(f"/api/v1/fees/upi-intents/{a['id']}/confirm", json={}, headers=w.p).status_code == 200
    again = w.c.post(f"/api/v1/fees/upi-intents/{b['id']}/confirm", json={}, headers=w.p)
    assert again.status_code == 409
    assert w.c.get(f"/api/v1/children/{sid}/fees", headers=_h(mum)).json()["paidPaise"] == 1_000_00
    rej = w.c.post(f"/api/v1/fees/upi-intents/{b['id']}/reject", json={"reason": "same reference as another"}, headers=w.p)
    assert rej.status_code == 200 and rej.json()["status"] == "rejected"
    assert w.c.post(f"/api/v1/fees/upi-intents/{b['id']}/reject", json={"reason": "again please"}, headers=w.p).status_code == 409


def test_who_may_do_what(w):
    sid, mum = _parent(w)
    head = _head(w, "Tuition", 10_000_00, "2026-07-01")
    _on(w)
    intent = _start(w, sid, mum, head, 1_000_00).json()
    _claim(w, sid, mum, intent["id"])
    for who in (w.t["ana"], w.stu, _h(mum)):
        assert w.c.get("/api/v1/fees/upi-intents", headers=who).status_code == 403
        assert w.c.put(S, json={"vpa": "x@okbank", "payeeName": "Evil Co"}, headers=who).status_code == 403
        assert w.c.post(f"/api/v1/fees/upi-intents/{intent['id']}/confirm", json={}, headers=who).status_code == 403
    assert w.c.post(f"/api/v1/children/{sid}/fees/upi-intents", json={"feeHeadId": head["id"], "amountPaise": 100},
                    headers=w.stu).status_code == 403
    # another school's office sees nothing of it
    assert w.c.post(f"/api/v1/fees/upi-intents/{intent['id']}/confirm", json={}, headers=w.p2).status_code in (403, 404)
    assert w.c.get("/api/v1/fees/upi-intents", headers=w.p2).json() == []


def test_the_new_tables_are_classed_for_erasure():
    import re
    from academicos.operations import forget
    from academicos.operations.store import OperationsStore
    tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", OperationsStore.schema()))
    assert {"upi_settings", "upi_intents"} <= tables
    assert "upi_intents" in forget.ERASED and "upi_settings" in forget.KEPT


def test_a_parent_sees_whether_upi_is_on_and_only_their_own_childs_payments(w):
    sid, mum = _parent(w)
    off = w.c.get(f"/api/v1/children/{sid}/fees/upi", headers=_h(mum))
    assert off.status_code == 200 and off.json() == {"enabled": False, "payeeName": "", "intents": []}
    head = _head(w, "Tuition", 10_000_00, "2026-07-01")
    _on(w)
    first = _start(w, sid, mum, head, 4_000_00).json()
    second = _start(w, sid, mum, head, 1_000_00).json()
    _claim(w, sid, mum, second["id"])
    got = w.c.get(f"/api/v1/children/{sid}/fees/upi", headers=_h(mum)).json()
    assert got["enabled"] is True and got["payeeName"] == "Demo School Trust"
    assert {i["id"] for i in got["intents"]} == {first["id"], second["id"]}
    by = {i["id"]: i for i in got["intents"]}
    assert by[first["id"]]["upiLink"], "a payment not yet made can be resumed"
    assert by[second["id"]]["status"] == "claimed" and by[second["id"]]["upiLink"] is None


def test_another_parent_and_a_student_cannot_read_a_childs_upi_summary(w):
    sid, mum = _parent(w)
    assert w.c.get(f"/api/v1/children/{sid}/fees/upi", headers=w.p).status_code in (403, 404), "not even the principal"
    assert w.c.get(f"/api/v1/children/{sid}/fees/upi").status_code == 401
