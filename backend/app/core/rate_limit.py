from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

# Rate limiting for the auth endpoints is kept in-memory (one window per front-end
# process) to avoid depending on an external service. It is a brute-force guard,
# not a global quota: a larger multi-worker deployment must move this to a shared
# store (see the "redis" row in docs/process/standards.md). That trade-off is
# recorded in TODO.md.
#
# Key scopes. Logging in is throttled per (client IP, identifier) so one user's
# lockout does not block the whole IP; register and refresh are per client IP.
SCOPE_LOGIN = "login"
SCOPE_REGISTER = "register"
SCOPE_REFRESH = "refresh"
SCOPE_DOCUMENTS = "documents"
SCOPE_FETCH = "fetch"


def enforce(limiter: InMemoryRateLimiter, key: str) -> None:
    """Consume one attempt for ``key`` and raise RateLimitError when exhausted."""
    from app.services.errors import RateLimitError

    allowed, retry_after = limiter.check(key)
    if not allowed:
        raise RateLimitError(retry_after)


def rate_limit_key(scope: str, ip: str, identifier: str = "") -> str:
    """Build the limiter key for a scope.

    Login keys include the (lowercased) email so distinct accounts behind one IP
    keep independent budgets; register and refresh are keyed only by the IP.
    """
    if scope == SCOPE_LOGIN:
        return f"{scope}:{ip}:{identifier.lower()}"
    return f"{scope}:{ip}"


class InMemoryRateLimiter:
    """Thread-safe sliding-window counter held in this Python process.

    Every call consumes one attempt; the oldest timestamps fall out of the window
    as it advances. `check` returns (allowed, retry_after_seconds): when the budget
    is exhausted it reports how long before a slot frees, without consuming a slot.
    """

    def __init__(
        self,
        max_attempts: int,
        window_seconds: float,
        now: Callable[[], float] | None = None,
    ) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._now = now or time.monotonic
        self._attempts: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._calls = 0

    def check(self, key: str) -> tuple[bool, int]:
        with self._lock:
            now = self._now()
            self._calls += 1
            # Opportunistically drop keys whose window has fully elapsed so the
            # dict does not grow without bound under many distinct IPs/emails.
            if self._calls % 256 == 0:
                self._prune_locked(now)
            window = self._attempts.get(key)
            if window is None:
                window = deque()
                self._attempts[key] = window
            while window and now - window[0] >= self.window_seconds:
                window.popleft()
            if len(window) >= self.max_attempts:
                return False, self._retry_after_locked(window, now)
            window.append(now)
            return True, 0

    def _prune_locked(self, now: float) -> None:
        stale = [
            key
            for key, window in self._attempts.items()
            if not window or now - window[-1] >= self.window_seconds
        ]
        for key in stale:
            del self._attempts[key]

    def reset(self, key: str) -> None:
        """Drop every recorded attempt for the key (e.g. after a successful login)."""
        with self._lock:
            self._attempts.pop(key, None)

    def set_clock(self, now: Callable[[], float]) -> None:
        """Inject a clock for tests that need to advance the window deterministically."""
        with self._lock:
            self._now = now

    def _retry_after_locked(self, window: deque[float], now: float) -> int:
        if not window:
            return 0
        # A slot frees when the oldest attempt leaves the window; ceil to at least 1.
        remaining = self.window_seconds - (now - window[0])
        return max(1, int(remaining) + 1)
