from __future__ import annotations

import pytest

from app.core.config import Settings
from app.services.ai.anthropic_direct import AnthropicDirectProvider
from app.services.ai.factory import ProviderConfig, create_provider
from app.services.ai.gemini_direct import GeminiDirectProvider
from app.services.ai.mock import MockProvider
from app.services.ai.openai_compatible import OpenAICompatibleProvider

GEMINI_DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com/v1"


@pytest.mark.parametrize(
    ("provider", "model"),
    [("gemini_direct", "gemini-test"), ("anthropic_direct", "claude-test")],
)
def test_direct_providers_require_api_key(provider: str, model: str) -> None:
    settings = Settings(
        environment="test",
        ai_provider=provider,
        ai_api_key=None,
        default_model=model,
    )
    with pytest.raises(RuntimeError, match="SYNCHRO_AI_API_KEY"):
        settings.validate_for_startup()


@pytest.mark.parametrize(
    ("provider", "model"),
    [("gemini_direct", "gemini-test"), ("anthropic_direct", "claude-test")],
)
def test_direct_providers_reject_blank_api_key(provider: str, model: str) -> None:
    settings = Settings(
        environment="test",
        ai_provider=provider,
        ai_api_key="   ",
        default_model=model,
    )
    with pytest.raises(RuntimeError, match="SYNCHRO_AI_API_KEY"):
        settings.validate_for_startup()


@pytest.mark.parametrize(
    ("provider", "model", "expected"),
    [
        ("gemini_direct", "gemini-test", GEMINI_DEFAULT_BASE_URL),
        ("anthropic_direct", "claude-test", ANTHROPIC_DEFAULT_BASE_URL),
    ],
)
def test_direct_providers_resolve_default_base_url(
    provider: str, model: str, expected: str
) -> None:
    settings = Settings(
        ai_provider=provider,
        ai_api_key="key",
        ai_base_url="",
        default_model=model,
    )
    settings.validate_for_startup()
    assert settings.resolved_ai_base_url == expected


def test_gemini_rejects_default_model_from_another_provider() -> None:
    settings = Settings(
        ai_provider="gemini_direct",
        ai_api_key="key",
        default_model="claude-sonnet-test",
    )
    with pytest.raises(RuntimeError, match="SYNCHRO_DEFAULT_MODEL"):
        settings.validate_for_startup()


def test_gemini_accepts_models_prefixed_default_model() -> None:
    settings = Settings(
        ai_provider="gemini_direct",
        ai_api_key="key",
        default_model="models/gemini-test",
    )
    settings.validate_for_startup()


def test_anthropic_rejects_default_model_from_another_provider() -> None:
    settings = Settings(
        ai_provider="anthropic_direct",
        ai_api_key="key",
        default_model="gemini-test",
    )
    with pytest.raises(RuntimeError, match="SYNCHRO_DEFAULT_MODEL"):
        settings.validate_for_startup()


@pytest.mark.parametrize(
    "model",
    ["claude-sonnet-test", "anthropic/claude-sonnet-test", "anthropic.claude-sonnet-test"],
)
def test_anthropic_accepts_anthropic_model_ids(model: str) -> None:
    settings = Settings(
        ai_provider="anthropic_direct",
        ai_api_key="key",
        default_model=model,
    )
    settings.validate_for_startup()


def test_explicit_base_url_wins_over_default() -> None:
    settings = Settings(
        ai_provider="anthropic_direct",
        ai_api_key="key",
        ai_base_url="https://proxy.test/v1/",
    )
    assert settings.resolved_ai_base_url == "https://proxy.test/v1"


def test_mock_provider_has_no_resolved_base_url() -> None:
    assert Settings(ai_provider="mock").resolved_ai_base_url == ""


def test_factory_selects_gemini_direct_provider() -> None:
    provider = create_provider(Settings(ai_provider="gemini_direct", ai_api_key="key"))
    assert isinstance(provider, GeminiDirectProvider)
    assert provider.name == "gemini_direct"


def test_factory_selects_anthropic_direct_provider() -> None:
    provider = create_provider(
        Settings(
            ai_provider="anthropic_direct",
            ai_api_key="key",
            default_model="claude-test",
        )
    )
    assert isinstance(provider, AnthropicDirectProvider)
    assert provider.name == "anthropic_direct"


def test_factory_keeps_openai_compatible_provider() -> None:
    provider = create_provider(
        Settings(ai_provider="openai_compatible", ai_base_url="https://proxy.test/v1")
    )
    assert isinstance(provider, OpenAICompatibleProvider)


def test_factory_passes_proxy_url_to_openai_client() -> None:
    settings = Settings(ai_provider="openai_compatible", ai_base_url="https://api.test/v1")
    proxy = "http://synchro:secret@203.0.113.50:8445"
    provider = create_provider(
        settings,
        ProviderConfig(
            kind="openai_compatible",
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-test",
            proxy_url=proxy,
            models=["model-a"],
            default_model="model-a",
        ),
    )
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider._proxy == proxy  # noqa: SLF001 - white-box check of egress wiring


def test_factory_falls_back_to_mock_provider() -> None:
    assert isinstance(create_provider(Settings(ai_provider="mock")), MockProvider)
