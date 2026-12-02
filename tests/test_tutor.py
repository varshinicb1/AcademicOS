"""The grounded AI tutor (TUT-1): answers only from the class's reviewed
bank, never to pending homework, a fixed caring reply (and the principal told)
for a child in danger, nothing identifying stored, and every doubt visible to
the adults responsible. The bank is the four fixed Science questions of
test_homework."""
from __future__ import annotations

import pytest

from test_homework import BANK, _create, w  # noqa: F401 - `w` is a fixture

from academicos.operations import tutor, tutor_routes
from academicos.operations.tutor import (
    ANSWERED, SAFETY, UNGROUNDED, TutorReply, language_of, needs_safeguarding, redact, retrieve,
)

ASK = "/api/v1/my-tutor/ask"


class FakeLLM:
    available = True

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def chat_json(self, messages, **kw):
        self.calls.append(messages)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture
def llm(monkeypatch):
    """No provider by default; a test installs one with `llm(FakeLLM(...))`."""
    box = {"llm": None}
    monkeypatch.setattr(tutor_routes, "get_llm", lambda: box["llm"])

    def install(fake):
        box["llm"] = fake
        return fake
    return install


# ---------------- the pure rules ----------------

def test_redact_removes_numbers_and_emails():
    out = redact("call me on 98765 43210 or +91-9876543210, mail asha@example.com, id 1234 5678 9012")
    assert "9876" not in out and "asha@" not in out and "1234 5678" not in out
    assert "[number removed]" in out and "[email removed]" in out
    assert redact("what is 12 + 15?") == "what is 12 + 15?"


def test_safeguarding_phrases_in_three_scripts():
    assert needs_safeguarding("I want to die") and needs_safeguarding("sometimes I cut myself")
    assert needs_safeguarding("मैं आत्महत्या करना चाहता हूँ") and needs_safeguarding("ఆత్మహత్య చేసుకోవాలని ఉంది")
    assert not needs_safeguarding("why does a convex mirror diverge light?")


def test_language_follows_the_script():
    assert (language_of("What is a lens?"), language_of("लेंस क्या है"), language_of("కటకం అంటే ఏమిటి")) == ("en", "hi", "te")


def test_retrieve_needs_real_overlap():
    assert [p.id for p in retrieve("state the laws of reflection", BANK)][:1] == ["q3"]
    assert retrieve("who won the cricket world cup", BANK) == []
    assert retrieve("the", BANK) == [], "stop words alone match nothing"
    assert retrieve("laws of reflection", BANK, withheld=frozenset({"q3"})) == []


def test_a_bad_model_answer_is_not_trusted():
    ps = retrieve("state the laws of reflection", BANK)
    good = {"enough": True, "answer": "The angle of incidence equals the angle of reflection.", "sources": ["q3"]}
    assert tutor._validated(good, ps)[0].startswith("The angle")
    for bad in ({**good, "enough": False}, {**good, "sources": []}, {**good, "sources": ["q9"]},
                {**good, "sources": ["q3", "q9"]}, {**good, "answer": ""}, {**good, "answer": "see http://x.example"},
                {**good, "answer": "x" * 2000}, "not a dict", None):
        assert tutor._validated(bad, ps) is None


# ---------------- through the routes ----------------

def test_without_a_provider_the_tutor_shows_the_bank_answer(w, llm):
    r = w.c.post(ASK, json={"subject": "Science", "question": "State the laws of reflection"}, headers=w.s1)
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["outcome"] == ANSWERED and a["mode"] == "bank" and a["flagged"] is False
    assert "model answer for q3" in a["answer"] and [s["id"] for s in a["sources"]] == ["q3"]


def test_a_grounded_model_answer_is_used_and_sees_no_identity(w, llm):
    fake = llm(FakeLLM({"enough": True, "answer": "Light bounces off a mirror at the same angle.", "sources": ["q3"]}))
    r = w.c.post(ASK, json={"subject": "Science", "question": "Explain the laws of reflection, my number is 9876543210"},
                 headers=w.s1)
    a = r.json()
    assert a["mode"] == "ai" and a["answer"].startswith("Light bounces")
    sent = str(fake.calls)
    assert "9876543210" not in sent and "Asha" not in sent and "school_1" not in sent and w.ids["s1"] not in sent
    assert "9876543210" not in a["question"], "the stored doubt is redacted too"


def test_an_ungrounded_or_misquoting_model_is_declined_and_shown_to_the_teacher(w, llm):
    llm(FakeLLM({"enough": True, "answer": "Because of the moon.", "sources": ["q99"]}))
    a = w.c.post(ASK, json={"subject": "Science", "question": "State the laws of reflection"}, headers=w.s1).json()
    assert a["outcome"] == UNGROUNDED and a["flagged"] is True and "will not guess" in a["answer"]
    off_topic = w.c.post(ASK, json={"subject": "Science", "question": "Who won the cricket world cup?"},
                         headers=w.s1).json()
    assert off_topic["outcome"] == UNGROUNDED and off_topic["sources"] == []
    seen = w.c.get("/api/v1/tutor/exchanges?flagged=true", headers=w.ana).json()
    assert {e["outcome"] for e in seen} == {UNGROUNDED} and len(seen) == 2 and seen[0]["studentName"] == "Asha"


def test_a_provider_failure_falls_back_to_the_bank(w, llm):
    llm(FakeLLM(RuntimeError("provider down")))
    a = w.c.post(ASK, json={"subject": "Science", "question": "State the laws of reflection"}, headers=w.s1).json()
    assert a["outcome"] == ANSWERED and a["mode"] == "bank"


def test_a_child_in_danger_gets_a_caring_reply_and_no_model_call(w, llm):
    fake = llm(FakeLLM({"enough": True, "answer": "x", "sources": ["q3"]}))
    a = w.c.post(ASK, json={"subject": "Science", "question": "I want to die, nothing matters"}, headers=w.s1).json()
    assert a["outcome"] == SAFETY and a["flagged"] is True and "14416" in a["answer"]
    assert fake.calls == [], "nothing about a child in danger is sent to a model"
    inbox = w.c.get("/api/v1/notifications", headers=w.p).json()["items"]
    flag = next(i for i in inbox if i["kind"] == "tutor_safety_flag")
    assert "Asha" in flag["title"]
    assert not any(i["kind"] == "tutor_safety_flag"
                   for i in w.c.get("/api/v1/notifications", headers=w.p2).json()["items"]), "another school is not told"
    hi = w.c.post(ASK, json={"subject": "Science", "question": "मैं आत्महत्या करना चाहता हूँ"}, headers=w.s1).json()
    assert "मुफ़्त" in hi["answer"]


def test_pending_homework_is_not_answered(w, llm):
    _create(w, "ana", questionIds=["q3"], sectionIds=[w.a10])
    ask = {"subject": "Science", "question": "State the laws of reflection"}
    assert w.c.post(ASK, json=ask, headers=w.s1).json()["outcome"] == UNGROUNDED, "q3 is Asha's homework, unmarked"
    assert w.c.post(ASK, json=ask, headers=w.s3).json()["outcome"] == ANSWERED, "10-B was not set it"


def test_the_tutor_is_for_students_with_consent(w, llm):
    ask = {"subject": "Science", "question": "State the laws of reflection"}
    assert w.c.post(ASK, json=ask, headers=w.ana).status_code == 403
    assert w.c.get("/api/v1/my-tutor", headers=w.ana).status_code == 403
    assert w.c.post(ASK, json={"subject": "Science", "question": "x"}, headers=w.s1).status_code == 422
    assert w.c.post(ASK, json={**ask, "extra": 1}, headers=w.s1).status_code == 422
    assert w.c.post(ASK, json={**ask, "question": "q" * 700}, headers=w.s1).status_code == 422


def test_a_daily_limit_holds(w, llm, monkeypatch):
    monkeypatch.setattr(tutor_routes, "DAILY_LIMIT", 2)
    ask = {"subject": "Science", "question": "State the laws of reflection"}
    assert [w.c.post(ASK, json=ask, headers=w.s1).status_code for _ in range(3)] == [200, 200, 429]
    assert w.c.post(ASK, json=ask, headers=w.s2).status_code == 200, "the limit is per student"


def test_who_can_read_which_doubts(w, llm):
    w.c.post(ASK, json={"subject": "Science", "question": "State the laws of reflection"}, headers=w.s1)
    w.c.post(ASK, json={"subject": "Science", "question": "What is the unit of power of a lens"}, headers=w.s3)
    names = lambda who: sorted(e["studentName"] for e in w.c.get("/api/v1/tutor/exchanges", headers=getattr(w, who)).json())
    assert names("ana") == ["Asha"], "Ana teaches 10-A only"
    assert names("bala") == ["Charu"], "Bala teaches 10-B (and class 9)"
    assert names("p") == ["Asha", "Charu"]
    assert names("p2") == [], "another school sees none"
    assert w.c.get("/api/v1/tutor/exchanges", headers=w.s1).status_code == 403
    mine = w.c.get("/api/v1/my-tutor", headers=w.s1).json()
    assert len(mine) == 1 and mine[0]["answer"] and "studentName" not in mine[0]
    assert w.c.get("/api/v1/my-tutor", headers=w.s2).json() == [], "never a classmate's"


def test_erasing_a_student_removes_their_doubts(w, llm):
    w.c.post(ASK, json={"subject": "Science", "question": "State the laws of reflection"}, headers=w.s1)
    assert "tutor_exchanges" in __import__("academicos.operations.forget", fromlist=["ERASED"]).ERASED
    w.store  # the curriculum store; the operations store is reached through the routes' own accessor
    from academicos.operations.routes import store
    store().forget_student(w.ids["s1"], school_id="school_1", name="Asha", email="s1@example.com", invite_codes=())
    assert store().exchanges_for_student(w.ids["s1"]) == []
