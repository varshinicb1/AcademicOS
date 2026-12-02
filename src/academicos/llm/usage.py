"""Where AI usage is counted, per school and per day.

Counts only: calls, cache hits, token totals. Never prompts, answers, names or
student ids, so the table holds no personal data. `UsageSink` is the seam; the
default keeps counts in memory (tests, CLI), and the app registers the
OperationsStore-backed sink at startup so the totals survive a restart and feed
the owner's usage report.
"""
from __future__ import annotations

import threading
from collections import defaultdict
from typing import Protocol

FIELDS = ("calls", "cache_hits", "failures", "refused", "input_tokens", "output_tokens", "cache_read_tokens")


class UsageSink(Protocol):
    def add(self, school_id: str, day: str, feature: str, **deltas: int) -> None: ...
    def tokens_today(self, school_id: str, day: str) -> int: ...


class MemoryUsage:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rows: dict[tuple[str, str, str], dict[str, int]] = defaultdict(lambda: dict.fromkeys(FIELDS, 0))

    def add(self, school_id: str, day: str, feature: str, **deltas: int) -> None:
        with self._lock:
            row = self._rows[(school_id, day, feature)]
            for k, v in deltas.items():
                if k in row:
                    row[k] += int(v)

    def tokens_today(self, school_id: str, day: str) -> int:
        with self._lock:
            return sum(r["input_tokens"] + r["output_tokens"]
                       for (s, d, _), r in self._rows.items() if s == school_id and d == day)

    def rows(self) -> dict:
        with self._lock:
            return {k: dict(v) for k, v in self._rows.items()}


_sink: UsageSink = MemoryUsage()


def sink() -> UsageSink:
    return _sink


def set_sink(new: UsageSink) -> UsageSink:
    """Replace the process-wide sink; returns the previous one (test isolation)."""
    global _sink
    old, _sink = _sink, new
    return old


# --- per-call token reporting ------------------------------------------------
# A provider reports what the API billed for one call; whoever is collecting for
# the current request (the governor) adds it up. A context variable keeps this
# out of every signature in between.
import contextvars
from contextlib import contextmanager

_collector: contextvars.ContextVar[dict | None] = contextvars.ContextVar("academicos_llm_usage", default=None)


def report_usage(*, prompt_tokens: int = 0, completion_tokens: int = 0, cache_read_tokens: int = 0) -> None:
    c = _collector.get()
    if c is not None:
        c["input_tokens"] += max(0, int(prompt_tokens))
        c["output_tokens"] += max(0, int(completion_tokens))
        c["cache_read_tokens"] += max(0, int(cache_read_tokens))
        c["reported"] = True


@contextmanager
def collect():
    box = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "reported": False}
    token = _collector.set(box)
    try:
        yield box
    finally:
        _collector.reset(token)
