from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from app.services.ai.base import ProviderChunk, ProviderError, ProviderMessage
from app.services.ai.gemini_direct import GeminiDirectProvider, map_finish_reason

BASE_URL = "https://gemini.test/v1beta"
API_KEY = "gemini-secret-key"
MODEL = "gemini-test"
PRICES = {MODEL: (100.0, 200.0)}


def _provider(handler: Any) -> GeminiDirectProvider:
    return GeminiDirectProvider(
        api_key=API_KEY,
        base_url=BASE_URL,
        timeout_seconds=5.0,
        max_output_tokens=123,
        prices=PRICES,
        transport=httpx.MockTransport(handler),
    )


def _sse(*events: dict[str, Any]) -> bytes:
    return b"".join(f"data: {json.dumps(event)}\n\n".encode() for event in events)


async def _collect(
    provider: GeminiDirectProvider, model: str = MODEL
) -> AsyncIterator[ProviderChunk]:
    messages = [ProviderMessage(role="user", content="hi")]
    async for chunk in provider.stream(messages, model):
        yield chunk


def _messages() -> list[ProviderMessage]:
    return [
        ProviderMessage(role="system", content="be brief"),
        ProviderMessage(role="user", content="hi"),
        ProviderMessage(role="assistant", content="hello"),
        ProviderMessage(role="user", content="again"),
    ]


HISTORY_ROLES = [
    "assistant",
    "user",
    "user",
    "assistant",
    "assistant",
    "user",
    "assistant",
    "user",
    "assistant",
    "user",
    "assistant",
    "user",
]


def _history_window() -> list[ProviderMessage]:
    counters = {"user": 0, "assistant": 0}
    messages: list[ProviderMessage] = []
    for role in HISTORY_ROLES:
        counters[role] += 1
        prefix = "u" if role == "user" else "a"
        messages.append(ProviderMessage(role=role, content=f"{prefix}{counters[role]}"))
    return messages


@pytest.mark.parametrize("mode", ["stream", "complete"])
async def test_gemini_normalizes_history_roles(mode: str) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        if mode == "stream":
            return httpx.Response(200, content=_sse({"candidates": [{"finishReason": "STOP"}]}))
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]},
        )

    provider = _provider(handler)
    if mode == "stream":
        async for _ in provider.stream(_history_window(), MODEL):
            pass
    else:
        await provider.complete(_history_window(), MODEL)

    contents = captured["body"]["contents"]
    roles = [item["role"] for item in contents]
    assert roles == ["user", "model"] * 4 + ["user"]
    assert contents[0]["parts"][0]["text"] == "u1\n\nu2"
    assert contents[1]["parts"][0]["text"] == "a2\n\na3"
    assert all(item["parts"][0]["text"] for item in contents)


@pytest.mark.parametrize("mode", ["stream", "complete"])
async def test_gemini_rejects_history_without_user(mode: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("provider must not be called without a user turn")

    messages = [
        ProviderMessage(role="system", content="be brief"),
        ProviderMessage(role="assistant", content="old answer"),
        ProviderMessage(role="assistant", content="and another one"),
    ]
    provider = GeminiDirectProvider(
        api_key=API_KEY,
        base_url=BASE_URL,
        timeout_seconds=5.0,
        max_output_tokens=123,
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderError, match="сообщение пользователя"):
        if mode == "stream":
            async for _ in provider.stream(messages, MODEL):
                pass
        else:
            await provider.complete(messages, MODEL)


async def test_gemini_stream_maps_request_and_parses_usage() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = request.url
        captured["key"] = request.headers.get("x-goog-api-key")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=_sse(
                {
                    "candidates": [
                        {
                            "content": {"parts": [{"text": "Hel"}]},
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 10,
                        "candidatesTokenCount": 2,
                    },
                },
                {
                    "candidates": [
                        {
                            "content": {"parts": [{"text": "lo"}]},
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 10,
                        "candidatesTokenCount": 5,
                    },
                },
            ),
        )

    provider = _provider(handler)
    chunks = [chunk async for chunk in provider.stream(_messages(), f"models/{MODEL}")]

    assert captured["url"].path == f"/v1beta/models/{MODEL}:streamGenerateContent"
    assert captured["url"].params["alt"] == "sse"
    assert captured["key"] == API_KEY
    body = captured["body"]
    assert body["systemInstruction"] == {"parts": [{"text": "be brief"}]}
    assert body["contents"] == [
        {"role": "user", "parts": [{"text": "hi"}]},
        {"role": "model", "parts": [{"text": "hello"}]},
        {"role": "user", "parts": [{"text": "again"}]},
    ]
    assert body["generationConfig"]["maxOutputTokens"] == 123

    assert [chunk.text for chunk in chunks] == ["Hel", "lo", ""]
    assert chunks[0].input_tokens == 0
    final = chunks[-1]
    assert final.input_tokens == 10
    assert final.output_tokens == 5
    assert final.model == MODEL
    assert final.cost_rub == pytest.approx(0.002)


async def test_gemini_stream_reports_length_for_max_tokens() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse(
                {
                    "candidates": [{"content": {"parts": [{"text": "cut"}]}}],
                    "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1},
                },
                {
                    "candidates": [{"finishReason": "MAX_TOKENS"}],
                    "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1},
                },
            ),
        )

    assert map_finish_reason("MAX_TOKENS") == "length"
    assert map_finish_reason("IMAGE_SAFETY") == "content_filter"
    assert map_finish_reason("SPII") == "content_filter"
    chunks = [chunk async for chunk in _collect(_provider(handler))]

    assert "".join(chunk.text for chunk in chunks) == "cut"
    assert chunks[-1].input_tokens == 1
    assert chunks[-1].output_tokens == 1


async def test_gemini_stream_without_text_returns_usage_chunk() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse(
                {
                    "candidates": [{"finishReason": "SAFETY"}],
                    "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 0},
                }
            ),
        )

    chunks = [chunk async for chunk in _collect(_provider(handler))]

    assert len(chunks) == 1
    assert chunks[0].text == ""
    assert chunks[0].input_tokens == 3


async def test_gemini_complete_parses_text_usage_and_finish_reason() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = request.url
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "modelVersion": MODEL,
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [{"text": "Hello"}]},
                        "finishReason": "MAX_TOKENS",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 5,
                },
            },
        )

    result = await _provider(handler).complete(_messages(), MODEL)

    assert captured["url"].path == f"/v1beta/models/{MODEL}:generateContent"
    assert "stream" not in captured["body"]
    assert result.text == "Hello"
    assert result.input_tokens == 10
    assert result.output_tokens == 5
    assert result.cost_rub == pytest.approx(0.002)
    assert result.model == MODEL
    assert result.finish_reason == "length"


async def test_gemini_counts_thinking_tokens_as_output() -> None:
    """BUG-025 p2: thoughtsTokenCount is billed as output but excluded from
    candidatesTokenCount, so it must be added."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "modelVersion": MODEL,
                "candidates": [
                    {
                        "content": {"parts": [{"text": "Hi"}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 5,
                    "thoughtsTokenCount": 4,
                },
            },
        )

    result = await _provider(handler).complete(_messages(), MODEL)
    assert result.input_tokens == 10
    assert result.output_tokens == 9  # 5 candidates + 4 thinking


async def test_gemini_skips_thinking_parts_in_answers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "modelVersion": MODEL,
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"text": "internal reasoning", "thought": True},
                                {"text": "Visible answer"},
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 2},
            },
        )

    result = await _provider(handler).complete(_messages(), MODEL)

    assert result.text == "Visible answer"


async def test_gemini_complete_without_candidates_returns_empty_text() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"usageMetadata": {}})

    result = await _provider(handler).complete(_messages(), MODEL)

    assert result.text == ""
    assert result.finish_reason is None


async def test_gemini_complete_maps_safety_to_content_filter() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [{"finishReason": "SAFETY"}],
                "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 0},
            },
        )

    result = await _provider(handler).complete(_messages(), MODEL)

    assert result.finish_reason == "content_filter"
    assert result.text == ""


async def test_gemini_stream_skips_malformed_sse_lines() -> None:
    valid = json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}).encode()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"data: {not json}\n\ndata: " + valid + b"\n\n")

    chunks = [chunk async for chunk in _collect(_provider(handler))]

    assert "".join(chunk.text for chunk in chunks) == "ok"


async def test_gemini_malformed_price_entry_costs_zero() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Hello"}]}}],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
            },
        )

    provider = GeminiDirectProvider(
        api_key=API_KEY,
        base_url=BASE_URL,
        timeout_seconds=5.0,
        max_output_tokens=123,
        prices={MODEL: ("oops", 1)},
        transport=httpx.MockTransport(handler),
    )

    result = await provider.complete(_messages(), MODEL)

    assert result.cost_rub == 0.0


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, "HTTP 400"),
        (401, "HTTP 401"),
        (429, "ограничил"),
        (500, "недоступен"),
    ],
)
@pytest.mark.parametrize("mode", ["complete", "stream"])
async def test_gemini_http_errors_are_safe(status: int, expected: str, mode: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text="prompt echo and account details")

    provider = _provider(handler)
    messages = [ProviderMessage(role="user", content="hi")]

    with pytest.raises(ProviderError) as excinfo:
        if mode == "complete":
            await provider.complete(messages, MODEL)
        else:
            async for _ in provider.stream(messages, MODEL):
                pass

    message = str(excinfo.value)
    assert expected in message
    assert API_KEY not in message
    assert "prompt echo" not in message


async def test_gemini_malformed_payload_is_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json at all")

    with pytest.raises(ProviderError, match="unexpected response"):
        await _provider(handler).complete(_messages(), MODEL)


async def test_gemini_network_error_is_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(ProviderError, match="unreachable"):
        await _provider(handler).complete(_messages(), MODEL)
