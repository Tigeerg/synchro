"""Per-user rate limit for fetch_url/research (cloud hardening H3).

The limiter is a lazy process-wide InMemoryRateLimiter configured from Settings.
One call to fetch_url or research consumes one attempt; internal page fetches
inside research are not limited again.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from app.core.config import Settings
from app.core.rate_limit import SCOPE_FETCH, InMemoryRateLimiter, enforce
from app.services.errors import RateLimitError

__all__ = [
    "FetchRateLimitError",
    "SCOPE_FETCH",
    "enforce_fetch_rate_limit",
    "reset_fetch_rate_limiter",
    "set_fetch_rate_limiter_clock",
]


class FetchRateLimitError(ValueError):
    """The user exhausted the page-fetch budget; safe to show in the chat."""

    def __init__(self, retry_after: int) -> None:
        self.retry_after = max(1, int(retry_after))
        super().__init__(
            f"слишком много запросов на загрузку страниц, повторите через {self.retry_after} с"
        )


_lock = threading.Lock()
_limiter: InMemoryRateLimiter | None = None
_limiter_config: tuple[int, float] | None = None
_clock: Callable[[], float] | None = None


def _limiter_for(settings: Settings) -> InMemoryRateLimiter:
    global _limiter, _limiter_config
    config = (
        int(settings.fetch_rate_limit_requests),
        float(settings.fetch_rate_limit_window_seconds),
    )
    with _lock:
        if _limiter is None or _limiter_config != config:
            _limiter = InMemoryRateLimiter(
                max_attempts=config[0],
                window_seconds=config[1],
                now=_clock,
            )
            _limiter_config = config
        return _limiter


def enforce_fetch_rate_limit(user: object, settings: Settings) -> None:
    """Consume one fetch attempt for ``user`` or raise FetchRateLimitError."""
    limiter = _limiter_for(settings)
    user_id = getattr(user, "id", None)
    key = f"{SCOPE_FETCH}:{user_id if user_id is not None else 'anonymous'}"
    try:
        enforce(limiter, key)
    except RateLimitError as exc:
        raise FetchRateLimitError(exc.retry_after) from exc


def reset_fetch_rate_limiter() -> None:
    """Forget all counters and the injected clock (tests)."""
    global _limiter, _limiter_config, _clock
    with _lock:
        _limiter = None
        _limiter_config = None
        _clock = None


def set_fetch_rate_limiter_clock(now: Callable[[], float] | None = None) -> None:
    """Inject a clock (or restore monotonic with ``None``) for deterministic tests."""
    global _clock
    with _lock:
        _clock = now
        if _limiter is not None:
            _limiter.set_clock(now or time.monotonic)
