"""Shared worker concurrency limiter and observability counters (H1/H4).

All parser-ish subprocesses (spreadsheet, document, extraction) share one
in-process semaphore per event loop and one set of counters. Queue time is
bounded by ``parser_queue_timeout_seconds``; overflow raises ``WorkerBusyError``
with a user-safe message and is logged without file names or paths.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
import weakref
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import anyio

from app.core.config import Settings

logger = logging.getLogger(__name__)

BUSY_MESSAGE = "сервер занят обработкой файлов, повторите позже"


class WorkerBusyError(RuntimeError):
    """The bounded parser worker queue could not accept another task in time."""


@dataclass
class _WorkerStats:
    active: int = 0
    waiting: int = 0
    peak_active: int = 0
    peak_waiting: int = 0
    total: int = 0
    rejected: int = 0
    failed: int = 0


_stats = _WorkerStats()
_semaphores: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]] = (
    weakref.WeakKeyDictionary()
)


def _semaphore_for(loop: asyncio.AbstractEventLoop, limit: int) -> asyncio.Semaphore:
    entry = _semaphores.get(loop)
    if entry is not None and entry[0] == limit and not loop.is_closed():
        return entry[1]
    semaphore = asyncio.Semaphore(limit)
    _semaphores[loop] = (limit, semaphore)
    return semaphore


@asynccontextmanager
async def worker_slot(settings: Settings, *, kind: str) -> AsyncIterator[None]:
    """Acquire one shared parser worker slot or fail with ``WorkerBusyError``."""
    loop = asyncio.get_running_loop()
    limit = max(1, int(settings.parser_max_concurrency))
    semaphore = _semaphore_for(loop, limit)
    timeout = max(0.001, float(settings.parser_queue_timeout_seconds))

    _stats.waiting += 1
    if _stats.waiting > _stats.peak_waiting:
        _stats.peak_waiting = _stats.waiting
    try:
        await asyncio.wait_for(semaphore.acquire(), timeout=timeout)
    except TimeoutError:
        _stats.waiting -= 1
        _stats.rejected += 1
        logger.warning("parser_worker_busy", extra={"kind": kind})
        raise WorkerBusyError(BUSY_MESSAGE) from None
    except BaseException:
        _stats.waiting -= 1
        raise

    _stats.waiting -= 1
    _stats.active += 1
    if _stats.active > _stats.peak_active:
        _stats.peak_active = _stats.active
    try:
        yield
    finally:
        _stats.active -= 1
        semaphore.release()


def _result_is_ok(result: Any) -> bool:
    if isinstance(result, bool):
        return result
    if isinstance(result, dict):
        status = result.get("status")
        if status is None:
            return True
        return str(status).lower() in ("ok", "ready", "unsupported")
    status = getattr(result, "status", None)
    if isinstance(status, str):
        return status.lower() in ("ok", "ready", "unsupported")
    return True


async def run_worker[T](
    settings: Settings,
    /,
    *,
    kind: str,
    fn: Callable[..., T],
    **kwargs: Any,
) -> T:
    """Run a worker function under the shared slot limit and counters.

    Blocking functions run in an anyio worker thread; async callables (used for
    the remote parser service path) are awaited directly. ``settings`` is
    positional-only so callers can pass ``settings=...`` through to the worker
    function itself without a name clash.
    """
    async with worker_slot(settings, kind=kind):
        _stats.total += 1
        started = time.monotonic()
        ok = True
        try:
            if inspect.iscoroutinefunction(fn):
                result = await fn(**kwargs)
            else:
                result = await anyio.to_thread.run_sync(lambda: fn(**kwargs))
            ok = _result_is_ok(result)
            if not ok:
                _stats.failed += 1
            return result
        except BaseException:
            _stats.failed += 1
            ok = False
            raise
        finally:
            duration_ms = int(round((time.monotonic() - started) * 1000))
            logger.info(
                "parser_worker_done",
                extra={"kind": kind, "duration_ms": duration_ms, "ok": ok},
            )


def get_worker_stats(settings: Settings) -> dict[str, Any]:
    """Return a snapshot of the worker limiter and counters."""
    return {
        "limit": int(settings.parser_max_concurrency),
        "memory_limit_mb": int(settings.parser_mem_limit // (1024 * 1024)),
        "queue_timeout_seconds": float(settings.parser_queue_timeout_seconds),
        "active": _stats.active,
        "waiting": _stats.waiting,
        "peak_active": _stats.peak_active,
        "peak_waiting": _stats.peak_waiting,
        "total": _stats.total,
        "rejected": _stats.rejected,
        "failed": _stats.failed,
    }


def reset_worker_stats() -> None:
    """Reset counters (tests/diagnostics helpers); does not touch live slots."""
    _stats.active = 0
    _stats.waiting = 0
    _stats.peak_active = 0
    _stats.peak_waiting = 0
    _stats.total = 0
    _stats.rejected = 0
    _stats.failed = 0
