"""AI usage per school and day (counts only), kept in the OperationsStore.

The governor (`llm/governor.py`) adds to this after every AI call. It holds no
prompt, answer, name or student id, so it is not student data; it is what a
school's daily allowance is checked against and what the owner's usage report
shows as AI calls and tokens (an estimate of cost is left to the reader: model
prices change).

Written with one atomic upsert, so two instances adding at once never lose a
count and no read-then-write is needed (AGENTS.md section 5.5).
"""
from __future__ import annotations

AI_USAGE_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_usage_daily (
    school_id TEXT NOT NULL,
    usage_day TEXT NOT NULL,
    feature TEXT NOT NULL,
    calls INTEGER NOT NULL DEFAULT 0,
    cache_hits INTEGER NOT NULL DEFAULT 0,
    failures INTEGER NOT NULL DEFAULT 0,
    refused INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (school_id, usage_day, feature)
);
"""

_COLUMNS = ("calls", "cache_hits", "failures", "refused", "input_tokens", "output_tokens", "cache_read_tokens")


class AiUsageMixin:
    """Added to OperationsStore."""

    def add_ai_usage(self, school_id: str, day: str, feature: str, **deltas: int) -> None:
        vals = [max(0, int(deltas.get(c, 0))) for c in _COLUMNS]
        sets = ", ".join(f"{c}={c}+excluded.{c}" for c in _COLUMNS)
        with self._conn_lock:
            self.conn.execute(
                f"INSERT INTO ai_usage_daily (school_id, usage_day, feature, {', '.join(_COLUMNS)})"
                f" VALUES (?,?,?,{','.join('?' * len(_COLUMNS))})"
                f" ON CONFLICT (school_id, usage_day, feature) DO UPDATE SET {sets}",
                (school_id, day, feature, *vals))
            self._commit()

    def ai_tokens_on(self, school_id: str, day: str) -> int:
        r = self._fetchone("SELECT COALESCE(SUM(input_tokens + output_tokens), 0) AS n FROM ai_usage_daily"
                           " WHERE school_id=? AND usage_day=?", (school_id, day))
        return int(r["n"]) if r else 0

    def ai_usage_since(self, school_id: str, since_day: str) -> dict[str, int]:
        r = self._fetchone(
            "SELECT COALESCE(SUM(calls),0) AS calls, COALESCE(SUM(cache_hits),0) AS cache_hits,"
            " COALESCE(SUM(input_tokens),0) AS input_tokens, COALESCE(SUM(output_tokens),0) AS output_tokens,"
            " COALESCE(SUM(cache_read_tokens),0) AS cache_read_tokens FROM ai_usage_daily"
            " WHERE school_id=? AND usage_day>=?", (school_id, since_day)) or {}
        return {k: int(r.get(k) or 0) for k in ("calls", "cache_hits", "input_tokens", "output_tokens",
                                                  "cache_read_tokens")}


class StoreUsageSink:
    """`llm.usage.UsageSink` over an OperationsStore. A system call (no school) is not stored."""

    def __init__(self, store_getter) -> None:
        self._store = store_getter

    def add(self, school_id: str, day: str, feature: str, **deltas: int) -> None:
        if school_id.startswith("_"):
            return
        self._store().add_ai_usage(school_id, day, feature, **deltas)

    def tokens_today(self, school_id: str, day: str) -> int:
        if school_id.startswith("_"):
            return 0
        return self._store().ai_tokens_on(school_id, day)
