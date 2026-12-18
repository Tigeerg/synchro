"""Complexity-based model routing (11a): rules, fallbacks and transparency."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation, Message, MessageRole
from app.models.user import User
from app.schemas.chat import ChatRequest
from app.services.ai.base import ProviderChunk, ProviderMessage, ProviderResult, ToolSpec
from app.services.attachments import attach_file, get_or_create_attachments_project
from app.services.chat import prepare_chat, stream_reply
from app.services.file_versions import _BytesStream
from app.services.routing import RouteDecision, choose_model, classify_task, route_model
from app.services.workspace import create_file


def _settings(**overrides) -> Settings:
    base = {
        "environment": "test",
        "ai_provider": "mock",
        "default_model": "test-model",
        "available_models": "test-model,test-model-2",
    }
    base.update(overrides)
    return Settings(**base)


def _conversation(**overrides):
    data = {
        "research_mode": False,
        "plan_mode": False,
        "model": "current-model",
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def test_classify_task_rules_and_priority() -> None:
    settings = _settings(routing_long_chars=100)
    plain = _conversation()

    assert classify_task(plain, "короткий вопрос", has_attachments=False, settings=settings) == (
        "cheap",
        "default_cheap",
    )
    assert classify_task(
        _conversation(research_mode=True),
        "x" * 200,
        has_attachments=True,
        settings=settings,
    ) == ("strong", "research_mode")
    assert classify_task(
        _conversation(plan_mode=True),
        "x" * 200,
        has_attachments=True,
        settings=settings,
    ) == ("strong", "plan_mode")
    assert classify_task(plain, "x" * 101, has_attachments=True, settings=settings) == (
        "strong",
        "long_message",
    )
    # Boundary: exactly routing_long_chars is not "long".
    assert classify_task(plain, "x" * 100, has_attachments=False, settings=settings) == (
        "cheap",
        "default_cheap",
    )
    assert classify_task(plain, "короткий", has_attachments=True, settings=settings) == (
        "strong",
        "has_attachments",
    )
    for code in (
        "```python\nprint(1)\n```",
        "исправь `def compute():\n    return 1`",
        "вот запрос `SELECT * FROM users`",
        'payload = {"a": 1}',
    ):
        assert classify_task(plain, code, has_attachments=False, settings=settings) == (
            "strong",
            "code_block",
        ), code
    # Priority: research > plan > long > attachments > code > default.
    assert classify_task(
        _conversation(research_mode=True, plan_mode=True),
        "x" * 200,
        has_attachments=True,
        settings=settings,
    ) == ("strong", "research_mode")
    assert classify_task(
        _conversation(plan_mode=True),
        "x" * 200,
        has_attachments=True,
        settings=settings,
    ) == ("strong", "plan_mode")
    assert classify_task(plain, "x" * 200, has_attachments=True, settings=settings) == (
        "strong",
        "long_message",
    )
    assert classify_task(plain, '{"a": 1}', has_attachments=True, settings=settings) == (
        "strong",
        "has_attachments",
    )
    assert classify_task(plain, '{"a": 1}', has_attachments=False, settings=settings) == (
        "strong",
        "code_block",
    )


def test_route_model_disabled_or_explicit_model_returns_none() -> None:
    conversation = _conversation()
    assert (
        route_model(
            "auto",
            ["cheap", "strong"],
            "strong",
            conversation,
            "коротко",
            False,
            _settings(auto_routing=False),
        )
        is None
    )
    assert (
        route_model(
            "explicit-model",
            ["explicit-model", "strong"],
            "strong",
            conversation,
            "коротко",
            False,
            _settings(
                auto_routing=True,
                routing_cheap_model="cheap",
                routing_strong_model="strong",
            ),
        )
        is None
    )


def test_route_model_selects_class_and_models_with_fallbacks() -> None:
    settings = _settings(
        auto_routing=True,
        routing_cheap_model="cheap",
        routing_strong_model="strong",
        routing_long_chars=100,
    )
    short = route_model(
        "auto",
        ["cheap", "strong"],
        "strong",
        _conversation(),
        "короткий вопрос",
        False,
        settings,
    )
    assert short == RouteDecision(
        model="cheap",
        task_class="cheap",
        reason="default_cheap",
        fallback_model="strong",
    )

    for conversation, content, has_attachments, reason in (
        (_conversation(research_mode=True), "short", False, "research_mode"),
        (_conversation(plan_mode=True), "short", False, "plan_mode"),
        (_conversation(), "x" * 151, False, "long_message"),
        (_conversation(), "short", True, "has_attachments"),
        (_conversation(), "```code```", False, "code_block"),
    ):
        decision = route_model(
            "auto",
            ["cheap", "strong"],
            "strong",
            conversation,
            content,
            has_attachments,
            settings,
        )
        assert decision == RouteDecision(model="strong", task_class="strong", reason=reason)

    # Alias has the same behaviour.
    assert (
        choose_model(
            "auto",
            ["cheap", "strong"],
            "strong",
            _conversation(),
            "короткий вопрос",
            False,
            settings,
        )
        == short
    )

    # Empty strong setting falls back to default_model, then first allowed,
    # then the current conversation model.
    no_strong = _settings(
        auto_routing=True,
        routing_cheap_model="cheap",
        routing_strong_model="",
    )
    assert route_model(
        "auto",
        ["first", "cheap", "default"],
        "default",
        _conversation(plan_mode=True),
        "short",
        False,
        no_strong,
    ) == RouteDecision(model="default", task_class="strong", reason="plan_mode")
    assert route_model(
        "auto",
        ["first", "cheap"],
        None,
        _conversation(plan_mode=True),
        "short",
        False,
        no_strong,
    ) == RouteDecision(model="first", task_class="strong", reason="plan_mode")
    assert route_model(
        "auto",
        ["first", "current-model"],
        None,
        _conversation(model="current-model", plan_mode=True),
        "short",
        False,
        no_strong,
    ) == RouteDecision(model="first", task_class="strong", reason="plan_mode")
    assert route_model(
        "auto",
        None,
        None,
        _conversation(model="current-model", plan_mode=True),
        "short",
        False,
        no_strong,
    ) == RouteDecision(model="current-model", task_class="strong", reason="plan_mode")

    # A strong setting outside allowed_models is skipped; cheap likewise falls
    # back to strong rather than leaving the allowed set.
    restricted = route_model(
        "auto",
        ["cheap-allowed", "default-allowed"],
        "default-allowed",
        _conversation(plan_mode=True),
        "short",
        False,
        settings,
    )
    assert restricted == RouteDecision(
        model="default-allowed", task_class="strong", reason="plan_mode"
    )
    cheap_restricted = route_model(
        "auto",
        ["strong-the-only"],
        "strong-the-only",
        _conversation(),
        "short",
        False,
        settings,
    )
    assert cheap_restricted is not None
    assert cheap_restricted.model == "strong-the-only"
    assert cheap_restricted.task_class == "cheap"
    assert cheap_restricted.reason == "default_cheap"
    assert cheap_restricted.fallback_model == "strong-the-only"

    # allowed_models=None allows configured settings.
    unrestricted = route_model(
        "auto",
        None,
        None,
        _conversation(),
        "short",
        False,
        settings,
    )
    assert unrestricted == RouteDecision(
        model="cheap",
        task_class="cheap",
        reason="default_cheap",
        fallback_model="strong",
    )


def test_route_model_never_returns_auto_as_concrete_model() -> None:
    settings = _settings(
        auto_routing=True,
        routing_cheap_model="auto",
        routing_strong_model="auto",
    )
    decision = route_model(
        "auto",
        ["auto", "strong"],
        "auto",
        _conversation(model="auto"),
        "short",
        False,
        settings,
    )
    assert decision == RouteDecision(
        model="strong",
        task_class="cheap",
        reason="default_cheap",
        fallback_model="strong",
    )
    assert (
        route_model(
            "auto",
            ["auto"],
            "auto",
            _conversation(model="auto"),
            "short",
            False,
            settings,
        )
        is None
    )


def test_route_model_never_returns_model_outside_allowed() -> None:
    settings = _settings(
        auto_routing=True,
        routing_cheap_model="not-allowed-cheap",
        routing_strong_model="not-allowed-strong",
    )
    decision = route_model(
        "auto",
        ["allowed-1", "allowed-2"],
        None,
        _conversation(),
        "short",
        False,
        settings,
    )
    assert decision is not None
    assert decision.model in {"allowed-1", "allowed-2"}
    assert decision.model == "allowed-1"
    assert decision.fallback_model == "allowed-1"


async def _create_conversation(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


class _EchoAliasProvider:
    name = "echo-alias"

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:
        # Simulate a provider echoing the requested alias "auto" back.
        yield ProviderChunk(text="ok", model="auto")
        yield ProviderChunk(input_tokens=2, output_tokens=1, model="auto")

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        return ProviderResult(text="ok", input_tokens=1, output_tokens=1, cost_rub=0.0, model=model)


async def test_prepare_chat_routes_with_attachment_ids_and_existing_attachments(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    created = await _create_conversation(client, owner["headers"])
    settings = app.state.settings
    previous = (
        settings.auto_routing,
        settings.routing_cheap_model,
        settings.routing_strong_model,
        settings.routing_long_chars,
    )
    settings.auto_routing = True
    settings.routing_cheap_model = "cheap-model"
    settings.routing_strong_model = "strong-model"
    settings.routing_long_chars = 1500
    try:
        async with app.state.db.session_factory() as session:
            conversation = await session.get(Conversation, uuid.UUID(created["id"]))
            assert conversation is not None
            conversation.model = "auto"
            await session.commit()
            short = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="короткий вопрос", model="auto"),
                allowed_models=["cheap-model", "strong-model"],
                default_model="strong-model",
            )
            assert short.model == "cheap-model"
            assert short.routing_class == "cheap"
            assert short.routing_reason == "default_cheap"
            assert short.routing_fallback_model == "strong-model"
            assert conversation.model == "auto"
            await session.refresh(conversation)
            assert conversation.model == "auto"

            by_ids = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="короткий вопрос", model="auto"),
                allowed_models=["cheap-model", "strong-model"],
                default_model="strong-model",
                attachment_ids=(uuid.uuid4(),),
            )
            assert by_ids.model == "strong-model"
            assert by_ids.routing_class == "strong"
            assert by_ids.routing_reason == "has_attachments"
            assert by_ids.routing_fallback_model is None
            await session.refresh(conversation)
            assert conversation.model == "auto"

        # Existing free chat attachment (ConversationAttachment.message_id NULL)
        # also classifies the turn as strong.
        async with app.state.db.session_factory() as session:
            user = await session.get(User, uuid.UUID(owner["user"]["id"]))
            conversation = await session.get(Conversation, uuid.UUID(created["id"]))
            assert user is not None and conversation is not None
            hidden = await get_or_create_attachments_project(session, settings, user)
            file_row = await create_file(
                session,
                user,
                hidden,
                settings,
                _BytesStream(b"attachment bytes"),
                "note.txt",
                "text/plain",
                f"chat-{conversation.id}",
            )
            await attach_file(session, user, conversation, file_row.id, settings)
            has_attachment = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="короткий вопрос", model="auto"),
                allowed_models=["cheap-model", "strong-model"],
                default_model="strong-model",
            )
            assert has_attachment.model == "strong-model"
            assert has_attachment.routing_class == "strong"
            assert has_attachment.routing_reason == "has_attachments"
            # Once bound to a previous message the attachment belongs to past
            # history and no longer forces the strong model for a new short turn.
            attachment_row = await session.scalar(
                select(ConversationAttachment).where(
                    ConversationAttachment.conversation_id == conversation.id,
                    ConversationAttachment.file_id == file_row.id,
                )
            )
            assert attachment_row is not None
            attachment_row.message_id = uuid.UUID(short.user_message_id)
            await session.commit()
            bound_attachment = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="короткий вопрос", model="auto"),
                allowed_models=["cheap-model", "strong-model"],
                default_model="strong-model",
            )
            assert bound_attachment.model == "cheap-model"
            assert bound_attachment.routing_reason == "default_cheap"
    finally:
        (
            settings.auto_routing,
            settings.routing_cheap_model,
            settings.routing_strong_model,
            settings.routing_long_chars,
        ) = previous


async def test_prepare_chat_logs_routing_and_keeps_off_behaviour(
    app, client: httpx.AsyncClient, owner: dict, caplog: pytest.LogCaptureFixture
) -> None:
    created = await _create_conversation(client, owner["headers"])
    settings = app.state.settings
    previous = (
        settings.auto_routing,
        settings.routing_cheap_model,
        settings.routing_strong_model,
    )
    settings.auto_routing = True
    settings.routing_cheap_model = "cheap-model"
    settings.routing_strong_model = "strong-model"
    try:
        async with app.state.db.session_factory() as session:
            conversation = await session.get(Conversation, uuid.UUID(created["id"]))
            assert conversation is not None
            conversation.model = "auto"
            await session.commit()
            with caplog.at_level(logging.INFO, logger="app.services.chat"):
                routed = await prepare_chat(
                    session,
                    settings,
                    conversation,
                    ChatRequest(content="секретный короткий вопрос", model="auto"),
                    allowed_models=["cheap-model", "strong-model"],
                    default_model="strong-model",
                )
            assert routed.model == "cheap-model"
            await session.refresh(conversation)
            assert conversation.model == "auto"
            records = [r for r in caplog.records if r.getMessage() == "model_routing"]
            assert records
            record = records[-1]
            assert record.conversation_id == str(conversation.id)
            assert record.model == "cheap-model"
            assert record.task_class == "cheap"
            assert record.reason == "default_cheap"
            assert "секретный" not in str(record.__dict__)

            explicit = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="короткий вопрос", model="strong-model"),
                allowed_models=["cheap-model", "strong-model"],
                default_model="strong-model",
            )
            assert explicit.model == "strong-model"
            assert explicit.routing_class is None
            assert explicit.routing_reason is None
            assert explicit.routing_fallback_model is None

        settings.auto_routing = False
        async with app.state.db.session_factory() as session:
            conversation = await session.get(Conversation, uuid.UUID(created["id"]))
            assert conversation is not None
            unrouted = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="короткий вопрос", model="auto"),
                allowed_models=["auto"],
                default_model="auto",
            )
            assert unrouted.model == "auto"
            assert unrouted.routing_class is None
            assert unrouted.routing_reason is None
            assert unrouted.routing_fallback_model is None
    finally:
        (
            settings.auto_routing,
            settings.routing_cheap_model,
            settings.routing_strong_model,
        ) = previous


async def test_assistant_message_stores_routed_model_not_auto(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    created = await _create_conversation(client, owner["headers"])
    settings = app.state.settings
    previous = (
        settings.auto_routing,
        settings.routing_cheap_model,
        settings.routing_strong_model,
    )
    settings.auto_routing = True
    settings.routing_cheap_model = "cheap-model"
    settings.routing_strong_model = "strong-model"
    try:
        async with app.state.db.session_factory() as session:
            conversation = await session.get(Conversation, uuid.UUID(created["id"]))
            user = await session.get(User, uuid.UUID(owner["user"]["id"]))
            assert conversation is not None and user is not None
            conversation.model = "auto"
            await session.commit()
            prepared = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="короткий вопрос", model="auto"),
                allowed_models=["cheap-model", "strong-model"],
                default_model="strong-model",
            )
            assert prepared.model == "cheap-model"
            await session.refresh(conversation)
            assert conversation.model == "auto"
            events = [
                event
                async for event in stream_reply(
                    session,
                    _EchoAliasProvider(),
                    conversation,
                    prepared,
                    user=user,
                    settings=settings,
                )
            ]
            assert events[-1].kind == "done"
            assert events[-1].data["model"] == "cheap-model"
            assistant = await session.scalar(
                select(Message)
                .where(
                    Message.conversation_id == conversation.id,
                    Message.role == MessageRole.assistant,
                )
                .order_by(Message.sequence.desc())
                .limit(1)
            )
            assert assistant is not None
            assert assistant.model == "cheap-model"
            await session.refresh(conversation)
            assert conversation.model == "auto"
    finally:
        (
            settings.auto_routing,
            settings.routing_cheap_model,
            settings.routing_strong_model,
        ) = previous


def test_routing_long_chars_setting_validation() -> None:
    assert Settings(environment="test").routing_long_chars == 1500
    with pytest.raises(ValueError):
        Settings(environment="test", routing_long_chars=99)
