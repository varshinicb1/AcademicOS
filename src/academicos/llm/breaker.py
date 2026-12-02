"""A circuit breaker for one provider.

When a provider is down, every request that still calls it waits out the full
timeout and retry curve before failing, which ties up worker threads and makes a
small outage into a large one. After `threshold` failures in a row the breaker
opens: calls fail at once (so each caller's fallback runs immediately) for
`open_for_s`, then one probe call is let through. Success closes it; failure
re-opens it.

Only provider-side failures count (timeouts, 5xx, 429, a refused connection).
A caller's own mistake (an oversized prompt, a spent per-request budget) does
not, or one bad feature could switch AI off for every school.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

CLOSED, OPEN, HALF_OPEN = "closed", "open", "half_open"


class CircuitOpen(RuntimeError):
    """The provider is being given time to recover; no call was made."""


class CircuitBreaker:
    def __init__(self, *, threshold: int = 5, open_for_s: float = 30.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if threshold < 1:
            raise ValueError("threshold must be >= 1")
        self.threshold = threshold
        self.open_for_s = open_for_s
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._probing = False

    @property
    def state(self) -> str:
        with self._lock:
            return self._state()

    def _state(self) -> str:
        if self._opened_at is None:
            return CLOSED
        if self._clock() - self._opened_at >= self.open_for_s:
            return HALF_OPEN
        return OPEN

    def before_call(self) -> None:
        """Raise CircuitOpen unless a call may go out. In half-open state exactly
        one caller is admitted as the probe."""
        with self._lock:
            state = self._state()
            if state == CLOSED:
                return
            if state == HALF_OPEN and not self._probing:
                self._probing = True
                return
            raise CircuitOpen("the AI provider is unavailable; try again shortly")

    def success(self) -> None:
        with self._lock:
            self._failures, self._opened_at, self._probing = 0, None, False

    def failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._probing or self._failures >= self.threshold:
                self._opened_at = self._clock()
                self._probing = False

    def release_probe(self) -> None:
        """A probe ended without telling us anything about the provider."""
        with self._lock:
            self._probing = False

    def snapshot(self) -> dict:
        with self._lock:
            return {"state": self._state(), "consecutive_failures": self._failures}
