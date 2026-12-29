"""Server-side answer quality guardrails (stage 10a, 1.104.0)."""

from __future__ import annotations

import uuid

import httpx
import pytest

from app.core.config import Settings
from app.models.chat import Conversation, Message, MessageRole
from app.models.user import User
from app.schemas.chat import ChatRequest
from app.services.ai.base import ProviderMessage
from app.services.chat import (
    ANSWER_QUALITY_HEADER,
    ANSWER_QUALITY_INSTRUCTION,
    WEB_RESEARCH_HEADER,
    WEB_RESEARCH_HINT,
    _append_platform_hints,
    _platform_hints_text,
    _rebuild_chat_context,
    prepare_chat,
)


async def _create_conversation(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def _quality_blocks(messages: list[ProviderMessage]) -> list[str]:
    return [
        message.content
        for message in messages
        if message.role == "system" and ANSWER_QUALITY_HEADER in message.content
    ]


async def _prepared_system_context(app, conversation_id: str, settings=None) -> list[str]:
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        prepared = await prepare_chat(
            session,
            settings or app.state.settings,
            conversation,
            ChatRequest(content="короткий вопрос"),
            allowed_models=["test-model"],
            default_model="test-model",
        )
        return [m.content for m in prepared.context if m.role == "system"]


async def test_prepare_chat_adds_answer_quality_hint_once_by_default(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await _create_conversation(client, owner["headers"])
    system_context = await _prepared_system_context(app, conversation["id"])

    blocks = [text for text in system_context if ANSWER_QUALITY_HEADER in text]
    assert len(blocks) == 1
    assert blocks[0].startswith("Контекст текущего хода:")
    assert "Правила платформы:" in blocks[0]
    assert ANSWER_QUALITY_HEADER + "\n" + ANSWER_QUALITY_INSTRUCTION in blocks[0]
    assert ANSWER_QUALITY_INSTRUCTION in blocks[0]
    for marker in (
        "по существу",
        "не выдумывай",
        "структура",
        "язык пользователя",
        "для кода",
        "ограничения",
        "рассуждения",
        "обзорный",
        "дисклеймеров",
        "не создавай файлы",
    ):
        assert marker in ANSWER_QUALITY_INSTRUCTION.lower(), marker


async def test_answer_quality_hint_can_be_disabled(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await _create_conversation(client, owner["headers"])
    settings = Settings(
        environment="test",
        ai_provider="mock",
        default_model="test-model",
        available_models="test-model",
        answer_quality_hint=False,
    )
    system_context = await _prepared_system_context(app, conversation["id"], settings=settings)
    assert not [text for text in system_context if ANSWER_QUALITY_HEADER in text]
    assert not [text for text in system_context if ANSWER_QUALITY_INSTRUCTION in text]


async def test_rebuild_chat_context_restores_answer_quality_hint_once(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await _create_conversation(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        conversation_obj = await session.get(Conversation, uuid.UUID(conversation["id"]))
        assert conversation_obj is not None
        rebuilt = await _rebuild_chat_context(
            session,
            conversation_obj,
            app.state.settings,
        )
    blocks = _quality_blocks(rebuilt)
    assert len(blocks) == 1
    assert ANSWER_QUALITY_INSTRUCTION in blocks[0]


def test_web_research_hint_present_only_when_web_search_ready() -> None:
    ready = _platform_hints_text(
        Settings(
            environment="test",
            web_search_provider="searxng",
            searxng_url="http://searxng:8080",
        )
    )
    assert WEB_RESEARCH_HEADER in ready
    assert WEB_RESEARCH_HINT in ready
    disabled = _platform_hints_text(Settings(environment="test", web_search_enabled=False))
    assert WEB_RESEARCH_HEADER not in disabled


def test_append_platform_hints_enabled_without_settings_and_disabled_with_flag() -> None:
    context: list[ProviderMessage] = []
    _append_platform_hints(context)
    assert len(_quality_blocks(context)) == 1

    off_context: list[ProviderMessage] = []
    _append_platform_hints(
        off_context,
        Settings(environment="test", ai_provider="mock", answer_quality_hint=False),
    )
    assert _quality_blocks(off_context) == []


async def test_answer_quality_hint_present_once_in_branch(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    from app.services.branches import create_branch

    created = await _create_conversation(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(created["id"]))
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert conversation is not None and user is not None
        parent = Message(
            conversation_id=conversation.id,
            sequence=1,
            role=MessageRole.user,
            content="исходный вопрос",
        )
        session.add(parent)
        await session.commit()
        await session.refresh(parent)
        branch = await create_branch(session, user, conversation, parent.id)
        prepared = await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="вопрос в ветке"),
            allowed_models=["test-model"],
            default_model="test-model",
            branch=branch,
        )
    blocks = _quality_blocks(prepared.context)
    assert len(blocks) == 1
    assert ANSWER_QUALITY_INSTRUCTION in blocks[0]


@pytest.mark.parametrize("mode", ["plan", "research"])
async def test_answer_quality_hint_present_in_plan_and_research_modes(
    app, client: httpx.AsyncClient, owner: dict, mode: str
) -> None:
    created = await _create_conversation(client, owner["headers"])
    patch = {"plan_mode": True} if mode == "plan" else {"research_mode": True}
    updated = await client.patch(
        f"/api/v1/conversations/{created['id']}", json=patch, headers=owner["headers"]
    )
    assert updated.status_code == 200, updated.text
    system_context = await _prepared_system_context(app, created["id"])
    blocks = [text for text in system_context if ANSWER_QUALITY_HEADER in text]
    assert len(blocks) == 1
