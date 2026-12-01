from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from app.core.config import DEFAULT_AI_BASE_URLS, Settings
from app.services.ai.anthropic_direct import AnthropicDirectProvider
from app.services.ai.base import ChatProvider, ProviderError
from app.services.ai.gemini_direct import GeminiDirectProvider
from app.services.ai.mock import MockProvider
from app.services.ai.openai_compatible import OpenAICompatibleProvider


@dataclass(frozen=True)
class ProviderConfig:
    """Provider settings resolved from a stored profile instead of the environment."""

    kind: str
    base_url: str | None
    api_key: str | None
    proxy_url: str | None = None
    models: Sequence[str] = ()
    default_model: str = ""
    prices: Mapping[str, Sequence[float]] = field(default_factory=dict)
    # Platform-key usage is charged at provider cost x markup (BUG-025).
    charge_markup: float = 1.0


def _resolved_base_url(kind: str, base_url: str | None) -> str:
    value = (base_url or "").strip().rstrip("/")
    if value:
        return value
    default = DEFAULT_AI_BASE_URLS.get(kind, "")
    if not default:
        raise ProviderError("AI provider base URL is not configured")
    return default


def _from_config(settings: Settings, config: ProviderConfig) -> ChatProvider:
    if config.kind == "mock":
        return MockProvider()
    if config.kind == "openai_compatible":
        return OpenAICompatibleProvider(
            api_key=config.api_key,
            base_url=_resolved_base_url(config.kind, config.base_url),
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
            prices=config.prices,
            exact_provider_cost=settings.exact_provider_cost,
            output_limits=settings.model_output_tokens,
            price_markup=config.charge_markup,
            proxy_url=config.proxy_url,
        )
    if config.kind == "gemini_direct":
        return GeminiDirectProvider(
            api_key=config.api_key,
            base_url=_resolved_base_url(config.kind, config.base_url),
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
            prices=config.prices,
        )
    if config.kind == "anthropic_direct":
        return AnthropicDirectProvider(
            api_key=config.api_key,
            base_url=_resolved_base_url(config.kind, config.base_url),
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
            prices=config.prices,
        )
    raise ProviderError(f"unsupported AI provider kind: {config.kind}")


def create_provider(settings: Settings, config: ProviderConfig | None = None) -> ChatProvider:
    """Build a provider from the environment, or from a stored profile config.

    ``config=None`` keeps the original environment-driven behaviour exactly.
    """

    if config is not None:
        return _from_config(settings, config)

    if settings.ai_provider == "openai_compatible":
        return OpenAICompatibleProvider(
            api_key=settings.ai_api_key_value,
            base_url=settings.ai_base_url,
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
            prices=settings.ai_prices,
            exact_provider_cost=settings.exact_provider_cost,
            output_limits=settings.model_output_tokens,
        )
    if settings.ai_provider == "gemini_direct":
        return GeminiDirectProvider(
            api_key=settings.ai_api_key_value,
            base_url=settings.resolved_ai_base_url,
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
            prices=settings.ai_prices,
        )
    if settings.ai_provider == "anthropic_direct":
        return AnthropicDirectProvider(
            api_key=settings.ai_api_key_value,
            base_url=settings.resolved_ai_base_url,
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
            prices=settings.ai_prices,
        )
    return MockProvider()
