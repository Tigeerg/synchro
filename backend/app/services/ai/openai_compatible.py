from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Mapping, Sequence

import httpx

from app.services.ai.base import (
    ChatProvider,
    ProviderChunk,
    ProviderError,
    ProviderMessage,
    ProviderResult,
)
from app.services.ai.pricing import estimate_cost_rub

logger = logging.getLogger(__name__)


class OpenAICompatibleProvider(ChatProvider):
    """Generic client for any OpenAI-compatible /chat/completions endpoint.

    AITunnel, OpenRouter, local Ollama/LM Studio and others only differ by base URL,
    key and model ids; no provider-specific code lives here.
    """

    name = "openai-compatible"

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str,
        timeout_seconds: float,
        max_output_tokens: int,
        prices: Mapping[str, Sequence[float]] | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = httpx.Timeout(timeout_seconds, connect=15.0)
        self._max_output_tokens = max_output_tokens
        self._prices = prices or {}

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def stream(
        self, messages: Sequence[ProviderMessage], model: str
    ) -> AsyncIterator[ProviderChunk]:
        payload = {
            "model": model,
            "messages": [{"role": item.role, "content": item.content} for item in messages],
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": self._max_output_tokens,
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                async with client.stream(
                    "POST",
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                ) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode(errors="replace")[:500]
                        raise _http_error(response.status_code, body)
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if not data or data == "[DONE]":
                            continue
                        try:
                            event = json.loads(data)
                        except json.JSONDecodeError:
                            logger.debug("ignored malformed provider SSE chunk")
                            continue
                        usage = event.get("usage") or {}
                        choices = event.get("choices") or []
                        text = ""
                        if choices:
                            delta = choices[0].get("delta") or {}
                            text = delta.get("content") or ""
                        response_model = event.get("model") or model
                        input_tokens = int(usage.get("prompt_tokens") or 0)
                        output_tokens = int(usage.get("completion_tokens") or 0)
                        yield ProviderChunk(
                            text=text,
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                            cost_rub=estimate_cost_rub(
                                response_model,
                                input_tokens,
                                output_tokens,
                                self._prices,
                                fallback_model=model,
                            ),
                            model=response_model,
                        )
        except httpx.HTTPError as exc:
            logger.warning("provider network error during streaming", exc_info=True)
            raise ProviderError("AI provider is unreachable") from exc
        except ProviderError:
            raise
        except Exception as exc:
            logger.exception("unexpected provider streaming failure")
            raise ProviderError("AI provider failed while streaming") from exc

    async def complete(self, messages: Sequence[ProviderMessage], model: str) -> ProviderResult:
        payload = {
            "model": model,
            "messages": [{"role": item.role, "content": item.content} for item in messages],
            "stream": False,
            "max_tokens": self._max_output_tokens,
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
        except httpx.HTTPError as exc:
            logger.warning("provider network error during completion", exc_info=True)
            raise ProviderError("AI provider is unreachable") from exc

        if response.status_code >= 400:
            raise _http_error(response.status_code, response.text[:500])

        try:
            body = response.json()
            choice = body["choices"][0]
            text = choice["message"]["content"]
            usage = body.get("usage") or {}
            finish_reason = choice.get("finish_reason")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            logger.warning("provider returned an unexpected completion payload", exc_info=True)
            raise ProviderError("AI provider returned an unexpected response") from exc

        response_model = body.get("model") or model
        input_tokens = int(usage.get("prompt_tokens") or 0)
        output_tokens = int(usage.get("completion_tokens") or 0)
        return ProviderResult(
            text=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_rub=estimate_cost_rub(
                response_model,
                input_tokens,
                output_tokens,
                self._prices,
                fallback_model=model,
            ),
            model=response_model,
            finish_reason=finish_reason,
        )


def _http_error(status_code: int, body: str) -> ProviderError:
    # Do not log the provider body: it may echo prompt fragments or account details.
    logger.warning("provider returned HTTP %s (%s bytes)", status_code, len(body))
    if status_code == 429:
        return ProviderError("Провайдер временно ограничил запросы. Попробуйте через минуту.")
    if status_code >= 500:
        return ProviderError("Провайдер временно недоступен. Попробуйте позже.")
    return ProviderError(f"Провайдер отклонил запрос (HTTP {status_code}).")
