"""The governed AI layer inside the real app: the tutor, the store-backed meter, tenant scoping, outages."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from test_tutor import ASK, w  # noqa: F401 - `w` is a fixture

from academicos.llm import usage
from academicos.llm.base import LLMProvider
from academicos.llm.breaker import CircuitBreaker
from academicos.llm.governor import GovernedLLM, Limits
from academicos.llm.sarvam import LLMProviderError
from academicos.operations import tutor_routes
from academicos.operations.routes import store

GOOD = json.dumps({"enough": True, "answer": "Light bounces off a mirror at the same angle.", "sources": ["q3"]})
ASKING = {"subject": "Science", "question": "State the laws of reflection"}


class Provider(LLMProvider):
    model = "fake"

    def __init__(self, reply=GOOD, error=None):
        self.reply, self.error, self.n = reply, error, 0

    @property
    def available(self):
        return True

    def chat(self, messages, *, temperature=0.0, max_tokens=None):
        self.n += 1
        if self.error:
            raise self.error
        usage.report_usage(prompt_tokens=400, completion_tokens=60)
        return self.reply


@pytest.fixture
def install(monkeypatch):
    def put(provider, **limits):
        g = GovernedLLM(provider, breaker=CircuitBreaker(threshold=2),
                        limits=Limits(**{"school_daily_tokens": 10_000, "user_daily_calls": 50, **limits}))
        monkeypatch.setattr(tutor_routes, "get_llm", lambda: g)
        return g
    return put


def _school_of(w):
    return store()._fetchone("SELECT school_id FROM tutor_exchanges ORDER BY created_at DESC LIMIT 1")["school_id"]


def test_a_tutor_doubt_is_answered_by_the_model_and_metered_to_the_askers_school_only(w, install):
    p = Provider()
    install(p)
    a = w.c.post(ASK, json=ASKING, headers=w.s1).json()
    assert a["mode"] == "ai"
    school = _school_of(w)
    day = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    u = store().ai_usage_since(school, day)
    assert u["calls"] == 1 and u["input_tokens"] == 400 and u["output_tokens"] == 60
    other = store()._fetchall("SELECT DISTINCT school_id FROM ai_usage_daily")
    assert [r["school_id"] for r in other] == [school], "only the signed-in student's school is charged"
    store()._fetchall("SELECT * FROM ai_usage_daily")  # no prompt, answer, name or student id is stored
    cols = {r["name"] for r in store()._fetchall("PRAGMA table_info(ai_usage_daily)")}
    assert not cols & {"question", "answer", "student_id", "user_id", "name"}


def test_the_same_doubt_is_a_cache_hit_not_a_second_call(w, install):
    p = Provider()
    install(p)
    w.c.post(ASK, json=ASKING, headers=w.s1)
    w.c.post(ASK, json=ASKING, headers=w.s1)
    assert p.n == 1
    school = _school_of(w)
    assert store().ai_usage_since(school, "2000-01-01")["cache_hits"] == 1


def test_a_provider_outage_still_gives_the_student_the_bank_answer(w, install):
    g = install(Provider(error=LLMProviderError("HTTP 503")))
    for _ in range(4):                                  # the breaker opens after two failures
        r = w.c.post(ASK, json=ASKING, headers=w.s1)
        assert r.status_code == 200 and r.json()["mode"] == "bank"
    assert g.breaker.snapshot()["state"] == "open"


def test_a_school_past_its_allowance_gets_bank_answers_not_an_error(w, install):
    p = Provider()
    install(p, school_daily_tokens=100)                 # the first call spends 460 tokens
    first = w.c.post(ASK, json=ASKING, headers=w.s1).json()
    second = w.c.post(ASK, json={**ASKING, "question": "Explain reflection from a plane mirror"}, headers=w.s1)
    assert first["mode"] == "ai"
    assert second.status_code == 200 and second.json()["mode"] == "bank"
    assert p.n == 1
    assert store().ai_usage_since(_school_of(w), "2000-01-01")["calls"] == 1


def test_usage_adds_up_atomically_per_school_day_feature(w):
    s = store()
    s.add_ai_usage("sch_x", "2026-12-02", "tutor", calls=1, input_tokens=10, output_tokens=5)
    s.add_ai_usage("sch_x", "2026-12-02", "tutor", calls=2, input_tokens=20, cache_hits=1)
    s.add_ai_usage("sch_y", "2026-12-02", "tutor", calls=9, input_tokens=999)
    assert s.ai_tokens_on("sch_x", "2026-12-02") == 35 and s.ai_tokens_on("sch_y", "2026-12-02") == 999
    assert s.ai_usage_since("sch_x", "2026-12-01")["calls"] == 3
    assert s.ai_usage_since("sch_x", "2026-12-03")["calls"] == 0
