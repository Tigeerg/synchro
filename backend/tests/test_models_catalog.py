"""models.dev catalog parsing and matching (no network in tests)."""

from __future__ import annotations

from app.services.models_catalog import ModelLimits, _match, parse_catalog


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
