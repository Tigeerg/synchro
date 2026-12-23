from __future__ import annotations

import uuid

import httpx

from app.core.config import Settings
from app.schemas.chat import ChatRequest
from app.services.chat import (
    DEFAULT_MAX_TOOL_ROUNDS,
    DEFAULT_RESEARCH_MAX_TOOL_ROUNDS,
    RESEARCH_CONTEXT_HEADER,
    effective_tool_rounds,
    prepare_chat,
)


async def create_plain_conversation(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _system_context(client, owner, app, conversation_id: str) -> list[str]:
    """Run prepare_chat for a conversation and return its system-context texts."""
    from app.models.chat import Conversation

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        prepared = await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="hello"),
            allowed_models=["test-model"],
            default_model="test-model",
        )
        return [m.content for m in prepared.context if m.role == "system"]


async def test_research_mode_toggles_and_persists_via_patch(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await create_plain_conversation(client, owner["headers"])
    # Defaults to off.
    assert conversation["research_mode"] is False

    updated = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"research_mode": True},
        headers=owner["headers"],
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["research_mode"] is True

    fetched = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["research_mode"] is True

    turned_off = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"research_mode": False},
        headers=owner["headers"],
    )
    assert turned_off.status_code == 200, turned_off.text
    assert turned_off.json()["research_mode"] is False


async def test_research_instruction_injected_into_context_when_enabled(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    conversation = await create_plain_conversation(client, owner["headers"])

    # Mode off: no research block added.
    off_system = await _system_context(client, owner, app, conversation["id"])
    assert not any(RESEARCH_CONTEXT_HEADER in text for text in off_system)

    updated = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"research_mode": True},
        headers=owner["headers"],
    )
    assert updated.status_code == 200, updated.text

    # Mode on: the research instruction is appended to the system context.
    on_system = await _system_context(client, owner, app, conversation["id"])
    research_blocks = [t for t in on_system if RESEARCH_CONTEXT_HEADER in t]
    assert research_blocks
    instruction = research_blocks[0]
    for marker in (
        "research",
        "web_search",
        "fetch_url",
        "offset/next_offset",
        "дату и автора",
        "расхождения",
        "не подтверждено",
        "ссылки",
        "отчёт",
        "краткий вывод",
        "разбор по подвопросам",
        "список источников",
        "URL",
        "на языке диалога",
    ):
        assert marker in instruction, marker


def test_effective_tool_rounds_selection() -> None:
    settings = Settings(environment="test")
    # Research chats get the higher research limit; normal chats the default.
    assert effective_tool_rounds(settings, False) == DEFAULT_MAX_TOOL_ROUNDS
    assert effective_tool_rounds(settings, False) == settings.max_tool_rounds
    assert effective_tool_rounds(settings, True) == DEFAULT_RESEARCH_MAX_TOOL_ROUNDS
    assert effective_tool_rounds(settings, True) == settings.research_max_tool_rounds
    assert DEFAULT_MAX_TOOL_ROUNDS == 200
    assert DEFAULT_RESEARCH_MAX_TOOL_ROUNDS == 250
    assert settings.max_tool_rounds == 200
    assert settings.research_max_tool_rounds == 250
    # Fallbacks when no Settings is supplied.
    assert effective_tool_rounds(None, False) == DEFAULT_MAX_TOOL_ROUNDS
    assert effective_tool_rounds(None, True) == DEFAULT_RESEARCH_MAX_TOOL_ROUNDS
