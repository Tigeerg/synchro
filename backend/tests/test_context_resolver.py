from __future__ import annotations

from types import SimpleNamespace

from app.core.config import (
    DEFAULT_MODEL_CONTEXT_WINDOWS,
    Settings,
    context_window_for_model,
    resolve_configured_context_window,
    resolve_context_window,
)


def _settings() -> Settings:
    return Settings(
        environment="test",
        ai_provider="mock",
        default_model="test-model",
        available_models="test-model,test-model-2",
    )


def _profile(model_context_windows: dict[str, int] | None = None):
    """A duck-typed stand-in for a ProviderProfile (only windows are read)."""
    return SimpleNamespace(model_context_windows=model_context_windows)


def test_updated_family_defaults() -> None:
    assert DEFAULT_MODEL_CONTEXT_WINDOWS["deepseek-"] == 1_000_000
    assert DEFAULT_MODEL_CONTEXT_WINDOWS["gemini-"] == 1_000_000
    assert DEFAULT_MODEL_CONTEXT_WINDOWS["claude-"] == 200_000
    assert DEFAULT_MODEL_CONTEXT_WINDOWS["gpt-oss-"] == 131072
    assert DEFAULT_MODEL_CONTEXT_WINDOWS["qwen3-"] == 131072
    assert DEFAULT_MODEL_CONTEXT_WINDOWS["mistral-"] == 131072


def test_deepseek_and_gemini_families_resolve_to_one_million() -> None:
    settings = _settings()
    assert resolve_context_window(settings, None, "deepseek-v4-flash-0731") == 1_000_000
    assert resolve_context_window(settings, None, "gemini-3.8-flash") == 1_000_000
    assert resolve_context_window(settings, None, "gemini-3.1-pro-preview") == 1_000_000


def test_claude_family_resolves_to_200k() -> None:
    settings = _settings()
    assert resolve_context_window(settings, None, "claude-3-5-sonnet-20241022") == 200_000


def test_unknown_model_falls_back_to_default() -> None:
    settings = _settings()
    assert settings.default_context_window == 32768
    assert resolve_context_window(settings, None, "totally-unknown-model") == 32768
    assert context_window_for_model(settings, "totally-unknown-model") == 32768


def test_profile_exact_wins_over_global_exact() -> None:
    settings = _settings()  # global defaults deepseek- -> 1_000_000
    profile = _profile({"deepseek-v4-flash-0731": 65536})
    assert resolve_context_window(settings, profile, "deepseek-v4-flash-0731") == 65536
    # Same model, no profile -> global family default applies.
    assert resolve_context_window(settings, None, "deepseek-v4-flash-0731") == 1_000_000


def test_profile_wins_over_longest_prefix() -> None:
    settings = _settings()
    profile = _profile({"deepseek-v4-flash": 200000})
    # Exact profile entry beats the longest global prefix (deepseek- -> 1M).
    assert resolve_context_window(settings, profile, "deepseek-v4-flash") == 200000


def test_global_exact_wins_over_prefix_when_no_profile_match() -> None:
    settings = Settings(
        environment="test",
        ai_provider="mock",
        default_model="m",
        available_models="m",
        model_context_windows={"deepseek-v4-flash-0731": 888888, "deepseek-": 1_000_000},
    )
    profile = _profile({"some-other-model": 1000})
    # No exact profile match; global exact key beats the longest prefix.
    assert resolve_context_window(settings, profile, "deepseek-v4-flash-0731") == 888888


def test_empty_profile_windows_falls_through_to_global() -> None:
    settings = _settings()
    assert resolve_context_window(settings, _profile(None), "deepseek-v4-flash") == 1_000_000
    assert resolve_context_window(settings, _profile({}), "deepseek-v4-flash") == 1_000_000


def test_context_window_for_model_exact_then_prefix_then_default() -> None:
    settings = Settings(
        environment="test",
        ai_provider="mock",
        default_model="m",
        available_models="m",
        model_context_windows={"my-model": 100, "my-": 50},
    )
    assert context_window_for_model(settings, "my-model") == 100  # exact
    assert context_window_for_model(settings, "my-other") == 50  # prefix
    assert context_window_for_model(settings, "other") == settings.default_context_window


def test_configured_resolver_distinguishes_explicit_windows_from_fallback() -> None:
    settings = _settings()
    settings.model_context_windows = {"explicit-model": settings.default_context_window}
    assert (
        resolve_configured_context_window(settings, None, "explicit-model")
        == settings.default_context_window
    )
    assert resolve_configured_context_window(settings, None, "unknown-model") is None

    profile = _profile({"explicit-model": settings.default_context_window})
    assert (
        resolve_configured_context_window(settings, profile, "explicit-model")
        == settings.default_context_window
    )
    # An explicit default-sized profile window is still a configured match.
    assert (
        resolve_context_window(settings, profile, "explicit-model")
        == settings.default_context_window
    )


def test_non_positive_windows_are_ignored() -> None:
    settings = Settings(
        environment="test",
        ai_provider="mock",
        default_model="m",
        available_models="m",
        model_context_windows={"my-model": 0, "my-": 500, "bad": -1},
    )
    profile = _profile({"my-model": 0, "bad": -10})
    # Invalid profile/global exact values fall through to a valid prefix.
    assert resolve_context_window(settings, profile, "my-model") == 500
    assert context_window_for_model(settings, "my-model") == 500
    assert context_window_for_model(settings, "my-other") == 500
    assert context_window_for_model(settings, "bad") == settings.default_context_window
    assert resolve_context_window(settings, profile, "other") == settings.default_context_window
