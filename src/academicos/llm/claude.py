"""Claude (Anthropic Messages API) behind the `LLMProvider` seam.

Plain `requests`, the same transport `SarvamLLM` uses: product code never imports
a vendor SDK (AGENTS.md section 5.8), so the core stays runnable offline and the
provider stays swappable. The wire format below is the documented Messages API.

What this client does, and why
------------------------------
* **The key is read from the environment, never from code or config files**:
  `ANTHROPIC_API_KEY` (Secret Manager injects it on Cloud Run) or
  `ACOS_ANTHROPIC_API_KEY`. The bootstrap placeholder counts as no key.
* **System prompts are cached.** The (long, stable) system block carries
  `cache_control`, so repeat calls with the same instructions read it at a
  fraction of the input price. Volatile content (the student's doubt, the answer
  being marked) always sits in the user turn, after the cache breakpoint.
  Prefixes under the model's minimum silently do not cache; that is harmless.
* **No sampling parameters.** Current Claude models reject non-default
  `temperature`/`top_p`; consistency comes from `effort` and from the schema the
  callers validate, so `temperature` is accepted for interface compatibility and
  not sent.
* **Effort is set per call**, not left at the model default. A tutor doubt or a
  one-answer marking decision does not need deep reasoning; thinking tokens are
  billed as output, so a low effort is the largest single token saving.
* **`max_tokens` has a floor**, because adaptive thinking spends the same budget:
  a caller asking for 600 must not get a reply cut off mid-thought.
* **A refusal or a truncated reply is an error**, never an empty answer, so every
  caller's existing fallback (bank answer, "teacher must mark this") runs.
* **Retries** use the same full-jitter policy as every other provider
  (`llm/resilience.py`); 529 ("overloaded") is retryable here as well.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from ..config import credential_or_none
from .base import LLMProvider
from .budget import consume_budget
from .resilience import RetryPolicy, is_retryable_status, parse_retry_after
from .sarvam import LLMProviderError
from .telemetry import TELEMETRY, LLMCallRecord, now_ms
from .usage import report_usage

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.anthropic.com"
API_VERSION = "2023-06-01"

# Model ids as published (no date suffix). The tier names are what the product
# asks for; the ids can be overridden per deployment (ACOS_CLAUDE_MODEL_*).
MODEL_SMALL = "claude-haiku-5-5"      # short, structured, high-volume
MODEL_STANDARD = "claude-sonnet-5-5"  # tutoring, marking, extraction

DEFAULT_MAX_TOKENS = 1024
MIN_MAX_TOKENS = 1024
DEFAULT_MAX_PROMPT_CHARS = 200_000
DEFAULT_EFFORT = "low"
_EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})
RETRYABLE_EXTRA = frozenset({529})
LLM_RETRY_POLICY = RetryPolicy(max_attempts=3, base_delay_s=1.0, max_delay_s=15.0)


def api_key() -> str | None:
    return credential_or_none("ANTHROPIC_API_KEY") or credential_or_none("ACOS_ANTHROPIC_API_KEY")


def _status_error(message: str, status: int) -> LLMProviderError:
    err = LLMProviderError(message)
    err.status = status  # lets the governor tell "this request is wrong" from "the provider is unwell"
    return err


class ClaudeLLM(LLMProvider):
    def __init__(self, api_key_: str | None = None, *, model: str = MODEL_STANDARD,
                 base_url: str = DEFAULT_BASE_URL, timeout: float = 60.0, effort: str = DEFAULT_EFFORT,
                 policy: RetryPolicy | None = None, max_tokens: int = DEFAULT_MAX_TOKENS,
                 max_prompt_chars: int = DEFAULT_MAX_PROMPT_CHARS, cache_system: bool = True,
                 sleep=time.sleep, telemetry=TELEMETRY) -> None:
        explicit = (api_key_ or "").strip()
        self.api_key = explicit or api_key() or ""
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.effort = effort if effort in _EFFORTS else DEFAULT_EFFORT
        self.policy = policy or LLM_RETRY_POLICY
        self.max_tokens = max_tokens
        self.max_prompt_chars = max_prompt_chars
        self.cache_system = cache_system
        self._sleep = sleep
        self._telemetry = telemetry

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    # ------------------------------------------------------------------ request

    @staticmethod
    def split_messages(messages: list[dict[str, str]]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        """(system blocks, conversation). System text goes to the top-level
        `system` field; the API has no system role inside `messages` for this use."""
        system: list[str] = []
        convo: list[dict[str, str]] = []
        for m in messages:
            content = str(m.get("content") or "")
            if m.get("role") == "system":
                if content:
                    system.append(content)
            else:
                role = "assistant" if m.get("role") == "assistant" else "user"
                convo.append({"role": role, "content": content})
        if not convo or convo[0]["role"] != "user":
            raise ValueError("Claude LLM: the conversation must start with a user message")
        blocks = [{"type": "text", "text": t} for t in system]
        return blocks, convo

    def build_payload(self, messages: list[dict[str, str]], max_tokens: int | None) -> dict[str, Any]:
        system, convo = self.split_messages(messages)
        if system and self.cache_system:
            system[-1] = {**system[-1], "cache_control": {"type": "ephemeral"}}
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max(MIN_MAX_TOKENS, int(max_tokens or self.max_tokens)),
            "messages": convo,
            "output_config": {"effort": self.effort},
        }
        if system:
            payload["system"] = system
        return payload

    def chat(self, messages: list[dict[str, str]], *, temperature: float = 0.0,
             max_tokens: int | None = None, operation: str = "chat") -> str:
        del temperature  # not sent: see the module docstring
        if not self.available:
            raise LLMProviderError("Claude LLM: no API key (set ANTHROPIC_API_KEY)")
        prompt_chars = sum(len(m.get("content") or "") for m in messages)
        if prompt_chars > self.max_prompt_chars:
            raise ValueError(f"Claude LLM: prompt is {prompt_chars} chars, over the {self.max_prompt_chars} "
                             "limit -- refusing to send")
        import requests

        payload = self.build_payload(messages, max_tokens)
        url = f"{self.base_url}/v1/messages"
        headers = {"x-api-key": self.api_key, "anthropic-version": API_VERSION,
                   "content-type": "application/json"}
        last_error: Exception | None = None
        for attempt in range(self.policy.max_attempts):
            consume_budget(operation)
            started = now_ms()
            try:
                response = requests.post(url, json=payload, headers=headers, timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_error = exc
                self._record(operation, attempt, ok=False, started=started, prompt_chars=prompt_chars,
                             error=type(exc).__name__)
                if not self.policy.should_retry(attempt, retryable=True):
                    raise LLMProviderError(f"Claude LLM: {type(exc).__name__} after {attempt + 1} attempt(s)") from exc
                self._sleep(self.policy.delay_for(attempt))
                continue
            status = response.status_code
            if is_retryable_status(status) or status in RETRYABLE_EXTRA:
                self._record(operation, attempt, ok=False, started=started, prompt_chars=prompt_chars,
                             status_code=status, error=f"HTTP {status}")
                if not self.policy.should_retry(attempt, retryable=True):
                    raise _status_error(f"Claude LLM: HTTP {status} after {attempt + 1} attempt(s)", status)
                self._sleep(self.policy.delay_for(attempt, retry_after_s=parse_retry_after(response.headers)))
                continue
            if status >= 400:
                # Deterministic for this request. The body is logged truncated; the
                # request (which holds the prompt) never is.
                self._record(operation, attempt, ok=False, started=started, prompt_chars=prompt_chars,
                             status_code=status, error=f"HTTP {status}")
                raise _status_error(f"Claude LLM: HTTP {status} (not retryable): {(response.text or '')[:200]}", status)
            text, usage = self._read(response)
            self._record(operation, attempt, ok=True, started=started, prompt_chars=prompt_chars,
                         status_code=status, completion_chars=len(text),
                         prompt_tokens=usage["prompt"], completion_tokens=usage["completion"],
                         extra={"cache_read_tokens": usage["cache_read"],
                                "cache_write_tokens": usage["cache_write"]})
            report_usage(prompt_tokens=usage["prompt"], completion_tokens=usage["completion"],
                         cache_read_tokens=usage["cache_read"])
            return text
        raise LLMProviderError(f"Claude LLM: request failed after {self.policy.max_attempts} attempts") from last_error

    # ----------------------------------------------------------------- response

    @staticmethod
    def _read(response) -> tuple[str, dict[str, int]]:
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMProviderError(f"Claude LLM: response was not JSON ({exc})") from exc
        if not isinstance(data, dict) or not isinstance(data.get("content"), list):
            raise LLMProviderError("Claude LLM: unexpected response shape")
        stop = data.get("stop_reason")
        if stop == "refusal":
            raise LLMProviderError("Claude LLM: the model declined this request")
        text = "".join(b.get("text", "") for b in data["content"]
                       if isinstance(b, dict) and b.get("type") == "text").strip()
        if stop == "max_tokens" or not text:
            raise LLMProviderError(f"Claude LLM returned no complete answer (stop={stop})")
        u = data.get("usage") or {}

        def n(key: str) -> int:
            try:
                return max(0, int(u.get(key) or 0))
            except (TypeError, ValueError):
                return 0

        read, write = n("cache_read_input_tokens"), n("cache_creation_input_tokens")
        return text, {"prompt": n("input_tokens") + read + write, "completion": n("output_tokens"),
                      "cache_read": read, "cache_write": write}

    def _record(self, operation: str, attempt: int, *, ok: bool, started: float, prompt_chars: int,
                status_code: int | None = None, completion_chars: int = 0, error: str | None = None,
                prompt_tokens: int = 0, completion_tokens: int = 0, extra: dict | None = None) -> None:
        if self._telemetry is None:
            return
        self._telemetry.record(LLMCallRecord(
            ts=time.time(), operation=operation, model=self.model, attempt=attempt, ok=ok,
            latency_ms=round(now_ms() - started, 1), status_code=status_code, prompt_chars=prompt_chars,
            completion_chars=completion_chars, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
            error=error, extra=extra or {}))
