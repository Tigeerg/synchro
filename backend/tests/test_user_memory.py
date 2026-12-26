"""Durable user/project memory: CRUD, context injection and auto-extraction."""

from __future__ import annotations

import json
import uuid

import httpx
from sqlalchemy import select

from app.models.chat import CONVERSATION_MODE_FLOW, Conversation, Message, MessageRole
from app.models.user import User
from app.models.user_memory import UserMemory
from app.services.ai.base import ProviderMessage, ProviderResult
from app.services.user_memory import (
    MEMORY_HEADER,
    build_memory_context,
    extract_memories_after_reply,
    looks_like_memory_candidate,
)
from tests.conftest import register_second_user


class MemoryProvider:
    name = "memory-fake"

    def __init__(self, memories: list[dict[str, str]]) -> None:
        self.text = json.dumps({"memories": memories}, ensure_ascii=False)
        self.calls: list[tuple[list[ProviderMessage], str]] = []

    async def stream(self, *args, **kwargs):  # pragma: no cover - not used
        raise AssertionError("stream is not used for memory extraction")

    async def complete(self, messages, model, tools=()) -> ProviderResult:
        self.calls.append((list(messages), model))
        return ProviderResult(
            text=self.text,
            input_tokens=10,
            output_tokens=5,
            cost_rub=0.05,
            model=model,
        )


async def _conversation_with_exchange(
    app, owner: dict, *, mode: str = "standard", project_id: str | None = None
) -> Conversation:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(
            user_id=user.id,
            project_id=uuid.UUID(project_id) if project_id else None,
            title="Memory chat",
            model="test-model",
            mode=mode,
        )
        session.add(conversation)
        await session.flush()
        session.add(
            Message(
                conversation_id=conversation.id,
                sequence=1,
                role=MessageRole.user,
                content="Я работаю на Python и предпочитаю краткие ответы.",
            )
        )
        session.add(
            Message(
                conversation_id=conversation.id,
                sequence=2,
                role=MessageRole.assistant,
                content="Понял, буду отвечать кратко и по делу.",
            )
        )
        await session.commit()
        await session.refresh(conversation)
        return conversation


async def test_memory_api_crud_scope_and_secret_rejection(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    created = await client.post(
        "/api/v1/memories",
        json={"content": "Пользователь предпочитает краткие ответы", "kind": "preference"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    item = created.json()
    assert item["kind"] == "preference"
    assert item["project_id"] is None

    duplicate = await client.post(
        "/api/v1/memories",
        json={"content": "  пользователь предпочитает   краткие ответы "},
        headers=headers,
    )
    assert duplicate.status_code == 422

    secret = await client.post(
        "/api/v1/memories",
        json={"content": "Мой пароль: super-secret-password-123"},
        headers=headers,
    )
    assert secret.status_code == 422
    assert "секрет" in secret.text.lower() or "парол" in secret.text.lower()

    listed = await client.get("/api/v1/memories", headers=headers)
    assert listed.status_code == 200
    assert [row["content"] for row in listed.json()["items"]] == [
        "Пользователь предпочитает краткие ответы"
    ]

    other = await register_second_user(client)
    foreign = await client.get("/api/v1/memories", headers=other["headers"])
    assert foreign.status_code == 200 and foreign.json()["items"] == []
    patch_foreign = await client.patch(
        f"/api/v1/memories/{item['id']}",
        json={"content": "чужое изменение"},
        headers=other["headers"],
    )
    assert patch_foreign.status_code == 404

    updated = await client.patch(
        f"/api/v1/memories/{item['id']}",
        json={"content": "Пользователь любит краткие ответы", "kind": "fact"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["content"] == "Пользователь любит краткие ответы"
    assert updated.json()["kind"] == "fact"

    deleted = await client.delete(f"/api/v1/memories/{item['id']}", headers=headers)
    assert deleted.status_code == 204
    assert (await client.get("/api/v1/memories", headers=headers)).json()["items"] == []


async def test_memory_context_includes_global_and_project_but_not_foreign(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    project = await client.post(
        "/api/v1/projects", json={"name": "Memory project"}, headers=headers
    )
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]
    other_project = await client.post(
        "/api/v1/projects", json={"name": "Other project"}, headers=headers
    )
    other_project_id = other_project.json()["id"]
    for payload in (
        {"content": "Глобальный факт о пользователе", "kind": "fact"},
        {"content": "Решение проекта A", "kind": "decision", "project_id": project_id},
        {
            "content": "Решение проекта B",
            "kind": "decision",
            "project_id": other_project_id,
        },
    ):
        response = await client.post("/api/v1/memories", json=payload, headers=headers)
        assert response.status_code == 201, response.text

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        global_context = await build_memory_context(session, user.id, None, app.state.settings)
        assert MEMORY_HEADER in global_context
        assert "Глобальный факт" in global_context
        assert "Решение проекта A" not in global_context
        project_context = await build_memory_context(
            session, user.id, uuid.UUID(project_id), app.state.settings
        )
        assert "Глобальный факт" in project_context
        assert "Решение проекта A" in project_context
        assert "Решение проекта B" not in project_context


async def test_auto_extract_creates_deduped_memories_and_skips_flow(app, owner: dict) -> None:
    conversation = await _conversation_with_exchange(app, owner)
    provider = MemoryProvider(
        [
            {"kind": "preference", "content": "Предпочитает краткие ответы"},
            {"kind": "fact", "content": "Работает на Python"},
            {"kind": "fact", "content": "Пароль: super-secret-password-123"},
        ]
    )
    created = await extract_memories_after_reply(
        app.state.db, provider, app.state.settings, conversation.id
    )
    assert created == 2
    assert provider.calls
    assert "краткие ответы" in provider.calls[0][0][1].content.lower()
    async with app.state.db.session_factory() as session:
        rows = list(
            await session.scalars(
                select(UserMemory).where(UserMemory.user_id == conversation.user_id)
            )
        )
        assert {row.content for row in rows} == {
            "Предпочитает краткие ответы",
            "Работает на Python",
        }
        assert all(row.source == "auto" for row in rows)
    # Repeating the extraction must not duplicate entries.
    again = await extract_memories_after_reply(
        app.state.db, provider, app.state.settings, conversation.id
    )
    assert again == 0

    flow = await _conversation_with_exchange(app, owner, mode=CONVERSATION_MODE_FLOW)
    before = len(provider.calls)
    flow_created = await extract_memories_after_reply(
        app.state.db, provider, app.state.settings, flow.id
    )
    assert flow_created == 0
    assert len(provider.calls) == before


def test_memory_candidate_gate_skips_ordinary_questions() -> None:
    assert looks_like_memory_candidate("Запомни: я предпочитаю краткие ответы")
    assert looks_like_memory_candidate("Remember that I work with Python")
    assert not looks_like_memory_candidate("Сколько будет 17 × 23?")
    assert not looks_like_memory_candidate("Что сказано про договор и штраф?")


async def test_auto_extract_can_be_disabled(app, owner: dict, monkeypatch) -> None:
    monkeypatch.setattr(app.state.settings, "memory_auto_extract", False)
    conversation = await _conversation_with_exchange(app, owner)
    provider = MemoryProvider([{"kind": "fact", "content": "Факт"}])
    assert (
        await extract_memories_after_reply(
            app.state.db, provider, app.state.settings, conversation.id
        )
        == 0
    )
    assert provider.calls == []
