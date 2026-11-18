from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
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

_MODELS_PREFIX = "models/"
_CONTENT_FILTER_REASONS = frozenset(
    {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "IMAGE_SAFETY", "SPII"}
)
_FINISH_REASON_MAP = {"STOP": "stop", "MAX_TOKENS": "length"}


@dataclass(frozen=True)
class _TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0


def map_finish_reason(reason: str | None) -> str | None:
    """Translate a Google finish reason into the provider-neutral vocabulary."""
    if not reason:
        return None
    if reason in _CONTENT_FILTER_REASONS:
        return "content_filter"
    return _FINISH_REASON_MAP.get(reason, reason.lower())


def _strip_models_prefix(model: str) -> str:
    return model[len(_MODELS_PREFIX) :] if model.startswith(_MODELS_PREFIX) else model


def _gemini_content(turn: ProviderTurn) -> dict[str, Any]:
    """One Gemini ``contents`` entry: text plus any inline image parts."""
    parts: list[dict[str, Any]] = []
    if turn.content:
        parts.append({"text": turn.content})
    for url in turn.images:
        parsed = parse_data_url(url)
        if parsed is None:
            continue
        mime, data = parsed
        parts.append({"inline_data": {"mime_type": mime, "data": data}})
    if not parts:
        parts.append({"text": ""})
    return {"role": turn.role, "parts": parts}


def _build_payload(messages: Sequence[ProviderMessage], max_output_tokens: int) -> dict[str, Any]:
    system_parts = [
        message.content
        for message in messages
        if message.role == "system" and message.content.strip()
    ]
    turns = normalize_conversation(messages, assistant_role="model")
    contents = [_gemini_content(turn) for turn in turns]
    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {"maxOutputTokens": max_output_tokens},
    }
    if system_parts:
        payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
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


def _extract_text(candidate: Mapping[str, Any]) -> str:
    content = candidate.get("content")
    if not isinstance(content, Mapping):
        return ""
    parts = content.get("parts")
    if not isinstance(parts, list):
        return ""
    return "".join(
        str(part.get("text") or "")
        for part in parts
        if isinstance(part, Mapping) and part.get("thought") is not True
    )


def _parse_candidate(payload: Mapping[str, Any]) -> tuple[str, str | None]:
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return "", None
    candidate = candidates[0]
    if not isinstance(candidate, Mapping):
        return "", None
    return _extract_text(candidate), map_finish_reason(_as_str(candidate.get("finishReason")))


def _parse_usage(payload: Mapping[str, Any]) -> _TokenUsage:
    usage = payload.get("usageMetadata")
    if not isinstance(usage, Mapping):
        return _TokenUsage()
    return _TokenUsage(
        input_tokens=_as_int(usage.get("promptTokenCount")),
        # Thinking tokens are billed as output; candidatesTokenCount excludes
        # them (BUG-025 p2), so add them to avoid undercounting reasoning.
        output_tokens=_as_int(usage.get("candidatesTokenCount"))
        + _as_int(usage.get("thoughtsTokenCount")),
    )


def _as_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _as_int(value: object) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


class GeminiDirectProvider(ChatProvider):
    """Client for Google's native Generative Language API (streamGenerateContent)."""

    name = "gemini_direct"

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
        headers = {"content-type": "application/json"}
        if self._api_key:
            headers["x-goog-api-key"] = self._api_key
        return headers

    def _url(self, model_id: str, action: str) -> str:
        return f"{self._base_url}/models/{model_id}:{action}"

    async def stream(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> AsyncIterator[ProviderChunk]:
        if tools:
            logger.debug("gemini_direct ignores %s tool definition(s) for now", len(tools))
        model_id = _strip_models_prefix(model)
        payload = _build_payload(messages, self._max_output_tokens)
        usage = _TokenUsage()
        response_model = model_id
        try:
            async with self._client() as client:
                async with client.stream(
                    "POST",
                    f"{self._url(model_id, 'streamGenerateContent')}?alt=sse",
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
                        if event.get("usageMetadata") is not None:
                            usage = _parse_usage(event)
                        event_model = _as_str(event.get("modelVersion"))
                        if event_model:
                            response_model = event_model
                        text, finish_reason = _parse_candidate(event)
                        if finish_reason == "content_filter":
                            logger.warning("provider content filter stopped the streamed response")
                        if text:
                            yield ProviderChunk(text=text)
        except httpx.HTTPError as exc:
            logger.warning("provider network error during streaming", exc_info=True)
            raise ProviderError("AI provider is unreachable") from exc
        except ProviderError:
            raise
        except Exception as exc:
            logger.exception("unexpected provider streaming failure")
            raise ProviderError("AI provider failed while streaming") from exc

        yield ProviderChunk(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_rub=safe_estimate_cost_rub(
                response_model,
                usage.input_tokens,
                usage.output_tokens,
                self._prices,
                fallback_model=model_id,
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
            logger.debug("gemini_direct ignores %s tool definition(s) for now", len(tools))
        model_id = _strip_models_prefix(model)
        payload = _build_payload(messages, self._max_output_tokens)
        try:
            async with self._client() as client:
                response = await client.post(
                    self._url(model_id, "generateContent"),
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
            text, finish_reason = _parse_candidate(body)
            usage = _parse_usage(body)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            logger.warning("provider returned an unexpected completion payload", exc_info=True)
            raise ProviderError("AI provider returned an unexpected response") from exc

        response_model = _as_str(body.get("modelVersion")) or model_id
        return ProviderResult(
            text=text,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_rub=safe_estimate_cost_rub(
                response_model,
                usage.input_tokens,
                usage.output_tokens,
                self._prices,
                fallback_model=model_id,
            ),
            model=response_model,
            finish_reason=finish_reason,
        )
