"""The layer every product AI call goes through.

`GovernedLLM` wraps a provider (Claude by default, Sarvam as the swappable
alternative) and adds, in this order: tenant scope, quota, PII removal and the
standing prompt rule, a per-school response cache, a circuit breaker, an
optional fallback provider, and usage metering.

Tenancy
-------
A call runs inside `llm_scope(school_id=..., user_id=..., feature=...)`, set by
the route from the *signed-in user*, never from a request body. The scope
decides which school's quota is charged and which school's cache namespace is
read. A call with no school in scope is a system call (curriculum extraction, the
CLI): it is metered under "_system", it is never cached, and nothing a school
sent can reach it. The cache key starts with the school id, so an identical
prompt from two schools is two entries, and one school can never be served
another's answer.

Failure
-------
Every failure here is an `LLMProviderError` (or a subclass), which is what the
callers already catch to fall back: the tutor shows the reviewed bank answer,
marking asks the teacher to mark. Nothing in this module raises anything else
for a provider problem, and a metering failure never fails a call.

Limits are per process: with one Cloud Run instance that is the whole service;
with two, a school could spend up to twice its quota in a day. The usage totals
themselves are shared (they go to the database), so the next call sees them.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import os
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from .base import LLMProvider
from .breaker import CircuitBreaker, CircuitOpen
from .budget import LLMBudgetExceeded
from .sanitize import sanitize_messages
from .sarvam import LLMProviderError
from . import usage as usage_mod

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
SYSTEM_SCHOOL = "_system"


class QuotaExceeded(LLMProviderError):
    """A school or a user has used today's AI allowance. Callers fall back as for any outage."""


class ProviderUnavailable(LLMProviderError):
    """The provider is down (breaker open) and no fallback answered."""


@dataclass(frozen=True)
class LLMScope:
    school_id: str | None
    user_id: str | None = None
    feature: str = "chat"


_scope: contextvars.ContextVar[LLMScope | None] = contextvars.ContextVar("academicos_llm_scope", default=None)


def current_scope() -> LLMScope | None:
    return _scope.get()


@contextmanager
def llm_scope(*, school_id: str | None, user_id: str | None = None, feature: str = "chat") -> Iterator[LLMScope]:
    scope = LLMScope(school_id or None, user_id or None, feature)
    token = _scope.set(scope)
    try:
        yield scope
    finally:
        _scope.reset(token)


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, "").strip() or default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Limits:
    """0 means no limit."""
    school_daily_tokens: int = 1_000_000
    user_daily_calls: int = 60
    max_output_tokens: int = 4096
    cache_ttl_s: int = 3600
    cache_entries: int = 500

    @classmethod
    def from_env(cls) -> "Limits":
        d = cls()
        return cls(school_daily_tokens=_env_int("ACOS_LLM_SCHOOL_DAILY_TOKENS", d.school_daily_tokens),
                   user_daily_calls=_env_int("ACOS_LLM_USER_DAILY_CALLS", d.user_daily_calls),
                   max_output_tokens=_env_int("ACOS_LLM_MAX_OUTPUT_TOKENS", d.max_output_tokens),
                   cache_ttl_s=_env_int("ACOS_LLM_CACHE_TTL_S", d.cache_ttl_s),
                   cache_entries=_env_int("ACOS_LLM_CACHE_ENTRIES", d.cache_entries))


class _Cache:
    """Bounded LRU with a TTL. Entries live in memory only and die with the process."""

    def __init__(self, entries: int, ttl_s: int, clock=time.monotonic) -> None:
        self._max, self._ttl, self._clock = entries, ttl_s, clock
        self._data: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = self.misses = 0

    def get(self, key: str) -> str | None:
        with self._lock:
            hit = self._data.get(key)
            if hit is None or self._clock() - hit[0] > self._ttl:
                self._data.pop(key, None)
                self.misses += 1
                return None
            self._data.move_to_end(key)
            self.hits += 1
            return hit[1]

    def put(self, key: str, value: str) -> None:
        with self._lock:
            self._data[key] = (self._clock(), value)
            self._data.move_to_end(key)
            while len(self._data) > self._max:
                self._data.popitem(last=False)

    def __len__(self) -> int:
        return len(self._data)


def _provider_fault(exc: Exception) -> bool:
    """Whether a failure says the provider is unhealthy (as opposed to this one request being wrong)."""
    status = getattr(exc, "status", None)
    return status not in (400, 413, 422)


class GovernedLLM(LLMProvider):
    def __init__(self, primary: LLMProvider, *, fallback: LLMProvider | None = None,
                 breaker: CircuitBreaker | None = None, limits: Limits | None = None,
                 sink: Any = None, clock=None) -> None:
        self.primary, self.fallback = primary, fallback
        self.breaker = breaker or CircuitBreaker()
        self.limits = limits or Limits.from_env()
        self._sink = sink
        self._now = clock or (lambda: datetime.now(IST))
        self._cache = _Cache(self.limits.cache_entries, self.limits.cache_ttl_s)
        self._user_calls: dict[tuple[str, str, str], int] = {}
        self._user_lock = threading.Lock()

    # ----------------------------------------------------------------- surface

    @property
    def available(self) -> bool:
        return self.primary.available or bool(self.fallback and self.fallback.available)

    @property
    def model(self) -> str:
        return getattr(self.primary, "model", "")

    def snapshot(self) -> dict:
        return {"breaker": self.breaker.snapshot(), "cacheEntries": len(self._cache),
                "cacheHits": self._cache.hits, "cacheMisses": self._cache.misses,
                "fallbackConfigured": self.fallback is not None,
                "limits": {"schoolDailyTokens": self.limits.school_daily_tokens,
                           "userDailyCalls": self.limits.user_daily_calls}}

    # -------------------------------------------------------------------- calls

    def _sink_(self):
        return self._sink or usage_mod.sink()

    def _meter(self, school: str, day: str, feature: str, **deltas: int) -> None:
        try:
            self._sink_().add(school, day, feature, **deltas)
        except Exception:  # noqa: BLE001 - metering must never fail a call
            log.warning("AI usage metering failed", exc_info=True)

    def _check_quota(self, scope: LLMScope, school: str, day: str) -> None:
        lim = self.limits
        if lim.school_daily_tokens and scope.school_id:
            try:
                used = self._sink_().tokens_today(school, day)
            except Exception:  # noqa: BLE001 - if usage cannot be read, do not block teaching
                log.warning("AI usage read failed", exc_info=True)
                used = 0
            if used >= lim.school_daily_tokens:
                self._meter(school, day, scope.feature, refused=1)
                raise QuotaExceeded("this school has used today's AI allowance")
        if lim.user_daily_calls and scope.school_id and scope.user_id:
            key = (school, scope.user_id, day)
            with self._user_lock:
                if len(self._user_calls) > 20_000:       # bound memory; yesterday's counters are dead weight
                    self._user_calls = {k: v for k, v in self._user_calls.items() if k[2] == day}
                n = self._user_calls.get(key, 0)
                if n >= lim.user_daily_calls:
                    self._meter(school, day, scope.feature, refused=1)
                    raise QuotaExceeded("you have used today's AI allowance")
                self._user_calls[key] = n + 1

    @staticmethod
    def _cache_key(school: str, model: str, messages: list[dict[str, str]], max_tokens: int | None) -> str:
        body = json.dumps([school, model, messages, max_tokens], sort_keys=True, ensure_ascii=False)
        return f"{school}:{hashlib.sha256(body.encode()).hexdigest()}"

    def chat(self, messages: list[dict[str, str]], *, temperature: float = 0.0,
             max_tokens: int | None = None, operation: str | None = None) -> str:
        scope = _scope.get() or LLMScope(None)
        school = scope.school_id or SYSTEM_SCHOOL
        feature = operation or scope.feature
        day = self._now().date().isoformat()
        cap = self.limits.max_output_tokens
        if cap and max_tokens:
            max_tokens = min(max_tokens, cap)

        self._check_quota(scope, school, day)
        safe = sanitize_messages(messages)

        key = None
        if scope.school_id and self.limits.cache_entries and self.limits.cache_ttl_s:
            key = self._cache_key(school, self.model, safe, max_tokens)
            cached = self._cache.get(key)
            if cached is not None:
                self._meter(school, day, feature, cache_hits=1)
                return cached

        text = self._call_chain(safe, temperature, max_tokens, feature, school, day)
        if key is not None:
            self._cache.put(key, text)
        return text

    def _call_chain(self, messages, temperature, max_tokens, feature, school, day) -> str:
        last: Exception | None = None
        for index, provider in enumerate([self.primary] + ([self.fallback] if self.fallback else [])):
            if not provider.available:
                continue
            guarded = index == 0
            if guarded:
                try:
                    self.breaker.before_call()
                except CircuitOpen as exc:
                    last = ProviderUnavailable(str(exc))
                    continue
            try:
                with usage_mod.collect() as used:
                    text = provider.chat(messages, temperature=temperature, max_tokens=max_tokens)
            except LLMBudgetExceeded:
                if guarded:
                    self.breaker.release_probe()
                raise
            except ValueError:
                if guarded:
                    self.breaker.release_probe()
                raise
            except LLMProviderError as exc:
                last = exc
                self._meter(school, day, feature, failures=1)
                if guarded:
                    if _provider_fault(exc):
                        self.breaker.failure()
                    else:
                        self.breaker.release_probe()
                log.warning("AI provider %s failed: %s", type(provider).__name__, str(exc)[:200])
                continue
            except Exception as exc:  # noqa: BLE001 - an unexpected provider bug is an outage, not a crash
                last = LLMProviderError(f"AI provider error: {type(exc).__name__}")
                self._meter(school, day, feature, failures=1)
                if guarded:
                    self.breaker.failure()
                log.exception("AI provider %s raised", type(provider).__name__)
                continue
            if guarded:
                self.breaker.success()
            inp, out = used["input_tokens"], used["output_tokens"]
            if not used["reported"]:       # a provider that gave no usage: estimate, 4 characters a token
                inp = sum(len(m.get("content") or "") for m in messages) // 4
                out = len(text) // 4
            self._meter(school, day, feature, calls=1, input_tokens=inp, output_tokens=out,
                        cache_read_tokens=used["cache_read_tokens"])
            return text
        if isinstance(last, LLMProviderError):
            raise last
        raise ProviderUnavailable("no AI provider is configured")
