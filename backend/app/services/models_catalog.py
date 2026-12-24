"""models.dev catalog: per-model context/output limits (cached, best-effort).

The AITunnel/public discovery already carries windows for known models; this is
a fallback for models we have no window for. It never raises: any network or
parse failure simply yields no limits, so the caller keeps its safe default.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

MODELS_DEV_URL = "https://models.dev/api.json"
CACHE_TTL_SECONDS = 24 * 60 * 60
FETCH_TIMEOUT_SECONDS = 5.0

_cache: dict[str, Any] = {"fetched_at": 0.0, "index": {}, "failed_at": 0.0}
NEGATIVE_TTL_SECONDS = 60.0
_lock = asyncio.Lock()


@dataclass(frozen=True)
class ModelLimits:
    context: int | None = None
    output: int | None = None


def _as_positive_int(value: object) -> int | None:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def parse_catalog(payload: object) -> dict[str, ModelLimits]:
    """Flatten the models.dev payload into ``model_id -> limits``.

    The public shape is ``{provider: {"models": {model_id: {"limit": {...}}}}}``.
    Duplicate ids across providers keep the first entry with real limits.
    """
    index: dict[str, ModelLimits] = {}
    if not isinstance(payload, dict):
        return index
    for provider in payload.values():
        if not isinstance(provider, dict):
            continue
        models = provider.get("models")
        if not isinstance(models, dict):
            continue
        for model_id, entry in models.items():
            if not isinstance(model_id, str) or not isinstance(entry, dict):
                continue
            limit = entry.get("limit")
            if not isinstance(limit, dict):
                continue
            context = _as_positive_int(limit.get("context"))
            output = _as_positive_int(limit.get("output"))
            if context is None and output is None:
                continue
            if model_id not in index:
                index[model_id] = ModelLimits(context=context, output=output)
    return index


async def _refresh() -> dict[str, ModelLimits]:
    import httpx

    async with httpx.AsyncClient(timeout=FETCH_TIMEOUT_SECONDS) as client:
        response = await client.get(MODELS_DEV_URL)
        response.raise_for_status()
        payload = response.json()
    return parse_catalog(payload)


async def _index() -> dict[str, ModelLimits]:
    fetched_at = float(_cache.get("fetched_at") or 0.0)
    failed_at = float(_cache.get("failed_at") or 0.0)
    index = _cache.get("index") or {}
    # A successful fetch is cached even when the catalog had no usable entries.
    if fetched_at and time.monotonic() - fetched_at < CACHE_TTL_SECONDS:
        return index
    # Negative cache: when the catalog is down, do not retry on every request.
    if failed_at and time.monotonic() - failed_at < NEGATIVE_TTL_SECONDS:
        return index or {}
    async with _lock:
        fetched_at = float(_cache.get("fetched_at") or 0.0)
        failed_at = float(_cache.get("failed_at") or 0.0)
        index = _cache.get("index") or {}
        if fetched_at and time.monotonic() - fetched_at < CACHE_TTL_SECONDS:
            return index
        if failed_at and time.monotonic() - failed_at < NEGATIVE_TTL_SECONDS:
            return index or {}
        try:
            # Hard upper bound even if the HTTP client stalls/streams too slowly.
            fresh = await asyncio.wait_for(_refresh(), timeout=FETCH_TIMEOUT_SECONDS)
            _cache["index"] = fresh
            _cache["fetched_at"] = time.monotonic()
            _cache["failed_at"] = 0.0
            return fresh
        except Exception:  # noqa: BLE001 - catalog is best-effort
            logger.warning("models.dev catalog unavailable", exc_info=True)
            _cache["failed_at"] = time.monotonic()
            return index or {}


def _match(index: dict[str, ModelLimits], model_id: str) -> ModelLimits | None:
    if model_id in index:
        return index[model_id]
    # Tolerate provider prefixes: "anthropic/claude-x" vs "claude-x".
    for key, limits in index.items():
        if key.endswith("/" + model_id) or model_id.endswith("/" + key):
            return limits
    return None


async def model_limits(model_id: str) -> ModelLimits | None:
    """Limits for ``model_id`` from models.dev, or ``None`` when unknown."""
    if not model_id:
        return None
    index = await _index()
    return _match(index, model_id)


async def warm_models_catalog() -> None:
    """Best-effort startup prewarm so the first chat/context request is fast."""
    try:
        await _index()
    except Exception:  # noqa: BLE001 - catalog is best-effort
        logger.warning("models.dev catalog prewarm failed", exc_info=True)
