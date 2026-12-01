from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any

import httpx

from app.services.ai.base import (
    ChatProvider,
    ProviderChunk,
    ProviderError,
    ProviderMessage,
    ProviderResult,
    ToolCall,
    ToolSpec,
)
from app.services.ai.http_errors import provider_http_error
from app.services.ai.pricing import safe_estimate_cost_rub
from app.services.ai.requests_cost import fetch_aitunnel_request_cost_rub

logger = logging.getLogger(__name__)


def _serialize_message(item: ProviderMessage) -> dict[str, Any]:
    message: dict[str, Any] = {"role": item.role, "content": item.content}
    # Multimodal input (vision): expand text + images into OpenAI content parts.
    # Only user messages carry images; tool/assistant messages stay plain text.
    if item.images and item.role == "user":
        parts: list[dict[str, Any]] = []
        if item.content:
            parts.append({"type": "text", "text": item.content})
        for url in item.images:
            parts.append({"type": "image_url", "image_url": {"url": url}})
        message["content"] = parts
    if item.role == "tool":
        if item.tool_call_id:
            message["tool_call_id"] = item.tool_call_id
        if item.name:
            message["name"] = item.name
        return message
    if item.tool_calls:
        message["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in item.tool_calls
        ]
    return message


def _tools_payload(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        }
        for tool in tools
    ]


def _arguments_text(value: object) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return "{}"


def _parse_tool_calls(raw_calls: object) -> tuple[ToolCall, ...]:
    if not isinstance(raw_calls, list):
        return ()
    calls: list[ToolCall] = []
    for index, raw in enumerate(raw_calls):
        if not isinstance(raw, Mapping):
            continue
        function = raw.get("function")
        if not isinstance(function, Mapping):
            continue
        name = function.get("name")
        if not isinstance(name, str) or not name:
            continue
        calls.append(
            ToolCall(
                id=str(raw.get("id") or f"call-{index}"),
                name=name,
                arguments=_arguments_text(function.get("arguments")),
            )
        )
    return tuple(calls)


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
        transport: httpx.AsyncBaseTransport | None = None,
        exact_provider_cost: bool = True,
        output_limits: Mapping[str, int] | None = None,
        price_markup: float = 1.0,
        proxy_url: str | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = httpx.Timeout(timeout_seconds, connect=15.0)
        self._timeout_seconds = timeout_seconds
        self._max_output_tokens = max_output_tokens
        # Per-model output caps (keys = exact id or name prefix, longest wins);
        # unlisted models use `max_output_tokens`. Reasoning tokens count toward
        # the cap, so reasoning families get a larger limit (OpenCode parity).
        self._output_limits = dict(output_limits or {})
        self._prices = prices or {}
        self._transport = transport
        self._exact_provider_cost = exact_provider_cost
        # Platform-key usage is charged at the provider's actual cost x markup;
        # a user's own (BYOK) key keeps markup 1.0 (BUG-025).
        self._price_markup = max(1.0, float(price_markup))
        # Optional HTTP/HTTPS/SOCKS5 proxy for this provider's egress (7.19);
        # e.g. route OpenRouter through the owner's VPN. None = direct.
        self._proxy = (proxy_url or "").strip() or None

    def _max_tokens_for(self, model: str) -> int:
        if model in self._output_limits:
            return int(self._output_limits[model])
        for prefix, size in sorted(
            self._output_limits.items(), key=lambda item: len(item[0]), reverse=True
        ):
            if model.startswith(prefix):
                return int(size)
        return self._max_output_tokens

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport, proxy=self._proxy
        )

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _payload(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec],
        *,
        stream: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [_serialize_message(item) for item in messages],
            "stream": stream,
            "max_tokens": self._max_tokens_for(model),
        }
        if stream:
            payload["stream_options"] = {"include_usage": True}
        if tools:
            payload["tools"] = _tools_payload(tools)
            payload["tool_choice"] = "auto"
        return payload

    async def _exact_cost(self, request_id: str) -> float | None:
        """Provider-actual per-request cost when enabled + AITunnel, else None."""
        if not self._exact_provider_cost or not request_id:
            return None
        actual = await fetch_aitunnel_request_cost_rub(
            self._base_url,
            self._api_key,
            request_id,
            timeout_seconds=self._timeout_seconds,
            transport=self._transport,
        )
        if actual is None:
            return None
        return round(actual * self._price_markup, 6)

    async def stream(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> AsyncIterator[ProviderChunk]:
        payload = self._payload(messages, model, tools, stream=True)
        response_model = model
        input_tokens = 0
        output_tokens = 0
        tool_state: dict[int, dict[str, str]] = {}
        finish_reason: str | None = None
        request_id: str | None = None
        try:
            async with self._client() as client:
                async with client.stream(
                    "POST",
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                ) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode(errors="replace")
                        raise provider_http_error(response.status_code, body)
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
                        response_model = event.get("model") or response_model
                        # The first chunk carries the provider request id (e.g.
                        # AITunnel "chat-..."); later chunks repeat it.
                        raw_id = event.get("id")
                        if request_id is None and isinstance(raw_id, str) and raw_id:
                            request_id = raw_id
                        usage = event.get("usage") or {}
                        if usage:
                            input_tokens = int(usage.get("prompt_tokens") or 0)
                            output_tokens = int(usage.get("completion_tokens") or 0)
                        choices = event.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        reason = choices[0].get("finish_reason")
                        if reason:
                            finish_reason = reason
                        self._accumulate_tool_calls(tool_state, delta.get("tool_calls"))
                        reasoning = delta.get("reasoning_content") or delta.get("reasoning") or ""
                        if reasoning:
                            yield ProviderChunk(
                                reasoning=reasoning,
                                model=response_model,
                                finish_reason=finish_reason,
                            )
                        text = delta.get("content") or ""
                        if text:
                            yield ProviderChunk(
                                text=text,
                                model=response_model,
                                finish_reason=finish_reason,
                            )
        except httpx.HTTPError as exc:
            logger.warning("provider network error during streaming", exc_info=True)
            raise ProviderError("AI provider is unreachable") from exc
        except ProviderError:
            raise
        except Exception as exc:
            logger.exception("unexpected provider streaming failure")
            raise ProviderError("AI provider failed while streaming") from exc

        tool_calls = _tool_calls_from_state(tool_state)
        if tool_calls:
            yield ProviderChunk(tool_calls=tool_calls, model=response_model)

        cost_rub = safe_estimate_cost_rub(
            response_model,
            input_tokens,
            output_tokens,
            self._prices,
            fallback_model=model,
        )
        # Override the token x price estimate with the provider's exact per-
        # request cost when available (best-effort; failure keeps the estimate).
        if request_id is not None:
            exact = await self._exact_cost(request_id)
            if exact is not None:
                cost_rub = exact
        yield ProviderChunk(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_rub=cost_rub,
            model=response_model,
            finish_reason=finish_reason,
            request_id=request_id,
        )

    @staticmethod
    def _accumulate_tool_calls(state: dict[int, dict[str, str]], fragments: object) -> None:
        if not isinstance(fragments, list):
            return
        for position, fragment in enumerate(fragments):
            if not isinstance(fragment, Mapping):
                continue
            index = fragment.get("index")
            key = index if isinstance(index, int) else position
            entry = state.setdefault(key, {"id": "", "name": "", "arguments": ""})
            raw_id = fragment.get("id")
            if isinstance(raw_id, str) and raw_id and not entry["id"]:
                entry["id"] = raw_id
            function = fragment.get("function")
            if not isinstance(function, Mapping):
                continue
            name = function.get("name")
            if isinstance(name, str) and name and not entry["name"]:
                entry["name"] = name
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                entry["arguments"] += arguments

    async def complete(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> ProviderResult:
        payload = self._payload(messages, model, tools, stream=False)
        try:
            async with self._client() as client:
                response = await client.post(
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
        except httpx.HTTPError as exc:
            logger.warning("provider network error during completion", exc_info=True)
            raise ProviderError("AI provider is unreachable") from exc

        if response.status_code >= 400:
            raise provider_http_error(response.status_code, response.text)

        try:
            body = response.json()
            choice = body["choices"][0]
            message = choice["message"]
            text = message.get("content") or ""
            usage = body.get("usage") or {}
            finish_reason = choice.get("finish_reason")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            logger.warning("provider returned an unexpected completion payload", exc_info=True)
            raise ProviderError("AI provider returned an unexpected response") from exc

        response_model = body.get("model") or model
        input_tokens = int(usage.get("prompt_tokens") or 0)
        output_tokens = int(usage.get("completion_tokens") or 0)
        request_id = body.get("id") if isinstance(body.get("id"), str) and body.get("id") else None
        # Override the token x price estimate with the provider's exact per-
        # request cost when available (best-effort; failure keeps the estimate).
        cost_rub = safe_estimate_cost_rub(
            response_model,
            input_tokens,
            output_tokens,
            self._prices,
            fallback_model=model,
        )
        if request_id is not None:
            exact = await self._exact_cost(request_id)
            if exact is not None:
                cost_rub = exact
        return ProviderResult(
            text=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_rub=cost_rub,
            model=response_model,
            finish_reason=finish_reason,
            tool_calls=_parse_tool_calls(message.get("tool_calls")),
            request_id=request_id,
        )


def _tool_calls_from_state(state: Mapping[int, Mapping[str, str]]) -> tuple[ToolCall, ...]:
    calls: list[ToolCall] = []
    for index in sorted(state):
        entry = state[index]
        name = entry.get("name", "")
        if not name:
            continue
        calls.append(
            ToolCall(
                id=entry.get("id") or f"call-{index}",
                name=name,
                arguments=entry.get("arguments") or "{}",
            )
        )
    return tuple(calls)
