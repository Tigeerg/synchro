from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence

from app.services.ai.base import (
    ChatProvider,
    ProviderChunk,
    ProviderMessage,
    ProviderResult,
)

SUMMARY_MARKER = "Summarize the conversation"


def _estimate_tokens(text: str) -> int:
    # Rough, provider-independent estimate for the demo mode only.
    return max(1, len(text) // 4)


class MockProvider(ChatProvider):
    """Deterministic provider used for local development and tests."""

    name = "mock"

    async def stream(
        self, messages: Sequence[ProviderMessage], model: str
    ) -> AsyncIterator[ProviderChunk]:
        reply = self._reply(messages)
        prompt_tokens = _estimate_tokens("\n".join(item.content for item in messages))
        chunks = [reply[index : index + 12] for index in range(0, len(reply), 12)]
        for chunk in chunks:
            await asyncio.sleep(0)
            yield ProviderChunk(text=chunk, model=model)
        yield ProviderChunk(
            input_tokens=prompt_tokens,
            output_tokens=_estimate_tokens(reply),
            cost_rub=0.0,
            model=model,
        )

    async def complete(self, messages: Sequence[ProviderMessage], model: str) -> ProviderResult:
        text = self._reply(messages)
        return ProviderResult(
            text=text,
            input_tokens=_estimate_tokens("\n".join(item.content for item in messages)),
            output_tokens=_estimate_tokens(text),
            cost_rub=0.0,
            model=model,
            finish_reason="length" if self._summary_is_truncated(messages) else "stop",
        )

    def _summary_is_truncated(self, messages: Sequence[ProviderMessage]) -> bool:
        joined_system = "\n".join(item.content for item in messages if item.role == "system")
        last_user = next(
            (item.content for item in reversed(messages) if item.role == "user"),
            "",
        )
        return SUMMARY_MARKER in joined_system and len(last_user) > 600

    def _reply(self, messages: Sequence[ProviderMessage]) -> str:
        joined_system = "\n".join(item.content for item in messages if item.role == "system")
        last_user = next(
            (item.content for item in reversed(messages) if item.role == "user"),
            "",
        )
        if SUMMARY_MARKER in joined_system:
            compact = " ".join(last_user.split())
            return f"Краткое резюме диалога: {compact[:600]}"
        return f"Демо-режим: провайдер моделей не подключён. Ваш вопрос получен: {last_user[:1000]}"
