from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.services.ai.anthropic_direct import AnthropicDirectProvider, map_stop_reason
from app.services.ai.base import ProviderError, ProviderMessage

BASE_URL = "https://anthropic.test/v1"
API_KEY = "anthropic-secret-key"
MODEL = "claude-test"
PRICES = {MODEL: (50.0, 100.0)}


def _provider(handler: Any) -> AnthropicDirectProvider:
    return AnthropicDirectProvider(
        api_key=API_KEY,
        base_url=BASE_URL,
        timeout_seconds=5.0,
        max_output_tokens=123,
        prices=PRICES,
        transport=httpx.MockTransport(handler),
    )


def _event(name: str, payload: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(payload)}\n\n"


def _stream_body() -> bytes:
    return "".join(
        [
            _event(
                "message_start",
                {
                    "type": "message_start",
                    "message": {
                        "model": MODEL,
                        "usage": {"input_tokens": 11, "output_tokens": 1},
                    },
                },
            ),
            _event(
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "text", "text": ""},
                },
            ),
            _event(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": "Hi"},
                },
            ),
            _event("ping", {"type": "ping"}),
            _event(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": " there"},
                },
            ),
            _event(
                "message_delta",
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn"},
                    "usage": {"output_tokens": 7},
                },
            ),
            _event("message_stop", {"type": "message_stop"}),
        ]
    ).encode()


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
async def test_anthropic_normalizes_history_roles(mode: str) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        if mode == "stream":
            return httpx.Response(
                200,
                content=_event(
                    "message_delta",
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": "end_turn"},
                        "usage": {"output_tokens": 1},
                    },
                ).encode(),
            )
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "ok"}],
                "usage": {"input_tokens": 1, "output_tokens": 1},
                "stop_reason": "end_turn",
            },
        )

    provider = _provider(handler)
    if mode == "stream":
        async for _ in provider.stream(_history_window(), MODEL):
            pass
    else:
        await provider.complete(_history_window(), MODEL)

    turns = captured["body"]["messages"]
    roles = [item["role"] for item in turns]
    assert roles == ["user", "assistant"] * 4 + ["user"]
    assert turns[0]["content"] == "u1\n\nu2"
    assert turns[1]["content"] == "a2\n\na3"
    assert all(item["content"] for item in turns)


@pytest.mark.parametrize("mode", ["stream", "complete"])
async def test_anthropic_rejects_history_without_user(mode: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("provider must not be called without a user turn")

    messages = [
        ProviderMessage(role="system", content="be brief"),
        ProviderMessage(role="assistant", content="old answer"),
        ProviderMessage(role="assistant", content="and another one"),
    ]
    provider = AnthropicDirectProvider(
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


async def test_anthropic_stream_maps_request_and_parses_events() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = request.url
        captured["headers"] = request.headers
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, content=_stream_body())

    provider = _provider(handler)
    chunks = [chunk async for chunk in provider.stream(_messages(), MODEL)]

    assert captured["url"].path == "/v1/messages"
    assert captured["headers"]["x-api-key"] == API_KEY
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert captured["headers"]["content-type"] == "application/json"
    body = captured["body"]
    assert body["model"] == MODEL
    assert body["max_tokens"] == 123
    assert body["stream"] is True
    assert body["system"] == "be brief"
    assert body["messages"] == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
        {"role": "user", "content": "again"},
    ]

    assert [chunk.text for chunk in chunks] == ["Hi", " there", ""]
    final = chunks[-1]
    assert final.input_tokens == 11
    assert final.output_tokens == 7
    assert final.model == MODEL
    assert final.cost_rub == pytest.approx(0.00125)


async def test_anthropic_stream_counts_cache_tokens_as_input() -> None:
    """BUG-025 p2: prompt-caching tokens are billed input, not counted by
    ``input_tokens`` alone, so they must be added."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = "".join(
            [
                _event(
                    "message_start",
                    {
                        "type": "message_start",
                        "message": {
                            "model": MODEL,
                            "usage": {
                                "input_tokens": 10,
                                "cache_read_input_tokens": 40,
                                "cache_creation_input_tokens": 5,
                                "output_tokens": 1,
                            },
                        },
                    },
                ),
                _event(
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "text_delta", "text": "x"},
                    },
                ),
                _event(
                    "message_delta",
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": "end_turn"},
                        "usage": {"output_tokens": 2},
                    },
                ),
                _event("message_stop", {"type": "message_stop"}),
            ]
        ).encode()
        return httpx.Response(200, content=body)

    chunks = [chunk async for chunk in _provider(handler).stream(_messages(), MODEL)]
    final = chunks[-1]
    assert final.input_tokens == 55  # 10 + 40 + 5
    assert final.output_tokens == 2


async def test_anthropic_stream_omits_empty_system_and_ignores_non_text_delta() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content="".join(
                [
                    _event(
                        "message_start",
                        {
                            "type": "message_start",
                            "message": {
                                "model": MODEL,
                                "usage": {"input_tokens": 2, "output_tokens": 0},
                            },
                        },
                    ),
                    _event(
                        "content_block_delta",
                        {
                            "type": "content_block_delta",
                            "delta": {
                                "type": "input_json_delta",
                                "partial_json": "{}",
                            },
                        },
                    ),
                    _event(
                        "message_delta",
                        {
                            "type": "message_delta",
                            "delta": {"stop_reason": "max_tokens"},
                            "usage": {"output_tokens": 3},
                        },
                    ),
                ]
            ).encode(),
        )

    messages = [ProviderMessage(role="user", content="hi")]
    chunks = [chunk async for chunk in _provider(handler).stream(messages, MODEL)]

    assert "system" not in captured["body"]
    assert [chunk.text for chunk in chunks] == [""]
    assert chunks[-1].input_tokens == 2
    assert chunks[-1].output_tokens == 3


async def test_anthropic_complete_parses_text_usage_and_stop_reason() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = request.url
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "content": [
                    {"type": "text", "text": "Hello"},
                    {"type": "tool_use", "id": "tool-1", "name": "lookup", "input": {}},
                ],
                "usage": {"input_tokens": 9, "output_tokens": 4},
                "stop_reason": "max_tokens",
            },
        )

    result = await _provider(handler).complete(_messages(), MODEL)

    assert captured["url"].path == "/v1/messages"
    assert "stream" not in captured["body"]
    assert captured["body"]["system"] == "be brief"
    assert result.text == "Hello"
    assert result.input_tokens == 9
    assert result.output_tokens == 4
    assert result.cost_rub == pytest.approx(0.00085)
    assert result.model == MODEL
    assert result.finish_reason == "length"


def test_anthropic_maps_stop_reasons() -> None:
    assert map_stop_reason("end_turn") == "stop"
    assert map_stop_reason("stop_sequence") == "stop"
    assert map_stop_reason("max_tokens") == "length"
    assert map_stop_reason("model_context_window_exceeded") == "length"
    assert map_stop_reason("refusal") == "content_filter"
    assert map_stop_reason("tool_use") == "tool_use"
    assert map_stop_reason("pause_turn") == "pause_turn"
    assert map_stop_reason(None) is None


async def test_anthropic_stream_error_event_is_safe() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_event(
                "error",
                {
                    "type": "error",
                    "error": {
                        "type": "overloaded_error",
                        "message": "account detail that must stay private",
                    },
                },
            ).encode(),
        )

    provider = _provider(handler)
    messages = [ProviderMessage(role="user", content="hi")]

    with pytest.raises(ProviderError, match="failed while streaming") as excinfo:
        async for _ in provider.stream(messages, MODEL):
            pass

    message = str(excinfo.value)
    assert "account detail" not in message
    assert API_KEY not in message


async def test_anthropic_stream_skips_malformed_sse_lines() -> None:
    valid = _event(
        "content_block_delta",
        {
            "type": "content_block_delta",
            "delta": {"type": "text_delta", "text": "ok"},
        },
    ).encode()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"data: {not json}\n\n" + valid)

    provider = _provider(handler)
    messages = [ProviderMessage(role="user", content="hi")]
    chunks = [chunk async for chunk in provider.stream(messages, MODEL)]

    assert "".join(chunk.text for chunk in chunks) == "ok"


async def test_anthropic_malformed_price_entry_costs_zero() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "Hello"}],
                "usage": {"input_tokens": 9, "output_tokens": 4},
                "stop_reason": "end_turn",
            },
        )

    provider = AnthropicDirectProvider(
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
async def test_anthropic_http_errors_are_safe(status: int, expected: str, mode: str) -> None:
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


async def test_anthropic_malformed_payload_is_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"content": "not-a-list"})

    with pytest.raises(ProviderError, match="unexpected response"):
        await _provider(handler).complete(_messages(), MODEL)


async def test_anthropic_network_error_is_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(ProviderError, match="unreachable"):
        await _provider(handler).complete(_messages(), MODEL)
