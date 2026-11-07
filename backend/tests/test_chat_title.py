from __future__ import annotations

import asyncio
import uuid

import httpx

from app.core.config import Settings
from app.models.chat import CONVERSATION_MODE_FLOW, CONVERSATION_MODE_STANDARD, Conversation
from app.schemas.chat import ChatRequest
from app.services.ai.base import ProviderResult
from app.services.ai.mock import MockProvider
from app.services.chat import _title_from, generate_title_from_message, prepare_chat
from app.services.flow import refine_title_after_first_reply


def _settings() -> Settings:
    return Settings(
        environment="test",
        ai_provider="mock",
        default_model="test-model",
        available_models="test-model",
    )


class StubProvider:
    name = "stub"

    def __init__(self, text: str) -> None:
        self._text = text

    async def complete(self, messages, model, tools=()) -> ProviderResult:
        return ProviderResult(
            text=self._text,
            input_tokens=0,
            output_tokens=0,
            cost_rub=0.0,
            model=model,
        )

    async def stream(self, messages, model, tools=()):
        raise NotImplementedError


# --- generate_title_from_message unit tests ---------------------------------


async def test_generate_title_returns_cleaned_title() -> None:
    settings = _settings()
    provider = StubProvider('"Планирование проекта на выходные"')
    title = await generate_title_from_message(
        "Спланируй проект", settings, provider=provider, model="test-model"
    )
    assert title == "Планирование проекта на выходные"


async def test_generate_title_truncates_to_limit_and_strips_quotes() -> None:
    settings = _settings()
    provider = StubProvider("«" + "a" * 300 + "»")
    title = await generate_title_from_message("x", settings, provider=provider, model="test-model")
    assert len(title) == 60
    assert not title.startswith("«")
    assert not title.endswith("»")


async def test_generate_title_empty_result_falls_back() -> None:
    settings = _settings()
    provider = StubProvider("   ...")
    content = "Привет, как дела?"
    title = await generate_title_from_message(content, settings, provider=provider)
    assert title == _title_from(content)


async def test_generate_title_exception_falls_back() -> None:
    settings = _settings()
    content = "some message"

    class BoomProvider(StubProvider):
        async def complete(self, messages, model, tools=()):
            raise RuntimeError("boom")

    title = await generate_title_from_message(content, settings, provider=BoomProvider(""))
    assert title == _title_from(content)


async def test_generate_title_timeout_falls_back() -> None:
    settings = _settings()
    content = "timed out message"

    async def slow(text: str) -> str:
        await asyncio.sleep(0.2)
        return "slow title"

    title = await generate_title_from_message(
        content, settings, title_fn=slow, timeout_seconds=0.05
    )
    assert title == _title_from(content)


async def test_generate_title_mock_provider_falls_back() -> None:
    settings = _settings()
    content = "mock message"
    title = await generate_title_from_message(content, settings, provider=MockProvider())
    assert title == _title_from(content)


async def test_generate_title_no_provider_falls_back() -> None:
    settings = _settings()
    content = "no provider message"
    title = await generate_title_from_message(content, settings, provider=None)
    assert title == _title_from(content)


# --- prepare_chat integration via the injected title_fn ---------------------


async def _new_conversation(
    app, user_id: uuid.UUID, *, title: str = "New chat", mode: str = CONVERSATION_MODE_STANDARD
) -> Conversation:
    conversation = Conversation(
        user_id=user_id,
        title=title,
        mode=mode,
        model="test-model",
        system_prompt=None,
    )
    async with app.state.db.session_factory() as session:
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
    return conversation


async def test_prepare_chat_sets_placeholder_title_immediately(app, owner: dict) -> None:
    """The first message names the chat instantly with the plain prefix, not LLM."""
    user = uuid.UUID(owner["user"]["id"])
    conversation = await _new_conversation(app, user)

    async def never_used(text: str) -> str:
        raise AssertionError("prepare_chat must not call the LLM title generator")

    async with app.state.db.session_factory() as session:
        await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="Hello there"),
            title_fn=never_used,
        )
        # The placeholder is set synchronously; the LLM refinement happens later.
        assert conversation.title == _title_from("Hello there")


async def test_prepare_chat_generation_error_falls_back_and_keeps_message(app, owner: dict) -> None:
    user = uuid.UUID(owner["user"]["id"])
    conversation = await _new_conversation(app, user)

    async def failing_title(text: str) -> str:
        raise RuntimeError("no title")

    async with app.state.db.session_factory() as session:
        await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="set a reminder for tomorrow"),
            title_fn=failing_title,
        )
        assert conversation.title == _title_from("set a reminder for tomorrow")


async def test_flow_conversation_never_gets_auto_title(app, owner: dict) -> None:
    user = uuid.UUID(owner["user"]["id"])
    conversation = await _new_conversation(app, user, title="Флоу")
    called = False

    async def title_fn(text: str) -> str:
        nonlocal called
        called = True
        return "Should not be used"

    async with app.state.db.session_factory() as session:
        await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="what time is it?"),
            title_fn=title_fn,
        )
    assert conversation.title == "Флоу"
    assert called is False


async def test_http_stream_uses_fallback_title_on_mock(
    client: httpx.AsyncClient, owner: dict
) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    conversation = created.json()
    assert conversation["title"] == "New chat"

    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "How do Docker containers work?"},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "Демо-режим" in response.text
    # The on-disk title equals the plain message-prefix fallback (mock provider).
    refreshed = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert refreshed.json()["title"] == "How do Docker containers work?"


# --- background title refinement (runs after the streamed reply) ------------


async def test_background_refines_title_after_first_reply(app, owner: dict) -> None:
    user = uuid.UUID(owner["user"]["id"])
    conversation = await _new_conversation(app, user)
    async with app.state.db.session_factory() as session:
        await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="Plan the weekend together"),
        )

    async def title_fn(text: str) -> str:
        return "План на выходные"

    await refine_title_after_first_reply(
        app.state.db, app.state.settings, conversation.id, title_fn=title_fn
    )
    async with app.state.db.session_factory() as session:
        fresh = await session.get(Conversation, conversation.id)
        assert fresh.title == "План на выходные"


async def test_background_title_error_is_silently_swallowed(app, owner: dict) -> None:
    user = uuid.UUID(owner["user"]["id"])
    conversation = await _new_conversation(app, user)
    content = "remember the birthday"
    async with app.state.db.session_factory() as session:
        await prepare_chat(session, app.state.settings, conversation, ChatRequest(content=content))

    async def failing_title(text: str) -> str:
        raise RuntimeError("boom")

    # Should not raise and must keep the placeholder title.
    await refine_title_after_first_reply(
        app.state.db, app.state.settings, conversation.id, title_fn=failing_title
    )
    async with app.state.db.session_factory() as session:
        fresh = await session.get(Conversation, conversation.id)
        assert fresh.title == _title_from(content)


async def test_background_title_skips_flow_chat(app, owner: dict) -> None:
    user = uuid.UUID(owner["user"]["id"])
    conversation = await _new_conversation(app, user, title="Флоу", mode=CONVERSATION_MODE_FLOW)

    async def should_not_run(text: str) -> str:
        raise AssertionError("flow chat must never get an auto-title")

    await refine_title_after_first_reply(
        app.state.db, app.state.settings, conversation.id, title_fn=should_not_run
    )
    assert conversation.title == "Флоу"


async def test_background_title_skips_user_renamed_chat(app, owner: dict) -> None:
    user = uuid.UUID(owner["user"]["id"])
    conversation = await _new_conversation(app, user, title="Ручное имя")
    async with app.state.db.session_factory() as session:
        await prepare_chat(
            session, app.state.settings, conversation, ChatRequest(content="some content")
        )

    async def should_not_run(text: str) -> str:
        raise AssertionError("user-renamed chat must not be overwritten")

    await refine_title_after_first_reply(
        app.state.db, app.state.settings, conversation.id, title_fn=should_not_run
    )
    assert conversation.title == "Ручное имя"
