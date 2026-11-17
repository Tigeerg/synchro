from __future__ import annotations

from app.core.config import Settings, output_tokens_for_model
from app.services.ai.openai_compatible import OpenAICompatibleProvider


def _provider(output_limits: dict[str, int]) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        api_key=None,
        base_url="http://example.test",
        timeout_seconds=5.0,
        max_output_tokens=4096,
        output_limits=output_limits,
    )


def test_output_tokens_for_model_uses_prefix_and_default() -> None:
    settings = Settings()
    # reasoning families get a larger output cap than the global default
    assert output_tokens_for_model(settings, "deepseek-v4-flash") == 131072
    assert output_tokens_for_model(settings, "gemini-3.8-flash") == 65536
    # unknown model falls back to the global ai_max_output_tokens (8192 default)
    assert output_tokens_for_model(settings, "totally-unknown") == settings.ai_max_output_tokens


def test_provider_max_tokens_per_model() -> None:
    provider = _provider({"deepseek-": 32768, "exact-model": 1234})
    assert provider._max_tokens_for("deepseek-v4-flash-0731") == 32768
    assert provider._max_tokens_for("exact-model") == 1234
    assert provider._max_tokens_for("unknown") == 4096


def test_payload_uses_per_model_max_tokens() -> None:
    provider = _provider({"deepseek-": 32768})
    payload = provider._payload([], "deepseek-v4-flash", [], stream=True)
    assert payload["max_tokens"] == 32768
    # a non-reasoning / unknown model keeps the explicit global cap
    payload_other = provider._payload([], "some-model", [], stream=True)
    assert payload_other["max_tokens"] == 4096
