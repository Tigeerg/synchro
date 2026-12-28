from __future__ import annotations

import asyncio
import uuid

import httpx
import pytest

from app.core.config import Settings
from app.models.chat import CONVERSATION_MODE_FLOW, CONVERSATION_MODE_STANDARD, Conversation
from app.schemas.chat import ChatRequest
from app.services.ai.base import ProviderResult
from app.services.ai.mock import MockProvider
from app.services.chat import (
    _title_from,
    _title_generation_model,
    generate_title_from_message,
    prepare_chat,
)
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


async def test_generate_title_reports_usage_via_on_meter() -> None:
    """BUG-025: the title LLM call reports tokens/cost to ``on_meter``."""
    from dataclasses import replace

    settings = _settings()
    metered: list[tuple[int, int, float]] = []

    class MeterProvider(StubProvider):
        async def complete(self, messages, model, tools=()):
            result = await super().complete(messages, model, tools=tools)
            return replace(result, input_tokens=15, output_tokens=5, cost_rub=0.03)

    title = await generate_title_from_message(
        "Спланируй проект",
        settings,
        provider=MeterProvider("Новый заголовок"),
        model="test-model",
        on_meter=lambda i, o, c: metered.append((i, o, c)),
    )
    assert title == "Новый заголовок"
    assert metered == [(15, 5, pytest.approx(0.03))]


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


async def test_generate_title_uses_mock_provider_reply() -> None:
    settings = _settings()
    content = "mock message"
    title = await generate_title_from_message(content, settings, provider=MockProvider())
    # The mock provider is no longer special-cased: its reply is used like any
    # other provider's, so the fallback is NOT taken for a working mock reply.
    assert title != _title_from(content)
    assert title


async def test_generate_title_no_provider_falls_back() -> None:
    settings = _settings()
    content = "no provider message"
    title = await generate_title_from_message(content, settings, provider=None)
    assert title == _title_from(content)


class RecordingProvider(StubProvider):
    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self.seen_models: list[str] = []

    async def complete(self, messages, model, tools=()) -> ProviderResult:
        self.seen_models.append(model)
        return await super().complete(messages, model, tools)


def _settings_with_default(model: str, available: str) -> Settings:
    return Settings(
        environment="test",
        ai_provider="mock",
        default_model=model,
        available_models=available,
    )


async def test_generate_title_weak_greeting_falls_back_to_new_chat() -> None:
    settings = _settings()
    provider = StubProvider("Привет")
    title = await generate_title_from_message("Привет", settings, provider=provider)
    assert title == "Новый чат"


async def test_generate_title_strips_leading_greeting() -> None:
    settings = _settings()
    provider = StubProvider("Привет, составь план проекта")
    title = await generate_title_from_message("составь план", settings, provider=provider)
    assert title == "Составь план проекта"


async def test_fallback_strips_leading_greeting() -> None:
    content = (
        "Привет, ты можешь присвоить себе пресет бухгалтерия и далее ещё много "
        "длинных слов которые перевалят за лимит символов заголовка"
    )
    assert not _title_from(content).startswith("Привет,")


async def test_title_from_truncates_at_word_boundary() -> None:
    content = (
        "one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen"
    )
    result = _title_from(content)
    assert result.endswith("...")
    core = result[:-3].rstrip()
    assert core
    last_word = core.split()[-1]
    assert f"{last_word} " in f"{content} "


async def test_title_from_short_content_kept_whole() -> None:
    assert _title_from("Задачи на неделю") == "Задачи на неделю"


async def test_title_from_empty_becomes_new_chat() -> None:
    assert _title_from("Привет") == "Новый чат"
    assert _title_from("Hello!") == "Новый чат"


async def test_title_generation_model_prefers_default_when_allowed() -> None:
    settings = _settings_with_default(model="strong", available="test-model,strong")
    assert _title_generation_model(settings, "test-model", ["test-model", "strong"]) == "strong"


async def test_title_generation_model_falls_back_to_conversation_model() -> None:
    settings = _settings_with_default(model="strong", available="test-model,strong")
    assert _title_generation_model(settings, "test-model", ["test-model"]) == "test-model"


async def test_title_generation_model_global_allows_default() -> None:
    settings = _settings_with_default(model="strong", available="test-model,strong")
    assert _title_generation_model(settings, "test-model", None) == "strong"


async def test_title_generation_model_prefers_gpt_oss() -> None:
    settings = _settings()
    assert (
        _title_generation_model(
            settings, "llama-3.2-1b-instruct", ["gpt-oss-20b", "llama-3.2-1b-instruct"]
        )
        == "gpt-oss-20b"
    )


async def test_title_generation_model_falls_to_mistral_nemo() -> None:
    settings = _settings()
    assert (
        _title_generation_model(
            settings, "llama-3.2-1b-instruct", ["mistral-nemo", "llama-3.2-1b-instruct"]
        )
        == "mistral-nemo"
    )


async def test_title_generation_model_falls_to_qwen() -> None:
    settings = _settings()
    assert (
        _title_generation_model(
            settings, "llama-3.2-1b-instruct", ["qwen3.7-flash", "llama-3.2-1b-instruct"]
        )
        == "qwen3.7-flash"
    )


async def test_title_generation_model_no_preferred_uses_chat_model() -> None:
    settings = _settings()
    assert (
        _title_generation_model(settings, "llama-3.2-1b-instruct", ["llama-3.2-1b-instruct"])
        == "llama-3.2-1b-instruct"
    )


async def test_title_generation_model_global_uses_preferred() -> None:
    settings = _settings_with_default(
        model="gemini-default", available="gpt-oss-20b,gemini-default"
    )
    assert _title_generation_model(settings, "gemini-default", None) == "gpt-oss-20b"


async def test_title_generation_model_honours_custom_title_model() -> None:
    settings = Settings(
        environment="test",
        ai_provider="mock",
        default_model="gemini-default",
        available_models="my-titler,gemini-default",
        title_model="my-titler",
    )
    # gpt-oss/mistral/qwen are absent, so the configured title_model is next.
    assert (
        _title_generation_model(settings, "gemini-default", ["my-titler", "gemini-default"])
        == "my-titler"
    )


async def test_generate_title_uses_passed_model() -> None:
    settings = _settings()
    provider = RecordingProvider("Осмысленный заголовок")
    await generate_title_from_message(
        "some content", settings, provider=provider, model="chat-model"
    )
    assert provider.seen_models == ["chat-model"]


async def test_generate_title_uses_default_model_when_model_omitted() -> None:
    settings = _settings()
    provider = RecordingProvider("Осмысленный заголовок")
    await generate_title_from_message("some content", settings, provider=provider)
    assert provider.seen_models == [settings.default_model]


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


async def test_http_stream_refines_title_with_mock_provider(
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
    # The mock provider is no longer special-cased: the background LLM title
    # refinement calls it like any provider, so the on-disk title becomes the
    # mock reply (not the plain message-prefix fallback).
    refreshed = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert refreshed.json()["title"].startswith("Демо-режим")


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


async def test_title_refinement_survives_chat_deleted_during_provider_call(
    app, owner: dict
) -> None:
    from sqlalchemy import select

    from app.models.llm_aux_usage import LLMAuxUsage
    from app.models.user import User

    user = uuid.UUID(owner["user"]["id"])
    conversation = await _new_conversation(app, user)
    async with app.state.db.session_factory() as session:
        await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="Удалить чат во время генерации заголовка"),
        )

    class DeletingTitleProvider:
        name = "deleting-title"

        async def complete(self, messages, model, tools=()) -> ProviderResult:
            async with app.state.db.session_factory() as other:
                row = await other.get(Conversation, conversation.id)
                if row is not None:
                    await other.delete(row)
                    await other.commit()
            return ProviderResult(
                text="Новый заголовок",
                input_tokens=10,
                output_tokens=2,
                cost_rub=0.01,
                model=model,
            )

    await refine_title_after_first_reply(
        app.state.db,
        app.state.settings,
        conversation.id,
        provider=DeletingTitleProvider(),
    )

    async with app.state.db.session_factory() as session:
        assert await session.get(Conversation, conversation.id) is None
        usage_rows = (
            await session.scalars(select(LLMAuxUsage).where(LLMAuxUsage.kind == "title"))
        ).all()
        assert any(
            row.user_id == user
            and row.conversation_id is None
            and row.input_tokens == 10
            and row.output_tokens == 2
            for row in usage_rows
        )
        fresh_user = await session.get(User, user)
        assert fresh_user is not None
        assert fresh_user.total_input_tokens >= 10
