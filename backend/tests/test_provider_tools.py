from __future__ import annotations

import json
from typing import Any

import httpx

from app.services.ai.anthropic_direct import AnthropicDirectProvider
from app.services.ai.base import ProviderMessage, ToolCall, ToolSpec
from app.services.ai.gemini_direct import GeminiDirectProvider
from app.services.ai.openai_compatible import OpenAICompatibleProvider

BASE_URL = "https://openai.test/v1"
MODEL = "test-model"
TOOL = ToolSpec(
    name="get_current_time",
    description="Current UTC time",
    parameters={
        "type": "object",
        "properties": {},
    },
)


def _provider(handler: Any) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        api_key="secret",
        base_url=BASE_URL,
        timeout_seconds=5.0,
        max_output_tokens=100,
        transport=httpx.MockTransport(handler),
    )


def _sse(*events: dict[str, Any]) -> bytes:
    body = b"".join(f"data: {json.dumps(event)}\n\n".encode() for event in events)
    return body + b"data: [DONE]\n\n"


async def test_openai_stream_aggregates_fragmented_tool_calls() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=_sse(
                {
                    "model": MODEL,
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "get_current_time",
                                            "arguments": '{"a"',
                                        },
                                    }
                                ]
                            }
                        }
                    ],
                },
                {
                    "model": MODEL,
                    "choices": [
                        {"delta": {"tool_calls": [{"index": 0, "function": {"arguments": ":1}"}}]}}
                    ],
                },
                {
                    "model": MODEL,
                    "choices": [{"delta": {}, "finish_reason": "tool_calls"}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 4},
                },
            ),
        )

    messages = [
        ProviderMessage(role="user", content="hi"),
        ProviderMessage(
            role="assistant",
            content="",
            tool_calls=(ToolCall(id="call_1", name="get_current_time", arguments="{}"),),
        ),
        ProviderMessage(
            role="tool",
            content='{"summary":"ok"}',
            tool_call_id="call_1",
            name="get_current_time",
        ),
    ]
    chunks = [chunk async for chunk in _provider(handler).stream(messages, MODEL, (TOOL,))]

    tool_chunk = next(chunk for chunk in chunks if chunk.tool_calls)
    assert tool_chunk.tool_calls == (
        ToolCall(id="call_1", name="get_current_time", arguments='{"a":1}'),
    )
    assert chunks[-1].input_tokens == 3
    assert chunks[-1].output_tokens == 4

    body = captured["body"]
    assert body["tool_choice"] == "auto"
    assert body["tools"][0]["function"]["name"] == "get_current_time"
    assert body["messages"][1]["tool_calls"] == [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "get_current_time", "arguments": "{}"},
        }
    ]
    assert body["messages"][2] == {
        "role": "tool",
        "content": '{"summary":"ok"}',
        "tool_call_id": "call_1",
        "name": "get_current_time",
    }


async def test_openai_stream_still_yields_text_and_usage_without_tools() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse(
                {"choices": [{"delta": {"content": "Hel"}}]},
                {"choices": [{"delta": {"content": "lo"}}]},
                {
                    "choices": [{"delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 2, "completion_tokens": 3},
                },
            ),
        )

    chunks = [
        chunk
        async for chunk in _provider(handler).stream(
            [ProviderMessage(role="user", content="hi")], MODEL
        )
    ]

    assert "".join(chunk.text for chunk in chunks) == "Hello"
    assert all(not chunk.tool_calls for chunk in chunks)
    assert chunks[-1].input_tokens == 2
    assert chunks[-1].output_tokens == 3


async def test_openai_stream_propagates_finish_reason() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse(
                {"choices": [{"delta": {"reasoning": "thinking a lot "}}]},
                {"choices": [{"delta": {"content": "partial"}}]},
                {
                    "choices": [{"delta": {}, "finish_reason": "length"}],
                    "usage": {"prompt_tokens": 2, "completion_tokens": 9000},
                },
            ),
        )

    chunks = [
        chunk
        async for chunk in _provider(handler).stream(
            [ProviderMessage(role="user", content="hi")], MODEL
        )
    ]

    assert "".join(chunk.reasoning for chunk in chunks) == "thinking a lot "
    assert "".join(chunk.text for chunk in chunks) == "partial"
    # The final chunk carries the provider's finish reason so the caller can
    # tell truncation by the output limit from a genuinely empty completion.
    assert chunks[-1].finish_reason == "length"


async def test_openai_complete_parses_tool_calls_and_sends_tools() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_9",
                                    "type": "function",
                                    "function": {
                                        "name": "get_current_time",
                                        "arguments": '{"limit":5}',
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 7, "completion_tokens": 8},
            },
        )

    result = await _provider(handler).complete(
        [ProviderMessage(role="user", content="hi")], MODEL, (TOOL,)
    )

    assert result.text == ""
    assert result.finish_reason == "tool_calls"
    assert result.tool_calls == (
        ToolCall(id="call_9", name="get_current_time", arguments='{"limit":5}'),
    )
    assert result.input_tokens == 7
    assert captured["body"]["tools"][0]["function"]["description"] == "Current UTC time"
    assert captured["body"]["tool_choice"] == "auto"


async def test_openai_complete_without_tools_is_unchanged() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "choices": [
                    {"message": {"role": "assistant", "content": "hello"}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 2},
            },
        )

    result = await _provider(handler).complete([ProviderMessage(role="user", content="hi")], MODEL)

    assert result.text == "hello"
    assert result.tool_calls == ()
    assert "tools" not in captured["body"]
    assert "tool_choice" not in captured["body"]


async def test_direct_providers_accept_tools_without_native_payload() -> None:
    def gemini_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert "tools" not in body
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]},
        )

    gemini = GeminiDirectProvider(
        api_key="key",
        base_url="https://gemini.test/v1beta",
        timeout_seconds=5.0,
        max_output_tokens=10,
        transport=httpx.MockTransport(gemini_handler),
    )
    gemini_result = await gemini.complete(
        [ProviderMessage(role="user", content="hi")], "gemini-test", (TOOL,)
    )
    assert gemini_result.text == "ok"

    def anthropic_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert "tools" not in body
        return httpx.Response(
            200,
            json={"content": [{"type": "text", "text": "ok"}]},
        )

    anthropic = AnthropicDirectProvider(
        api_key="key",
        base_url="https://anthropic.test/v1",
        timeout_seconds=5.0,
        max_output_tokens=10,
        transport=httpx.MockTransport(anthropic_handler),
    )
    anthropic_result = await anthropic.complete(
        [ProviderMessage(role="user", content="hi")], "claude-test", (TOOL,)
    )
    assert anthropic_result.text == "ok"
