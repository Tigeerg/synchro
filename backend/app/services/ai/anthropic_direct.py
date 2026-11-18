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
    ToolSpec,
    parse_data_url,
)
from app.services.ai.http_errors import provider_http_error
from app.services.ai.pricing import safe_estimate_cost_rub
from app.services.ai.roles import ProviderTurn, normalize_conversation

logger = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2023-06-01"
_STOP_REASON_MAP = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "model_context_window_exceeded": "length",
    "refusal": "content_filter",
}


def map_stop_reason(reason: str | None) -> str | None:
    """Translate an Anthropic stop reason into the provider-neutral vocabulary."""
    if not reason:
        return None
    return _STOP_REASON_MAP.get(reason, reason.lower())


def _anthropic_message(turn: ProviderTurn) -> dict[str, Any]:
    """One Anthropic message: a plain string, or text + base64 image blocks."""
    if not turn.images:
        return {"role": turn.role, "content": turn.content}
    blocks: list[dict[str, Any]] = []
    if turn.content:
        blocks.append({"type": "text", "text": turn.content})
    for url in turn.images:
        parsed = parse_data_url(url)
        if parsed is None:
            continue
        mime, data = parsed
        blocks.append(
            {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}
        )
    if not blocks:
        return {"role": turn.role, "content": turn.content}
    return {"role": turn.role, "content": blocks}


def _build_payload(
    messages: Sequence[ProviderMessage],
    model: str,
    max_output_tokens: int,
    *,
    stream: bool,
) -> dict[str, Any]:
    system_parts = [
        message.content
        for message in messages
        if message.role == "system" and message.content.strip()
    ]
    turns = normalize_conversation(messages, assistant_role="assistant")
    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": max_output_tokens,
        "messages": [_anthropic_message(turn) for turn in turns],
    }
    if system_parts:
        payload["system"] = "\n\n".join(system_parts)
    if stream:
        payload["stream"] = True
    return payload


def _parse_sse_line(line: str) -> Mapping[str, Any] | None:
    if not line.startswith("data:"):
        return None
    data = line[5:].strip()
    if not data or data == "[DONE]":
        return None
    try:
        event = json.loads(data)
    except json.JSONDecodeError:
        logger.debug("ignored malformed provider SSE chunk")
        return None
    return event if isinstance(event, Mapping) else None


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _as_int(value: object) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _extract_text(body: Mapping[str, Any]) -> str:
    content = body.get("content")
    if not isinstance(content, list):
        raise ValueError("content must be a list")
    return "".join(
        str(block.get("text") or "")
        for block in content
        if isinstance(block, Mapping) and block.get("type") == "text"
    )


class AnthropicDirectProvider(ChatProvider):
    """Client for Anthropic's native Messages API."""

    name = "anthropic_direct"

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str,
        timeout_seconds: float,
        max_output_tokens: int,
        prices: Mapping[str, Sequence[float]] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = httpx.Timeout(timeout_seconds, connect=15.0)
        self._max_output_tokens = max_output_tokens
        self._prices = prices or {}
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    def _headers(self) -> dict[str, str]:
        return {
            "content-type": "application/json",
            "x-api-key": self._api_key,
            "anthropic-version": ANTHROPIC_VERSION,
        }

    @property
    def _messages_url(self) -> str:
        return f"{self._base_url}/messages"

    async def stream(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> AsyncIterator[ProviderChunk]:
        if tools:
            logger.debug("anthropic_direct ignores %s tool definition(s) for now", len(tools))
        payload = _build_payload(messages, model, self._max_output_tokens, stream=True)
        input_tokens = 0
        output_tokens = 0
        response_model = model
        try:
            async with self._client() as client:
                async with client.stream(
                    "POST",
                    self._messages_url,
                    headers=self._headers(),
                    json=payload,
                ) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode(errors="replace")
                        raise provider_http_error(response.status_code, body)
                    async for line in response.aiter_lines():
                        event = _parse_sse_line(line)
                        if event is None:
                            continue
                        event_type = event.get("type")
                        if event_type == "message_start":
                            message = _mapping(event.get("message"))
                            usage = _mapping(message.get("usage"))
                            # Prompt caching: input_tokens excludes the cached
                            # read/creation tokens, but the provider bills them
                            # (BUG-025 p2) — count them as input.
                            input_tokens = (
                                _as_int(usage.get("input_tokens"))
                                + _as_int(usage.get("cache_read_input_tokens"))
                                + _as_int(usage.get("cache_creation_input_tokens"))
                            )
                            event_model = _as_str(message.get("model"))
                            if event_model:
                                response_model = event_model
                        elif event_type == "content_block_delta":
                            delta = _mapping(event.get("delta"))
                            if delta.get("type") != "text_delta":
                                continue
                            text = _as_str(delta.get("text"))
                            if text:
                                yield ProviderChunk(text=text)
                        elif event_type == "message_delta":
                            delta = _mapping(event.get("delta"))
                            usage = _mapping(event.get("usage"))
                            output_tokens = _as_int(usage.get("output_tokens"))
                            stop_reason = map_stop_reason(_as_str(delta.get("stop_reason")))
                            if stop_reason == "content_filter":
                                logger.warning(
                                    "provider content filter stopped the streamed response"
                                )
                        elif event_type == "error":
                            logger.warning("provider reported a streaming error")
                            raise ProviderError("AI provider failed while streaming")
        except httpx.HTTPError as exc:
            logger.warning("provider network error during streaming", exc_info=True)
            raise ProviderError("AI provider is unreachable") from exc
        except ProviderError:
            raise
        except Exception as exc:
            logger.exception("unexpected provider streaming failure")
            raise ProviderError("AI provider failed while streaming") from exc

        yield ProviderChunk(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_rub=safe_estimate_cost_rub(
                response_model,
                input_tokens,
                output_tokens,
                self._prices,
                fallback_model=model,
            ),
            model=response_model,
        )

    async def complete(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> ProviderResult:
        if tools:
            logger.debug("anthropic_direct ignores %s tool definition(s) for now", len(tools))
        payload = _build_payload(messages, model, self._max_output_tokens, stream=False)
        try:
            async with self._client() as client:
                response = await client.post(
                    self._messages_url,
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
            if not isinstance(body, dict):
                raise ValueError("response body must be a JSON object")
            text = _extract_text(body)
            usage = _mapping(body.get("usage"))
            input_tokens = (
                _as_int(usage.get("input_tokens"))
                + _as_int(usage.get("cache_read_input_tokens"))
                + _as_int(usage.get("cache_creation_input_tokens"))
            )
            output_tokens = _as_int(usage.get("output_tokens"))
            finish_reason = map_stop_reason(_as_str(body.get("stop_reason")))
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            logger.warning("provider returned an unexpected completion payload", exc_info=True)
            raise ProviderError("AI provider returned an unexpected response") from exc

        response_model = _as_str(body.get("model")) or model
        return ProviderResult(
            text=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_rub=safe_estimate_cost_rub(
                response_model,
                input_tokens,
                output_tokens,
                self._prices,
                fallback_model=model,
            ),
            model=response_model,
            finish_reason=finish_reason,
        )
