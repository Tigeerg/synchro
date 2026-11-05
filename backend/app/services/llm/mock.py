"""Mock-провайдер: детерминированный ответ, пока не задан ключ AITunnel."""

import asyncio
from collections.abc import AsyncIterator

from app.services.llm.provider import (
    DEFAULT_MODELS,
    Completion,
    LLMProvider,
    ModelInfo,
    StreamChunk,
    Usage,
)


class MockProvider(LLMProvider):
    async def list_models(self) -> list[ModelInfo]:
        return list(DEFAULT_MODELS)

    def _answer(self, messages: list[dict], model: str) -> str:
        last_user = next(
            (m["content"] for m in reversed(messages) if m.get("role") == "user"),
            "",
        )
        preview = str(last_user)[:120]
        return (
            f"[mock] Это ответ заглушки. Модель: {model}.\n\n"
            f"Ты написал: «{preview}».\n\n"
            "Чтобы получать реальные ответы, задай переменную AITUNNEL_API_KEY "
            "в .env и перезапусти сервер."
        )

    async def complete(self, messages: list[dict], model: str) -> Completion:
        return Completion(
            content=self._answer(messages, model),
            model=model,
            usage=Usage(prompt_tokens=10, completion_tokens=20, total_tokens=30, cost_rub=0.0),
        )

    async def stream(self, messages: list[dict], model: str) -> AsyncIterator[StreamChunk]:
        text = self._answer(messages, model)
        step = 4
        for i in range(0, len(text), step):
            await asyncio.sleep(0.005)
            yield StreamChunk(content=text[i : i + step])
        yield StreamChunk(
            finish_reason="stop",
            usage=Usage(prompt_tokens=10, completion_tokens=20, total_tokens=30, cost_rub=0.0),
        )
