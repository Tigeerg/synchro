from __future__ import annotations

from app.core.config import Settings
from app.services.ai.anthropic_direct import AnthropicDirectProvider
from app.services.ai.base import ChatProvider
from app.services.ai.gemini_direct import GeminiDirectProvider
from app.services.ai.mock import MockProvider
from app.services.ai.openai_compatible import OpenAICompatibleProvider


def create_provider(settings: Settings) -> ChatProvider:
    if settings.ai_provider == "openai_compatible":
        return OpenAICompatibleProvider(
            api_key=settings.ai_api_key_value,
            base_url=settings.ai_base_url,
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
            prices=settings.ai_prices,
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
