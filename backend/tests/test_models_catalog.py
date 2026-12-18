"""models.dev catalog parsing, matching, cache and fallback (no real network)."""

from __future__ import annotations

import asyncio
import time

import pytest

from app.services import models_catalog
from app.services.models_catalog import ModelLimits, _match, parse_catalog


@pytest.fixture(autouse=True)
def _isolated_catalog(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        models_catalog,
        "_cache",
        {"fetched_at": 0.0, "index": {}, "failed_at": 0.0},
    )
    yield


def test_parse_catalog_flattens_limits() -> None:
    payload = {
        "anthropic": {
            "models": {
                "claude-x": {"limit": {"context": 200000, "output": 64000}},
                "no-limit": {"name": "x"},
            }
        },
        "openai": {"models": {"gpt-x": {"limit": {"context": 128000}}}},
    }
    index = parse_catalog(payload)
    assert index["claude-x"] == ModelLimits(context=200000, output=64000)
    assert index["gpt-x"] == ModelLimits(context=128000, output=None)
    assert "no-limit" not in index


def test_parse_catalog_ignores_garbage() -> None:
    assert parse_catalog(None) == {}
    assert parse_catalog({"p": {"models": {"m": {"limit": {"context": 0}}}}}) == {}


def test_match_exact_and_prefixed() -> None:
    index = {"claude-x": ModelLimits(context=1000)}
    assert _match(index, "claude-x") is not None
    assert _match(index, "anthropic/claude-x") is not None
    assert _match(index, "other") is None


async def test_catalog_is_cached_and_matches_provider_prefixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def fake_refresh() -> dict[str, ModelLimits]:
        nonlocal calls
        calls += 1
        return {
            "claude-x": ModelLimits(context=200_000),
            "gpt-x": ModelLimits(context=128_000),
        }

    monkeypatch.setattr(models_catalog, "_refresh", fake_refresh)

    first = await models_catalog.model_limits("claude-x")
    second = await models_catalog.model_limits("claude-x")
    prefixed = await models_catalog.model_limits("anthropic/claude-x")
    unknown = await models_catalog.model_limits("totally-unknown")

    assert first == ModelLimits(context=200_000)
    assert second == first
    assert prefixed == first
    assert unknown is None
    # Repeated requests for known/unknown models never hit the network again.
    assert calls == 1


async def test_empty_catalog_is_cached_as_a_successful_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def fake_refresh() -> dict[str, ModelLimits]:
        nonlocal calls
        calls += 1
        return {}

    monkeypatch.setattr(models_catalog, "_refresh", fake_refresh)

    assert await models_catalog.model_limits("any-model") is None
    assert await models_catalog.model_limits("another-model") is None
    assert calls == 1


async def test_negative_cache_prevents_network_storm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def broken_refresh() -> dict[str, ModelLimits]:
        nonlocal calls
        calls += 1
        raise RuntimeError("catalog unavailable")

    monkeypatch.setattr(models_catalog, "_refresh", broken_refresh)

    assert await models_catalog.model_limits("m") is None
    assert await models_catalog.model_limits("m") is None
    assert await models_catalog.model_limits("another") is None
    assert calls == 1


async def test_catalog_timeout_is_bounded_and_negative_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def hanging_refresh() -> dict[str, ModelLimits]:
        nonlocal calls
        calls += 1
        await asyncio.sleep(5)
        return {"m": ModelLimits(context=1000)}

    monkeypatch.setattr(models_catalog, "_refresh", hanging_refresh)
    monkeypatch.setattr(models_catalog, "FETCH_TIMEOUT_SECONDS", 0.05)

    started = time.perf_counter()
    assert await models_catalog.model_limits("m") is None
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5

    again = time.perf_counter()
    assert await models_catalog.model_limits("m") is None
    assert time.perf_counter() - again < 0.1
    assert calls == 1


async def test_stale_index_serves_fallback_when_refresh_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    fail = False

    async def fake_refresh() -> dict[str, ModelLimits]:
        nonlocal calls
        calls += 1
        if fail:
            raise RuntimeError("catalog down")
        return {"m": ModelLimits(context=42_000)}

    monkeypatch.setattr(models_catalog, "_refresh", fake_refresh)

    assert await models_catalog.model_limits("m") == ModelLimits(context=42_000)
    # Simulate an expired positive cache while the catalog is down.
    models_catalog._cache["fetched_at"] = time.monotonic() - models_catalog.CACHE_TTL_SECONDS - 1
    fail = True
    assert await models_catalog.model_limits("m") == ModelLimits(context=42_000)
    assert await models_catalog.model_limits("m") == ModelLimits(context=42_000)
    assert calls == 2
