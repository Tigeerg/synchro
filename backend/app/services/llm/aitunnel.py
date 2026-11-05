"""Реальный провайдер AITunnel (OpenAI-совместимый, SSE-стриминг)."""

import json
from collections.abc import AsyncIterator

import httpx

from app.services.llm.provider import (
    DEFAULT_MODELS,
    Completion,
    LLMProvider,
    ModelInfo,
    StreamChunk,
    Usage,
)


class AITunnelProvider(LLMProvider):
    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def list_models(self) -> list[ModelInfo]:
        # TODO(Фаза 4): живой каталог + цены из GET /public/aitunnel/models/chat
        # и фактическая стоимость из usage.cost_rub в каждом ответе.
        return list(DEFAULT_MODELS)

    async def complete(self, messages: list[dict], model: str) -> Completion:
        payload = {"model": model, "messages": messages, "max_tokens": 4096}
        timeout = httpx.Timeout(120.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=self._headers(),
            )
            resp.raise_for_status()
            data = resp.json()

        choice = data["choices"][0]
        content = choice["message"].get("content") or ""
        usage_data = data.get("usage") or {}
        return Completion(
            content=content,
            model=data.get("model", model),
            usage=Usage(
                prompt_tokens=usage_data.get("prompt_tokens", 0),
                completion_tokens=usage_data.get("completion_tokens", 0),
                total_tokens=usage_data.get("total_tokens", 0),
                cost_rub=usage_data.get("cost_rub"),
            ),
        )

    async def stream(self, messages: list[dict], model: str) -> AsyncIterator[StreamChunk]:
        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": 4096,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        usage: Usage | None = None
        timeout = httpx.Timeout(300.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=self._headers(),
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data_str = line[len("data:") :].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("usage"):
                        usage = self._parse_usage(chunk["usage"])
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content") or ""
                    finish_reason = choices[0].get("finish_reason")
                    if content:
                        yield StreamChunk(content=content)
                    if finish_reason:
                        yield StreamChunk(finish_reason=finish_reason)
        yield StreamChunk(usage=usage)

    @staticmethod
    def _parse_usage(data: dict) -> Usage:
        return Usage(
            prompt_tokens=data.get("prompt_tokens", 0),
            completion_tokens=data.get("completion_tokens", 0),
            total_tokens=data.get("total_tokens", 0),
            cost_rub=data.get("cost_rub"),
        )
