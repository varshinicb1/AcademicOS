"""Which AI provider the product talks to, and the one shared governed client per tier.

`ACOS_LLM_PROVIDER`: `anthropic` (Claude), `sarvam`, or `auto` (the default:
Claude when its key is set, otherwise Sarvam when its key is set, otherwise no
AI and every feature uses its non-AI path). The Claude key comes only from the
environment (`ANTHROPIC_API_KEY`, injected from Secret Manager).

Tiers pick the model and how much it thinks, so a short grounded tutor reply is
not billed like a marking decision:

| tier       | model (override)                          | effort |
|------------|-------------------------------------------|--------|
| `small`    | claude-haiku-5-5  (ACOS_CLAUDE_MODEL_SMALL)    | low    |
| `standard` | claude-sonnet-5-5 (ACOS_CLAUDE_MODEL_STANDARD) | low    |
| `marking`  | claude-sonnet-5-5 (ACOS_CLAUDE_MODEL_STANDARD) | medium |

The governed client is a process-wide singleton per tier: the circuit breaker,
the response cache and the per-user counters only mean something if every
request shares them.
"""
from __future__ import annotations

import os
import threading

from ..config import credential_or_none
from .base import LLMProvider
from .claude import MODEL_SMALL, MODEL_STANDARD, ClaudeLLM
from .claude import api_key as claude_key
from .governor import GovernedLLM

TIERS = {"small": (MODEL_SMALL, "ACOS_CLAUDE_MODEL_SMALL", "low"),
         "standard": (MODEL_STANDARD, "ACOS_CLAUDE_MODEL_STANDARD", "low"),
         "marking": (MODEL_STANDARD, "ACOS_CLAUDE_MODEL_STANDARD", "medium")}

_lock = threading.Lock()
_clients: dict[str, GovernedLLM | None] = {}


def sarvam_key() -> str | None:
    return credential_or_none("SARVAM_API_KEY") or credential_or_none("ACOS_LLM_API_KEY")


def provider_name() -> str:
    """"anthropic", "sarvam" or "none": what this process will actually use."""
    want = os.environ.get("ACOS_LLM_PROVIDER", "auto").strip().lower()
    if want == "anthropic":
        return "anthropic" if claude_key() else "none"
    if want == "sarvam":
        return "sarvam" if sarvam_key() else "none"
    if claude_key():
        return "anthropic"
    return "sarvam" if sarvam_key() else "none"


def _sarvam() -> LLMProvider:
    from .sarvam import SarvamLLM
    return SarvamLLM(api_key=sarvam_key())


def _build(tier: str) -> GovernedLLM | None:
    name = provider_name()
    if name == "none":
        return None
    if name == "sarvam":
        return GovernedLLM(_sarvam())
    model_default, env, effort = TIERS.get(tier, TIERS["standard"])
    primary = ClaudeLLM(model=os.environ.get(env, "").strip() or model_default, effort=effort)
    # A second provider, when the school has also configured one, answers while Claude is down.
    fallback = _sarvam() if sarvam_key() else None
    return GovernedLLM(primary, fallback=fallback)


def build_llm(tier: str = "standard") -> GovernedLLM | None:
    """The shared governed client for `tier`, or None when no provider is configured."""
    with _lock:
        if tier not in _clients:
            _clients[tier] = _build(tier)
        return _clients[tier]


def reset() -> None:
    """Forget the shared clients (tests, and a changed environment)."""
    with _lock:
        _clients.clear()


def health() -> dict:
    """What /health/llm adds: the provider in use and each live client's breaker and cache. No keys, no content."""
    with _lock:
        clients = dict(_clients)
    return {"provider": provider_name(),
            "tiers": {t: c.snapshot() for t, c in clients.items() if c is not None}}
