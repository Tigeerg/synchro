from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from sqlalchemy import select

from alembic import command
from app.core.config import get_settings
from app.models.chat import Conversation, FlowNote, Message, MessageRole
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.schemas.chat import ConversationRead
from app.schemas.flow import PromoteRequest
from app.services.ai.base import (
    ChatProvider,
    ProviderChunk,
    ProviderError,
    ProviderMessage,
    ProviderResult,
)
from app.services.ai.mock import MockProvider
from app.services.errors import NotFoundError
from app.services.flow import (
    FLOW_FALLBACK_SUMMARY_CHARS,
    FLOW_KEEP_MESSAGES,
    FLOW_SYSTEM_PROMPT,
    _exchange_for_message,
    compress_flow_if_needed,
    promote_flow,
    run_flow_cleanup_once,
)
from app.services.memory import build_context
from tests.conftest import register_second_user

BACKEND_DIR = Path(__file__).resolve().parents[1]


class FailingProvider(ChatProvider):
    name = "failing"

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools=(),
    ):
        raise ProviderError("provider is down")
        yield ProviderChunk()

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools=(),
    ):
        raise ProviderError("provider is down")


class EmptyProvider(FailingProvider):
    name = "empty"

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools=(),
    ):
        return ProviderResult(
            text="",
            input_tokens=0,
            output_tokens=0,
            cost_rub=0.0,
            model=model,
        )


class TruncatedProvider(FailingProvider):
    name = "truncated"

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools=(),
    ):
        return ProviderResult(
            text="- Предпочтение: краткие ответы",
            input_tokens=10,
            output_tokens=4,
            cost_rub=0.0,
            model=model,
            finish_reason="length",
        )


async def get_flow(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.get("/api/v1/flow", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def create_conversation(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def create_project(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    payload: dict = {"name": "Flow project", "preset_key": "personal_assistant"}
    payload.update(overrides)
    response = await client.post("/api/v1/projects", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def seed_messages(
    app,
    conversation_id: uuid.UUID,
    count: int,
    *,
    start: int = 1,
    prefix: str = "message",
) -> None:
    async with app.state.db.session_factory() as session:
        for offset in range(count):
            index = start + offset
            session.add(
                Message(
                    conversation_id=conversation_id,
                    sequence=index,
                    role=MessageRole.user if index % 2 == 1 else MessageRole.assistant,
                    content=f"{prefix} {index}: important detail about the project",
                )
            )
        await session.commit()


async def add_note(app, conversation_id: uuid.UUID, user_id: uuid.UUID, content: str) -> uuid.UUID:
    async with app.state.db.session_factory() as session:
        note = FlowNote(user_id=user_id, conversation_id=conversation_id, content=content)
        session.add(note)
        await session.commit()
        await session.refresh(note)
        return note.id


async def message_contents(
    client: httpx.AsyncClient, headers: dict, conversation_id: str
) -> list[str]:
    response = await client.get(
        f"/api/v1/conversations/{conversation_id}/messages?limit=200",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return [item["content"] for item in response.json()["items"]]


async def test_flow_is_created_once_and_hidden_from_the_hub(
    client: httpx.AsyncClient, owner: dict
) -> None:
    flow = await get_flow(client, owner["headers"])
    again = await get_flow(client, owner["headers"])

    assert flow["id"] == again["id"]
    assert flow["mode"] == "flow"
    assert flow["title"] == "Флоу"
    assert flow["system_prompt"] == FLOW_SYSTEM_PROMPT
    assert flow["project_id"] is None
    assert flow["agent_key"] is None
    assert flow["message_count"] == 0

    standard = await create_conversation(client, owner["headers"])
    hub = await client.get("/api/v1/conversations", headers=owner["headers"])
    assert hub.status_code == 200
    assert [item["id"] for item in hub.json()["items"]] == [standard["id"]]
    assert hub.json()["total"] == 1

    direct = await client.get(f"/api/v1/conversations/{flow['id']}", headers=owner["headers"])
    assert direct.status_code == 200
    assert direct.json()["mode"] == "flow"


async def test_reset_flow_keeps_chat_and_clears_messages_and_notes(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 4)
    await add_note(
        app,
        conversation_id,
        uuid.UUID(owner["user"]["id"]),
        "Предпочитает краткие ответы",
    )

    response = await client.post("/api/v1/flow/reset", headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == flow["id"]
    assert body["mode"] == "flow"
    assert body["title"] == "Флоу"
    assert body["message_count"] == 0

    assert await message_contents(client, owner["headers"], flow["id"]) == []
    notes = await client.get(
        f"/api/v1/conversations/{flow['id']}/flow-notes", headers=owner["headers"]
    )
    assert notes.status_code == 200
    assert notes.json()["items"] == []

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.summary is None


async def test_flow_notes_are_owner_scoped(client: httpx.AsyncClient, owner: dict, app) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    note_id = await add_note(
        app,
        conversation_id,
        uuid.UUID(owner["user"]["id"]),
        "Проект называется Synchro",
    )

    listed = await client.get(
        f"/api/v1/conversations/{flow['id']}/flow-notes", headers=owner["headers"]
    )
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert [item["content"] for item in items] == ["Проект называется Synchro"]
    assert set(items[0]) == {"id", "content", "created_at", "updated_at"}

    other = await register_second_user(client)
    foreign = await client.get(
        f"/api/v1/conversations/{flow['id']}/flow-notes", headers=other["headers"]
    )
    assert foreign.status_code == 404

    foreign_delete = await client.delete(f"/api/v1/flow-notes/{note_id}", headers=other["headers"])
    assert foreign_delete.status_code == 404

    standard = await create_conversation(client, owner["headers"])
    not_flow = await client.get(
        f"/api/v1/conversations/{standard['id']}/flow-notes", headers=owner["headers"]
    )
    assert not_flow.status_code == 404

    deleted = await client.delete(f"/api/v1/flow-notes/{note_id}", headers=owner["headers"])
    assert deleted.status_code == 204
    empty = await client.get(
        f"/api/v1/conversations/{flow['id']}/flow-notes", headers=owner["headers"]
    )
    assert empty.json()["items"] == []


async def test_compression_keeps_window_stores_notes_and_dedupes(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 20)

    created = await compress_flow_if_needed(
        app.state.db, app.state.settings, conversation_id, MockProvider()
    )
    assert created == 3

    contents = await message_contents(client, owner["headers"], flow["id"])
    assert len(contents) == FLOW_KEEP_MESSAGES
    assert contents[0].startswith("message 9:")
    assert contents[-1].startswith("message 20:")
    assert not any(item.startswith("message 1:") for item in contents)

    notes = await client.get(
        f"/api/v1/conversations/{flow['id']}/flow-notes", headers=owner["headers"]
    )
    assert notes.status_code == 200
    note_items = notes.json()["items"]
    assert len(note_items) == 3
    assert any("краткие ответы" in item["content"] for item in note_items)

    # A second pass with the same deterministic provider must not duplicate notes.
    await seed_messages(app, conversation_id, 8, start=21)
    created_again = await compress_flow_if_needed(
        app.state.db, app.state.settings, conversation_id, MockProvider()
    )
    assert created_again == 0
    still = await client.get(
        f"/api/v1/conversations/{flow['id']}/flow-notes", headers=owner["headers"]
    )
    assert len(still.json()["items"]) == 3
    assert len(await message_contents(client, owner["headers"], flow["id"])) == 12


async def test_compression_failure_and_empty_answer_keep_messages(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 20)

    failed = await compress_flow_if_needed(
        app.state.db, app.state.settings, conversation_id, FailingProvider()
    )
    assert failed == 0
    assert len(await message_contents(client, owner["headers"], flow["id"])) == 20

    empty = await compress_flow_if_needed(
        app.state.db, app.state.settings, conversation_id, EmptyProvider()
    )
    assert empty == 0
    assert len(await message_contents(client, owner["headers"], flow["id"])) == 20

    notes = await client.get(
        f"/api/v1/conversations/{flow['id']}/flow-notes", headers=owner["headers"]
    )
    assert notes.json()["items"] == []


async def test_truncated_compression_keeps_messages_and_notes(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 20)

    created = await compress_flow_if_needed(
        app.state.db, app.state.settings, conversation_id, TruncatedProvider()
    )
    assert created == 0
    assert len(await message_contents(client, owner["headers"], flow["id"])) == 20

    notes = await client.get(
        f"/api/v1/conversations/{flow['id']}/flow-notes", headers=owner["headers"]
    )
    assert notes.json()["items"] == []


async def test_flow_cleanup_once_compresses_flow_chats(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 20)

    cleaned = await run_flow_cleanup_once(app.state.db, app.state.settings)
    assert cleaned == 1

    contents = await message_contents(client, owner["headers"], flow["id"])
    assert len(contents) == FLOW_KEEP_MESSAGES
    assert not any(item.startswith("message 1:") for item in contents)

    notes = await client.get(
        f"/api/v1/conversations/{flow['id']}/flow-notes", headers=owner["headers"]
    )
    assert notes.status_code == 200
    assert len(notes.json()["items"]) == 3


async def test_flow_cleanup_once_leaves_flow_within_window_intact(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 4)

    cleaned = await run_flow_cleanup_once(app.state.db, app.state.settings)
    assert cleaned == 0
    assert len(await message_contents(client, owner["headers"], flow["id"])) == 4

    notes = await client.get(
        f"/api/v1/conversations/{flow['id']}/flow-notes", headers=owner["headers"]
    )
    assert notes.json()["items"] == []


async def test_flow_cleanup_once_failure_keeps_history_and_continues(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch
) -> None:
    import app.services.flow as flow_module

    flow = await get_flow(client, owner["headers"])
    failing_id = uuid.UUID(flow["id"])
    await seed_messages(app, failing_id, 30)

    other = await register_second_user(client)
    # A non-owner can no longer be served by the global `.env` provider, so give
    # the second account an own profile so its Flow cleanup still resolves. The
    # mock profile is created directly (bypassing the API schema, which rejects
    # `mock`) because the internal MockProvider must keep working offline in
    # tests — the cleanup runs it without any network.
    async with app.state.db.session_factory() as session:
        other_row = await session.get(User, uuid.UUID(other["user"]["id"]))
        assert other_row is not None
        other_profile_row = ProviderProfile(
            user_id=other_row.id,
            name="Own",
            kind="mock",
            base_url=None,
            api_key_encrypted=None,
            models=["test-model"],
            default_model="test-model",
            enabled=True,
        )
        session.add(other_profile_row)
        await session.commit()
        await session.refresh(other_profile_row)
        other_profile_id = str(other_profile_row.id)
    set_default = await client.patch(
        "/api/v1/auth/profile",
        json={"default_provider_profile_id": other_profile_id},
        headers=other["headers"],
    )
    assert set_default.status_code == 200, set_default.text
    other_flow = await get_flow(client, other["headers"])
    other_id = uuid.UUID(other_flow["id"])
    await seed_messages(app, other_id, 30)

    original = flow_module.compress_flow_if_needed

    async def flaky(database, settings, conversation_id, provider=None):
        if conversation_id == failing_id:
            raise ProviderError("provider is down")
        return await original(database, settings, conversation_id, provider)

    monkeypatch.setattr(flow_module, "compress_flow_if_needed", flaky)

    # A failing chat must neither raise out of the pass nor lose history, and it
    # must not stop the other chats from being cleaned.
    cleaned = await run_flow_cleanup_once(app.state.db, app.state.settings)
    assert cleaned == 1
    assert len(await message_contents(client, owner["headers"], flow["id"])) == 30
    assert (
        len(await message_contents(client, other["headers"], other_flow["id"]))
        == FLOW_KEEP_MESSAGES
    )


async def test_flow_notes_appear_in_context_instead_of_raw_history(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 20)
    await compress_flow_if_needed(app.state.db, app.state.settings, conversation_id, MockProvider())

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        context = await build_context(session, conversation, app.state.settings)

    system_messages = [item for item in context if item.role == "system"]
    conversational = [item for item in context if item.role != "system"]
    notes_block = next(
        item.content for item in system_messages if item.content.startswith("Что Флоу помнит:")
    )
    assert notes_block.startswith("Что Флоу помнит:")
    assert "краткие ответы" in notes_block
    assert len(conversational) == min(FLOW_KEEP_MESSAGES, app.state.settings.memory_recent_messages)
    assert not any("message 1:" in item.content for item in conversational)


async def test_promote_creates_project_chat_with_summary_and_role(
    client: httpx.AsyncClient, owner: dict
) -> None:
    flow = await get_flow(client, owner["headers"])
    await client.post(
        f"/api/v1/conversations/{flow['id']}/messages/stream",
        json={"content": "Решили запустить проект в пятницу"},
        headers=owner["headers"],
    )
    project = await create_project(client, owner["headers"])

    response = await client.post(
        f"/api/v1/conversations/{flow['id']}/promote",
        json={"project_id": project["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["id"] != flow["id"]
    assert body["mode"] == "standard"
    assert body["project_id"] == project["id"]
    assert body["project_name"] == project["name"]
    assert body["agent_key"] == project["default_agent_key"]
    assert body["provider_profile_id"] is None
    assert body["model"] == "test-model"
    assert body["summary"]
    assert body["title"] == body["summary"][:60]
    assert len(body["title"]) <= 60
    # The composed project prompt (base instructions) stays server-side.
    assert body["system_prompt"] is None

    # The source Flow chat must keep its exchange.
    assert len(await message_contents(client, owner["headers"], flow["id"])) == 2


async def test_promote_into_project_without_preset_creates_plain_chat(
    client: httpx.AsyncClient, owner: dict
) -> None:
    flow = await get_flow(client, owner["headers"])
    await client.post(
        f"/api/v1/conversations/{flow['id']}/messages/stream",
        json={"content": "Обсудили план на неделю"},
        headers=owner["headers"],
    )
    project = await create_project(client, owner["headers"], preset_key=None)

    response = await client.post(
        f"/api/v1/conversations/{flow['id']}/promote",
        json={"project_id": project["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["project_id"] == project["id"]
    assert body["agent_key"] is None
    assert body.get("preset_key") is None
    assert not body.get("system_prompt")


async def test_promote_uses_project_provider_snapshot_and_explicit_role(
    client: httpx.AsyncClient, owner: dict
) -> None:
    profile = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "Local provider",
            "kind": "openai_compatible",
            "base_url": "https://provider.test/v1",
            "api_key": "sk-test-key-0000",
            "models": ["profile-model"],
            "default_model": "profile-model",
        },
        headers=owner["headers"],
    )
    assert profile.status_code == 201, profile.text
    project = await create_project(
        client,
        owner["headers"],
        agent_keys=["curator"],
        default_agent_key="curator",
        provider_profile_id=profile.json()["id"],
    )

    flow = await get_flow(client, owner["headers"])
    await client.post(
        f"/api/v1/conversations/{flow['id']}/messages/stream",
        json={"content": "Обсудили бюджет"},
        headers=owner["headers"],
    )
    response = await client.post(
        f"/api/v1/conversations/{flow['id']}/promote",
        json={"project_id": project["id"], "agent_key": "curator"},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["agent_key"] == "curator"
    assert body["provider_profile_id"] == profile.json()["id"]
    assert body["model"] == "profile-model"


async def test_promote_rejects_foreign_project_wrong_role_and_standard_chat(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(
        client, owner["headers"], agent_keys=["curator"], default_agent_key="curator"
    )

    standard = await create_conversation(client, owner["headers"])
    not_flow = await client.post(
        f"/api/v1/conversations/{standard['id']}/promote",
        json={"project_id": project["id"]},
        headers=owner["headers"],
    )
    assert not_flow.status_code == 422

    flow = await get_flow(client, owner["headers"])
    await client.post(
        f"/api/v1/conversations/{flow['id']}/messages/stream",
        json={"content": "Привет"},
        headers=owner["headers"],
    )

    wrong_role = await client.post(
        f"/api/v1/conversations/{flow['id']}/promote",
        json={"project_id": project["id"], "agent_key": "developer"},
        headers=owner["headers"],
    )
    assert wrong_role.status_code == 422

    other = await register_second_user(client)
    other_flow = await get_flow(client, other["headers"])
    await client.post(
        f"/api/v1/conversations/{other_flow['id']}/messages/stream",
        json={"content": "Здравствуйте"},
        headers=other["headers"],
    )
    foreign = await client.post(
        f"/api/v1/conversations/{other_flow['id']}/promote",
        json={"project_id": project["id"]},
        headers=other["headers"],
    )
    assert foreign.status_code == 404

    empty_flow = await get_flow(client, owner["headers"])
    await client.post("/api/v1/flow/reset", headers=owner["headers"])
    empty = await client.post(
        f"/api/v1/conversations/{empty_flow['id']}/promote",
        json={"project_id": project["id"]},
        headers=owner["headers"],
    )
    assert empty.status_code == 422


async def test_promote_falls_back_to_plain_text_when_provider_fails(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    await client.post(
        f"/api/v1/conversations/{flow['id']}/messages/stream",
        json={"content": "Нужно подготовить отчёт к среде"},
        headers=owner["headers"],
    )
    project = await create_project(client, owner["headers"])

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(flow["id"]))
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert conversation is not None and user is not None
        result = await promote_flow(
            session,
            app.state.settings,
            user,
            conversation,
            PromoteRequest(project_id=uuid.UUID(project["id"])),
            provider=FailingProvider(),
        )

    assert result.summary
    assert result.summary.startswith("User: Нужно подготовить отчёт")
    assert len(result.summary) <= FLOW_FALLBACK_SUMMARY_CHARS
    assert result.title == result.summary[:60]


async def _promote_message(
    app, owner: dict, project_id: str, message_id: uuid.UUID | None
) -> ConversationRead:
    async with app.state.db.session_factory() as session:
        flow = await session.scalar(
            select(Conversation)
            .where(Conversation.user_id == uuid.UUID(owner["user"]["id"]))
            .where(Conversation.mode == "flow")
        )
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert flow is not None and user is not None
        return await promote_flow(
            session,
            app.state.settings,
            user,
            flow,
            PromoteRequest(project_id=uuid.UUID(project_id), message_id=message_id),
            provider=FailingProvider(),
        )


async def test_promote_with_message_id_uses_selected_exchange_not_the_last(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 4)
    messages = []
    async with app.state.db.session_factory() as session:
        messages = list(
            await session.scalars(select(Message).where(Message.conversation_id == conversation_id))
        )
    project = await create_project(client, owner["headers"])

    # Selected user message -> it plus the next assistant reply.
    user_message = messages[0]
    result = await _promote_message(app, owner, project["id"], user_message.id)
    assert "message 1:" in result.summary
    assert "message 2:" in result.summary
    assert "message 3:" not in result.summary
    assert "message 4:" not in result.summary


async def test_promote_with_message_id_assistant_uses_preceding_user(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 4)
    messages = []
    async with app.state.db.session_factory() as session:
        messages = list(
            await session.scalars(select(Message).where(Message.conversation_id == conversation_id))
        )
    project = await create_project(client, owner["headers"])

    assistant_message = messages[3]
    result = await _promote_message(app, owner, project["id"], assistant_message.id)
    assert "message 3:" in result.summary
    assert "message 4:" in result.summary
    assert "message 1:" not in result.summary
    assert "message 2:" not in result.summary


async def test_promote_with_isolated_message_promotes_only_itself(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 1)
    messages = []
    async with app.state.db.session_factory() as session:
        messages = list(
            await session.scalars(select(Message).where(Message.conversation_id == conversation_id))
        )
    project = await create_project(client, owner["headers"])

    result = await _promote_message(app, owner, project["id"], messages[0].id)
    assert result.summary == "User: message 1: important detail about the project"
    assert "Assistant" not in result.summary


async def test_promote_without_message_id_uses_last_exchange(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 4)
    project = await create_project(client, owner["headers"])

    result = await _promote_message(app, owner, project["id"], None)
    assert "message 3:" in result.summary
    assert "message 4:" in result.summary
    assert "message 1:" not in result.summary


async def test_promote_with_foreign_message_id_returns_404(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 2)
    project = await create_project(client, owner["headers"])

    response = await client.post(
        f"/api/v1/conversations/{flow['id']}/promote",
        json={"project_id": project["id"], "message_id": str(uuid.uuid4())},
        headers=owner["headers"],
    )
    assert response.status_code == 404


async def test_exchange_for_message_isolated_helper_and_foreign(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    conversation_id = uuid.UUID(flow["id"])
    await seed_messages(app, conversation_id, 4)
    async with app.state.db.session_factory() as session:
        messages = list(
            await session.scalars(select(Message).where(Message.conversation_id == conversation_id))
        )

    # Assistant message with no preceding user in the window -> only itself.
    alone = Message(
        conversation_id=conversation_id,
        sequence=0,
        role=MessageRole.assistant,
        content="assistant-only 5",
    )
    assert _exchange_for_message([alone] + messages, alone.id) == "Assistant: assistant-only 5"

    with pytest.raises(NotFoundError):
        _exchange_for_message(messages, uuid.uuid4())


async def test_deleting_flow_conversation_cascades_notes_and_recreates_flow(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await get_flow(client, owner["headers"])
    note_id = await add_note(
        app,
        uuid.UUID(flow["id"]),
        uuid.UUID(owner["user"]["id"]),
        "Временный тезис",
    )

    deleted = await client.delete(f"/api/v1/conversations/{flow['id']}", headers=owner["headers"])
    assert deleted.status_code == 204

    async with app.state.db.session_factory() as session:
        assert await session.get(FlowNote, note_id) is None

    recreated = await get_flow(client, owner["headers"])
    assert recreated["id"] != flow["id"]
    assert recreated["mode"] == "flow"


def _alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def test_0008_flow_upgrade_downgrade_and_partial_index(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "flow_migration.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    user_id = "a" * 32
    standard_id = "b" * 32
    try:
        config = _alembic_config()
        command.upgrade(config, "0007_provider_profiles")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, "old@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary_through_sequence, pinned, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (standard_id, user_id, "Standard chat", "test-model", 0, 0, 0),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            conversation_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(conversations)")
            }
            conversation_indexes = {
                row[1]: row for row in connection.execute("PRAGMA index_list(conversations)")
            }
            note_columns = {row[1] for row in connection.execute("PRAGMA table_info(flow_notes)")}
            note_indexes = {row[1] for row in connection.execute("PRAGMA index_list(flow_notes)")}

            migrated_mode = connection.execute(
                "SELECT mode FROM conversations WHERE id = ?", (standard_id,)
            ).fetchone()[0]

            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary_through_sequence, pinned, archived, mode) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("c" * 32, user_id, "Flow", "test-model", 0, 0, 0, "flow"),
            )
            connection.commit()

            duplicate = False
            try:
                connection.execute(
                    "INSERT INTO conversations "
                    "(id, user_id, title, model, summary_through_sequence, pinned, archived, mode) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("d" * 32, user_id, "Second flow", "test-model", 0, 0, 0, "flow"),
                )
                connection.commit()
            except sqlite3.IntegrityError:
                duplicate = True
                connection.rollback()

            # Many standard chats per user remain allowed.
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary_through_sequence, pinned, archived, mode) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("e" * 32, user_id, "Another standard", "test-model", 0, 0, 0, "standard"),
            )
            connection.commit()

        assert "flow_notes" in tables
        assert "mode" in conversation_columns
        assert migrated_mode == "standard"
        assert "ix_conversations_mode" in conversation_indexes
        assert "uq_conversations_user_flow" in conversation_indexes
        assert conversation_indexes["uq_conversations_user_flow"][2] == 1
        assert conversation_indexes["uq_conversations_user_flow"][4] == 1
        assert {"content", "user_id", "conversation_id", "created_at", "updated_at"} <= (
            note_columns
        )
        assert {"ix_flow_notes_user_id", "ix_flow_notes_conversation_id"} <= note_indexes
        assert duplicate is True

        command.downgrade(config, "0007_provider_profiles")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            conversation_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(conversations)")
            }
            conversation_indexes = {
                row[1] for row in connection.execute("PRAGMA index_list(conversations)")
            }
            remaining = connection.execute("SELECT id FROM conversations").fetchall()

        assert "flow_notes" not in tables
        assert "mode" not in conversation_columns
        assert "ix_conversations_mode" not in conversation_indexes
        assert "uq_conversations_user_flow" not in conversation_indexes
        assert len(remaining) == 3
    finally:
        get_settings.cache_clear()
