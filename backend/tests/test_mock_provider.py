from __future__ import annotations

from app.services.ai.base import ProviderMessage
from app.services.ai.mock import SUMMARY_MARKER, MockProvider


async def test_mock_reports_truncated_summary_as_length() -> None:
    provider = MockProvider()
    messages = [
        ProviderMessage(role="system", content=f"{SUMMARY_MARKER}: make it short"),
        ProviderMessage(role="user", content="x" * 700),
    ]

    result = await provider.complete(messages, model="demo")

    assert result.finish_reason == "length"


async def test_mock_reports_normal_summary_as_stop() -> None:
    provider = MockProvider()
    messages = [
        ProviderMessage(role="system", content=f"{SUMMARY_MARKER}: make it short"),
        ProviderMessage(role="user", content="short dialog"),
    ]

    result = await provider.complete(messages, model="demo")

    assert result.finish_reason == "stop"
