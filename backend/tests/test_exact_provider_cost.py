from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest

from app.core.config import Settings
from app.models.chat import Conversation
from app.models.user import User
from app.services.ai import requests_cost as requests_cost_module
from app.services.ai.base import ProviderMessage
from app.services.ai.images import GeneratedImage, ImageClient
from app.services.ai.openai_compatible import OpenAICompatibleProvider

AITUNNEL_BASE = "https://api.aitunnel.ru/v1"
MODEL = "test-model"
PRICES = {"test-model": [100.0, 200.0]}  # RUB per 1M tokens


def _estimate(input_tokens: int = 10, output_tokens: int = 5) -> float:
    # (10/1e6 * 100) + (5/1e6 * 200) = 0.002
    return round((input_tokens / 1_000_000) * 100 + (output_tokens / 1_000_000) * 200, 6)


def _sse(*events: dict[str, Any]) -> bytes:
    body = b"".join(f"data: {json.dumps(event)}\n\n".encode() for event in events)
    return body + b"data: [DONE]\n\n"


def _provider(
    handler: Any,
    *,
    base_url: str = AITUNNEL_BASE,
    exact: bool = True,
    markup: float = 1.0,
) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        api_key="secret",
        base_url=base_url,
        timeout_seconds=5.0,
        max_output_tokens=100,
        prices=PRICES,
        transport=httpx.MockTransport(handler),
        exact_provider_cost=exact,
        price_markup=markup,
    )


# --- config ------------------------------------------------------------------


def test_exact_provider_cost_defaults_on() -> None:
    assert Settings().exact_provider_cost is True


def test_exact_provider_cost_can_be_disabled() -> None:
    assert Settings(exact_provider_cost=False).exact_provider_cost is False
    assert Settings(exact_provider_cost=True).exact_provider_cost is True


# --- requests_cost lookup unit tests -----------------------------------------


_REAL_ASYNC_CLIENT = httpx.AsyncClient


class _AsyncClient:
    def __init__(self, transport: httpx.AsyncBaseTransport) -> None:
        self._inner = _REAL_ASYNC_CLIENT(transport=transport)

    async def __aenter__(self):
        await self._inner.__aenter__()
        return self

    async def __aexit__(self, *args):
        await self._inner.__aexit__(*args)

    async def get(self, *args, **kwargs):
        return await self._inner.get(*args, **kwargs)


def _patch_async_client(monkeypatch, handler: Any) -> None:
    monkeypatch.setattr(
        requests_cost_module.httpx,
        "AsyncClient",
        lambda *a, **k: _AsyncClient(httpx.MockTransport(handler)),
    )


async def test_lookup_returns_exact_cost_rub(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "aitunnel/requests/chat-1" in str(request.url)
        assert request.headers["Authorization"] == "Bearer key"
        return httpx.Response(200, json={"id": "chat-1", "cost_rub": 12.34})

    _patch_async_client(monkeypatch, handler)
    cost = await requests_cost_module.fetch_aitunnel_request_cost_rub(
        AITUNNEL_BASE, "key", "chat-1"
    )
    assert cost == pytest.approx(12.34)


async def test_lookup_skips_non_aitunnel_host() -> None:
    # Non-AITunnel host must short-circuit (None) without any HTTP call.
    cost = await requests_cost_module.fetch_aitunnel_request_cost_rub(
        "https://api.other.test/v1", "key", "chat-1"
    )
    assert cost is None


async def test_lookup_empty_request_id_returns_none() -> None:
    assert (
        await requests_cost_module.fetch_aitunnel_request_cost_rub(AITUNNEL_BASE, "k", "") is None
    )


async def test_lookup_non_200_returns_none(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    _patch_async_client(monkeypatch, handler)
    assert (
        await requests_cost_module.fetch_aitunnel_request_cost_rub(AITUNNEL_BASE, "k", "chat-1")
        is None
    )


async def test_lookup_non_numeric_cost_returns_none(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "chat-1", "cost_rub": "oops"})

    _patch_async_client(monkeypatch, handler)
    assert (
        await requests_cost_module.fetch_aitunnel_request_cost_rub(AITUNNEL_BASE, "k", "chat-1")
        is None
    )


async def test_lookup_non_json_returns_none(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>")

    _patch_async_client(monkeypatch, handler)
    assert (
        await requests_cost_module.fetch_aitunnel_request_cost_rub(AITUNNEL_BASE, "k", "chat-1")
        is None
    )


async def test_lookup_network_error_returns_none(monkeypatch) -> None:
    async def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    _patch_async_client(monkeypatch, boom)
    assert (
        await requests_cost_module.fetch_aitunnel_request_cost_rub(AITUNNEL_BASE, "k", "chat-1")
        is None
    )


# --- streaming: id capture + exact cost --------------------------------------


async def test_streaming_captures_id_and_uses_exact_cost() -> None:
    exact_calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "/aitunnel/requests/" in request.url.path:
            exact_calls.append(str(request.url))
            return httpx.Response(200, json={"id": "chat-abc", "cost_rub": 12.34})
        return httpx.Response(
            200,
            content=_sse(
                {
                    "id": "chat-abc",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {"content": "hi"}}],
                },
                {
                    "id": "chat-abc",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            ),
        )

    messages = [ProviderMessage(role="user", content="hi")]
    chunks = [c async for c in _provider(handler).stream(messages, MODEL)]

    final = chunks[-1]
    assert final.request_id == "chat-abc"
    assert final.cost_rub == pytest.approx(12.34)  # exact, not the 0.002 estimate
    assert exact_calls == [f"{AITUNNEL_BASE}/aitunnel/requests/chat-abc"]


async def test_streaming_exact_cost_platform_key_applies_markup() -> None:
    """BUG-025: a platform key pays provider cost x markup even on the exact path."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "/aitunnel/requests/" in request.url.path:
            return httpx.Response(200, json={"id": "chat-abc", "cost_rub": 12.34})
        return httpx.Response(
            200,
            content=_sse(
                {
                    "id": "chat-abc",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {"content": "hi"}}],
                },
                {
                    "id": "chat-abc",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            ),
        )

    messages = [ProviderMessage(role="user", content="hi")]
    chunks = [c async for c in _provider(handler, markup=1.2).stream(messages, MODEL)]
    assert chunks[-1].cost_rub == pytest.approx(round(12.34 * 1.2, 6))


async def test_streaming_exact_cost_failure_keeps_estimate() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "/aitunnel/requests/" in request.url.path:
            return httpx.Response(500, text="boom")
        return httpx.Response(
            200,
            content=_sse(
                {
                    "id": "chat-abc",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {"content": "hi"}}],
                },
                {
                    "id": "chat-abc",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            ),
        )

    messages = [ProviderMessage(role="user", content="hi")]
    chunks = [c async for c in _provider(handler).stream(messages, MODEL)]
    assert chunks[-1].cost_rub == pytest.approx(_estimate())


async def test_streaming_exact_cost_toggle_off_uses_estimate() -> None:
    exact_calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "/aitunnel/requests/" in request.url.path:
            exact_calls.append(str(request.url))
            return httpx.Response(200, json={"cost_rub": 12.34})
        return httpx.Response(
            200,
            content=_sse(
                {
                    "id": "chat-abc",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {"content": "hi"}}],
                },
                {
                    "id": "chat-abc",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            ),
        )

    messages = [ProviderMessage(role="user", content="hi")]
    chunks = [c async for c in _provider(handler, exact=False).stream(messages, MODEL)]
    assert chunks[-1].cost_rub == pytest.approx(_estimate())
    assert chunks[-1].request_id == "chat-abc"  # id still captured
    assert exact_calls == []  # lookup disabled


async def test_streaming_only_for_aitunnel_host() -> None:
    exact_calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "/aitunnel/requests/" in request.url.path:
            exact_calls.append(str(request.url))
            return httpx.Response(200, json={"cost_rub": 12.34})
        return httpx.Response(
            200,
            content=_sse(
                {
                    "id": "chat-abc",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {"content": "hi"}}],
                },
                {
                    "id": "chat-abc",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            ),
        )

    messages = [ProviderMessage(role="user", content="hi")]
    # Non-AITunnel host -> the exact-cost lookup short-circuits (no HTTP).
    chunks = [
        c
        async for c in _provider(handler, base_url="https://api.other.test/v1").stream(
            messages, MODEL
        )
    ]
    assert chunks[-1].cost_rub == pytest.approx(_estimate())
    assert exact_calls == []


# --- non-streaming complete: exact cost --------------------------------------


def _completion_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chat-def",
            "model": MODEL,
            "object": "chat.completion",
            "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        },
    )


async def test_complete_uses_exact_cost() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "/aitunnel/requests/" in request.url.path:
            return httpx.Response(200, json={"id": "chat-def", "cost_rub": 55.5})
        return _completion_response()

    result = await _provider(handler).complete([ProviderMessage(role="user", content="hi")], MODEL)
    assert result.request_id == "chat-def"
    assert result.cost_rub == pytest.approx(55.5)


async def test_complete_exact_cost_failure_keeps_estimate() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "/aitunnel/requests/" in request.url.path:
            return httpx.Response(500, text="boom")
        return _completion_response()

    result = await _provider(handler).complete([ProviderMessage(role="user", content="hi")], MODEL)
    assert result.cost_rub == pytest.approx(_estimate())


async def test_complete_toggle_off_and_non_aitunnel_keep_estimate() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _completion_response()

    off = await _provider(handler, exact=False).complete(
        [ProviderMessage(role="user", content="hi")], MODEL
    )
    assert off.cost_rub == pytest.approx(_estimate())

    other = await _provider(handler, base_url="https://api.other.test/v1").complete(
        [ProviderMessage(role="user", content="hi")], MODEL
    )
    assert other.cost_rub == pytest.approx(_estimate())


# --- integration: provider exact cost flows into Message.cost_rub -------------


async def test_stream_reply_writes_exact_cost_into_message(app, owner: dict) -> None:
    from app.services.chat import PreparedChat, stream_reply

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conv = Conversation(user_id=user.id, model=MODEL, title="Exact")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        conv_row = conv

    exact_cost = 9.87

    def handler(request: httpx.Request) -> httpx.Response:
        if "/aitunnel/requests/" in request.url.path:
            return httpx.Response(200, json={"id": "chat-integ", "cost_rub": exact_cost})
        return httpx.Response(
            200,
            content=_sse(
                {
                    "id": "chat-integ",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {"content": "hi"}}],
                },
                {
                    "id": "chat-integ",
                    "model": MODEL,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            ),
        )

    provider = _provider(handler)
    prepared = PreparedChat(
        conversation_id=str(conv_row.id),
        user_message_id="00000000-0000-0000-0000-000000000000",
        model=MODEL,
        title="Exact",
        context=[],
    )
    async with app.state.db.session_factory() as session:
        events = [
            e
            async for e in stream_reply(
                session, provider, conv_row, prepared, settings=app.state.settings
            )
        ]
        done = next(e for e in events if e.kind == "done")
        assert done.data["usage"]["cost_rub"] == pytest.approx(exact_cost)

        from sqlalchemy import select

        from app.models.chat import Message

        row = (
            (await session.execute(select(Message).where(Message.conversation_id == conv_row.id)))
            .scalars()
            .first()
        )
    assert row is not None
    assert row.role == "assistant"
    assert float(row.cost_rub) == pytest.approx(exact_cost)


# --- image generation ---------------------------------------------------------


async def test_image_client_captures_request_id_header() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"x-request-id": "img-abc"},
            json={"data": [{"b64_json": _b64(_PNG)}]},
        )

    client = ImageClient(
        api_key="k",
        base_url=AITUNNEL_BASE,
        timeout_seconds=30,
        transport=httpx.MockTransport(handler),
    )
    result = await client.generate("img-x", "a cat")
    assert result.request_id == "img-abc"


async def test_generate_image_records_exact_cost(app, owner: dict, monkeypatch) -> None:
    from sqlalchemy import select

    import app.services.ai.images as images_mod
    from app.models.image_usage import ImageUsage

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        return GeneratedImage(
            data=_PNG, mime="image/png", ext="png", model=model, request_id="img-abc"
        )

    async def fake_cost(base_url, api_key, request_id, **kwargs):
        assert request_id == "img-abc"
        return 2.5

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    monkeypatch.setattr(images_mod, "fetch_aitunnel_request_cost_rub", fake_cost)
    app.state.settings.default_image_model = "img-x"
    app.state.settings.ai_base_url = AITUNNEL_BASE

    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        conv = Conversation(user_id=user_id, title="Chat", model="test-model")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        await images_mod.generate_image_for_conversation(
            session, app.state.settings, conv, prompt="cat"
        )

    async with app.state.db.session_factory() as session:
        row = (
            (await session.execute(select(ImageUsage).where(ImageUsage.user_id == user_id)))
            .scalars()
            .first()
        )
    assert row is not None
    assert float(row.cost_rub) == pytest.approx(2.5)  # exact, overriding estimate


async def _record_usage_row(app, owner, *, exact_cost_rub, platform_provider) -> float:
    """Meter one image directly and return the recorded cost_rub (no HTTP flow)."""
    from types import SimpleNamespace

    from sqlalchemy import select

    import app.services.ai.images as images_mod
    from app.models.image_usage import ImageUsage

    async with app.state.db.session_factory() as session:
        conv = Conversation(
            user_id=uuid.UUID(owner["user"]["id"]), title="Chat", model="test-model"
        )
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        provider = SimpleNamespace(kind="aitunnel") if platform_provider else None
        await images_mod._record_image_usage(
            session,
            app.state.settings,
            None,
            conv,
            "img-x",
            platform_provider=provider,
            exact_cost_rub=exact_cost_rub,
        )
    async with app.state.db.session_factory() as session:
        row = await session.scalar(select(ImageUsage))
    assert row is not None
    return float(row.cost_rub)


async def test_record_image_exact_platform_key_applies_markup(app, owner) -> None:
    """BUG-025: exact cost on a platform key is charged at cost x markup."""
    app.state.settings.price_markup = 1.2
    try:
        recorded = await _record_usage_row(app, owner, exact_cost_rub=2.5, platform_provider=True)
    finally:
        app.state.settings.price_markup = 1.0
    assert recorded == pytest.approx(round(2.5 * 1.2, 6))


async def test_record_image_exact_byok_keeps_actual_cost(app, owner) -> None:
    """BUG-025: a BYOK/user profile keeps the provider's actual cost (no markup)."""
    recorded = await _record_usage_row(app, owner, exact_cost_rub=2.5, platform_provider=False)
    assert recorded == pytest.approx(2.5)


async def test_generate_image_exact_cost_failure_falls_back(app, owner: dict, monkeypatch) -> None:
    from sqlalchemy import select

    import app.services.ai.images as images_mod
    from app.models.image_usage import ImageUsage

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        return GeneratedImage(
            data=_PNG, mime="image/png", ext="png", model=model, request_id="img-abc"
        )

    async def fake_cost(base_url, api_key, request_id, **kwargs):
        return None  # lookup failed

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    monkeypatch.setattr(images_mod, "fetch_aitunnel_request_cost_rub", fake_cost)
    app.state.settings.default_image_model = "img-x"
    app.state.settings.ai_base_url = AITUNNEL_BASE

    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        conv = Conversation(user_id=user_id, title="Chat", model="test-model")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        await images_mod.generate_image_for_conversation(
            session, app.state.settings, conv, prompt="cat"
        )

    async with app.state.db.session_factory() as session:
        row = (
            (await session.execute(select(ImageUsage).where(ImageUsage.user_id == user_id)))
            .scalars()
            .first()
        )
    assert row is not None
    # Fallback estimate: unknown image price -> 0 (the failure must not raise).
    assert float(row.cost_rub) == pytest.approx(0.0)


async def test_generate_image_exact_cost_toggle_off_skips_lookup(
    app, owner: dict, monkeypatch
) -> None:
    from sqlalchemy import select

    import app.services.ai.images as images_mod
    from app.models.image_usage import ImageUsage

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        return GeneratedImage(
            data=_PNG, mime="image/png", ext="png", model=model, request_id="img-abc"
        )

    calls = {"n": 0}

    async def fake_cost(base_url, api_key, request_id, **kwargs):
        calls["n"] += 1
        return 2.5

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    monkeypatch.setattr(images_mod, "fetch_aitunnel_request_cost_rub", fake_cost)
    app.state.settings.exact_provider_cost = False
    app.state.settings.default_image_model = "img-x"
    app.state.settings.ai_base_url = AITUNNEL_BASE

    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        conv = Conversation(user_id=user_id, title="Chat", model="test-model")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        await images_mod.generate_image_for_conversation(
            session, app.state.settings, conv, prompt="cat"
        )
        app.state.settings.exact_provider_cost = True

    assert calls["n"] == 0  # lookup disabled
    async with app.state.db.session_factory() as session:
        row = (
            (await session.execute(select(ImageUsage).where(ImageUsage.user_id == user_id)))
            .scalars()
            .first()
        )
    assert row is not None
    assert float(row.cost_rub) == pytest.approx(0.0)  # estimate fallback


_PNG = b"\x89PNG\r\n\x1a\nfake-image-bytes"


def _b64(data: bytes) -> str:
    import base64

    return base64.b64encode(data).decode()
