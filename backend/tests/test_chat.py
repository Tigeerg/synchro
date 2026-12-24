from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Sequence

import httpx
import pytest

from app.services.ai.base import (
    ProviderChunk,
    ProviderError,
    ProviderMessage,
    ToolCall,
    ToolSpec,
)
from app.services.chat import _has_malformed_arguments
from tests.conftest import register_second_user


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.strip().split("\n\n"):
        event_name = ""
        data = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                data += line.removeprefix("data:").strip()
        if event_name and data:
            events.append((event_name, json.loads(data)))
    return events


def test_parse_data_url_splits_mime_and_payload() -> None:
    from app.services.ai.base import parse_data_url

    assert parse_data_url("data:image/png;base64,AAAA") == ("image/png", "AAAA")
    assert parse_data_url("https://example.com/x.png") is None
    assert parse_data_url("data:text/plain,hi") is None


def test_vision_model_detection() -> None:
    from app.core.config import Settings
    from app.services.chat import is_vision_model

    settings = Settings(vision_models=["my-vision-model", "deepseek-v4.1-flash"])
    assert is_vision_model("my-vision-model", settings)
    assert is_vision_model("qwen2-vl-7b", settings)
    assert not is_vision_model("deepseek-v4-flash", settings)
    assert not is_vision_model("", settings)
    # Versioned checkpoints of a configured vision model inherit vision.
    assert is_vision_model("deepseek-v4.1-flash-1214", settings)
    assert not is_vision_model("deepseek-v4.1-flash-embedding", settings)


def test_openai_serialize_message_includes_image_parts() -> None:
    from app.services.ai.openai_compatible import _serialize_message

    message = ProviderMessage(
        role="user",
        content="что на картинке?",
        images=("data:image/png;base64,AAAA",),
    )
    payload = _serialize_message(message)
    assert isinstance(payload["content"], list)
    assert payload["content"][0] == {"type": "text", "text": "что на картинке?"}
    assert payload["content"][1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64,AAAA"},
    }
    # Text-only messages keep the plain string content.
    plain = _serialize_message(ProviderMessage(role="user", content="hi"))
    assert plain["content"] == "hi"


async def test_load_message_images_reads_bound_image(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    """Image attachments bound to a message are read as data: URLs for vision."""
    from app.models.attachment import ConversationAttachment
    from app.models.chat import Conversation, Message, MessageRole
    from app.models.project import Project
    from app.models.workspace import WorkspaceFile
    from app.services.chat import _load_message_images
    from app.services.workspace import resolve_file_path

    conversation = await create_conversation(client, owner["headers"])
    settings = app.state.settings
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, uuid.UUID(str(conversation["id"])))
        project = Project(user_id=conv.user_id, name="P")
        session.add(project)
        await session.flush()
        file_row = WorkspaceFile(
            user_id=conv.user_id,
            project_id=project.id,
            path="shot.png",
            name="shot.png",
            mime="image/png",
            size_bytes=len(png),
            sha256="0" * 64,
            storage_key="x",
            extract_status="unsupported",
        )
        session.add(file_row)
        await session.flush()
        path = resolve_file_path(settings, file_row)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        message = Message(conversation_id=conv.id, role=MessageRole.user, content="see", sequence=1)
        session.add(message)
        await session.flush()
        session.add(
            ConversationAttachment(
                conversation_id=conv.id,
                file_id=file_row.id,
                user_id=conv.user_id,
                message_id=message.id,
            )
        )
        await session.commit()
        images = await _load_message_images(session, settings, message.id)
    assert len(images) == 1
    assert images[0].startswith("data:image/png;base64,")


async def test_auto_routing_picks_cheap_or_strong(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    from app.models.chat import Conversation
    from app.schemas.chat import ChatRequest
    from app.services.chat import prepare_chat

    created = await create_conversation(client, owner["headers"])
    settings = app.state.settings
    settings.auto_routing = True
    settings.routing_cheap_model = "cheap-model"
    settings.routing_strong_model = "strong-model"
    try:
        async with app.state.db.session_factory() as session:
            conversation = await session.get(Conversation, uuid.UUID(created["id"]))
            short = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="короткий вопрос", model="auto"),
                allowed_models=["cheap-model", "strong-model"],
                default_model="strong-model",
            )
            long = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="длинный " * 400, model="auto"),
                allowed_models=["cheap-model", "strong-model"],
                default_model="strong-model",
            )
            assert short.model == "cheap-model"
            assert short.routing_class == "cheap"
            assert short.routing_reason == "default_cheap"
            assert long.model == "strong-model"
            assert long.routing_class == "strong"
            assert long.routing_reason == "long_message"
    finally:
        settings.auto_routing = False


async def test_tests_before_commit_hook_blocks_commit(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    from app.models.chat import Conversation
    from app.models.user import User
    from app.services.chat import _execute_tool_call
    from app.skills.handlers import HANDLERS, SkillError
    from app.skills.registry import get_skill
    from tests.approval_helpers import approval_for

    async def failing_tests(context, arguments):  # noqa: ANN001
        raise SkillError("тесты не прошли")

    monkeypatch.setitem(HANDLERS, "run_project_tests", failing_tests)
    created = await create_conversation(client, owner["headers"])
    settings = app.state.settings
    settings.hooks_tests_before_commit = True
    try:
        async with app.state.db.session_factory() as session:
            conversation = await session.get(Conversation, uuid.UUID(created["id"]))
            user = await session.get(User, uuid.UUID(owner["user"]["id"]))
            allowed = {
                "git_commit": get_skill("git_commit"),
                "run_project_tests": get_skill("run_project_tests"),
            }
            outcome = await _execute_tool_call(
                session,
                user,
                conversation,
                allowed,
                ToolCall(id="c1", name="git_commit", arguments='{"message":"x"}'),
                settings=settings,
                approval=approval_for(user, conversation, "git_commit", {"message": "x"}),
            )
            assert outcome.status == "error"
            assert "хук" in outcome.content
    finally:
        settings.hooks_tests_before_commit = False


async def test_orphan_generated_attachment_is_bound_to_note(app, owner: dict) -> None:
    import uuid as _uuid

    from sqlalchemy import select

    from app.models.attachment import ConversationAttachment
    from app.models.chat import Conversation, Message, MessageRole
    from app.models.project import Project
    from app.models.user import User
    from app.services.attachments import attach_file
    from app.services.chat import _attach_orphan_note
    from app.services.file_versions import _BytesStream
    from app.services.workspace import create_file

    async with app.state.db.session_factory() as session:
        user = await session.get(User, _uuid.UUID(owner["user"]["id"]))
        project = Project(user_id=user.id, name="Orphans")
        session.add(project)
        await session.flush()
        conversation = Conversation(user_id=user.id, model="test-model", project_id=project.id)
        session.add(conversation)
        await session.flush()
        file_row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(b"data"),
            "out.txt",
            "text/plain",
            None,
        )
        attachment = await attach_file(session, user, conversation, file_row.id, app.state.settings)
        await _attach_orphan_note(session, conversation, None, {attachment.id})
        await session.commit()
        refreshed = await session.get(ConversationAttachment, attachment.id)
        assert refreshed is not None and refreshed.message_id is not None
        note = await session.get(Message, refreshed.message_id)
        assert note is not None and note.role == MessageRole.assistant
        assert "out.txt" in note.content
        count = await session.scalar(
            select(Message).where(
                Message.conversation_id == conversation.id, Message.role == MessageRole.assistant
            )
        )
        assert count is not None


def test_has_malformed_arguments_detects_truncated_tool_calls() -> None:
    valid = ToolCall(id="1", name="create_diagram", arguments='{"title":"x","nodes":[]}')
    broken = ToolCall(id="2", name="create_diagram", arguments='{"title":"x","nodes":[{"id":')
    non_object = ToolCall(id="3", name="x", arguments="[]")

    assert _has_malformed_arguments([valid]) is False
    assert _has_malformed_arguments([valid, broken]) is True
    assert _has_malformed_arguments([non_object]) is True


async def create_conversation(
    client: httpx.AsyncClient, headers: dict, *, model: str = "test-model"
) -> dict:
    response = await client.post("/api/v1/conversations", json={"model": model}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_hidden_conversation_excluded_from_list(
    client: httpx.AsyncClient, owner: dict
) -> None:
    """A hidden system chat stays out of the hub list but is reachable by id."""
    visible = await create_conversation(client, owner["headers"])
    hidden = await client.post(
        "/api/v1/conversations",
        json={"model": "test-model", "hidden": True},
        headers=owner["headers"],
    )
    assert hidden.status_code == 201, hidden.text
    hidden_body = hidden.json()
    assert hidden_body["hidden"] is True

    listed = await client.get("/api/v1/conversations", headers=owner["headers"])
    assert listed.status_code == 200
    ids = {item["id"] for item in listed.json()["items"]}
    assert visible["id"] in ids
    assert hidden_body["id"] not in ids

    by_id = await client.get(f"/api/v1/conversations/{hidden_body['id']}", headers=owner["headers"])
    assert by_id.status_code == 200
    assert by_id.json()["hidden"] is True

    # Migrating an existing chat: PATCH hidden hides it too.
    patched = await client.patch(
        f"/api/v1/conversations/{visible['id']}",
        json={"hidden": True},
        headers=owner["headers"],
    )
    assert patched.status_code == 200
    assert patched.json()["hidden"] is True


async def test_conversation_crud_and_ownership(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await create_conversation(client, owner["headers"])
    assert conversation["title"] == "New chat"
    assert conversation["message_count"] == 0

    listed = await client.get("/api/v1/conversations", headers=owner["headers"])
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    updated = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"title": "Renamed", "pinned": True},
        headers=owner["headers"],
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Renamed"
    assert updated.json()["pinned"] is True

    other = await register_second_user(client)
    forbidden = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=other["headers"]
    )
    assert forbidden.status_code == 404

    deleted = await client.delete(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert deleted.status_code == 204
    missing = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert missing.status_code == 404


async def test_chat_stream_persists_messages_and_title(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await create_conversation(client, owner["headers"])
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "How do Docker containers work?"},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = parse_sse(response.text)
    names = [name for name, _ in events]
    assert names[0] == "meta"
    assert "delta" in names
    assert names[-1] == "done"
    assert "error" not in names

    meta = events[0][1]
    done = events[-1][1]
    assert meta["conversation_id"] == conversation["id"]
    assert done["title"].startswith("How do Docker containers")
    assert done["usage"]["input_tokens"] > 0

    streamed = "".join(data["text"] for name, data in events if name == "delta")
    assert "Демо-режим" in streamed

    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    assert messages.status_code == 200
    body = messages.json()
    assert body["has_more"] is False
    assert [item["role"] for item in body["items"]] == ["user", "assistant"]
    assert body["items"][1]["content"] == streamed
    assert body["items"][1]["model"] == "test-model"

    refreshed = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert refreshed.json()["message_count"] == 2


async def test_message_pagination(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "first question"},
        headers=owner["headers"],
    )
    first_page = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages?limit=1",
        headers=owner["headers"],
    )
    assert first_page.status_code == 200
    assert first_page.json()["has_more"] is True
    assert first_page.json()["items"][0]["role"] == "assistant"

    previous = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages?limit=1&before_sequence=2",
        headers=owner["headers"],
    )
    assert previous.json()["has_more"] is False
    assert previous.json()["items"][0]["role"] == "user"


async def test_model_can_change_mid_conversation(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await create_conversation(client, owner["headers"])
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "switch models", "model": "test-model-2"},
        headers=owner["headers"],
    )
    events = parse_sse(response.text)
    assert events[-1][0] == "done"
    assert events[-1][1]["model"] == "test-model-2"

    refreshed = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert refreshed.json()["model"] == "test-model-2"


async def test_unknown_model_is_rejected(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await create_conversation(client, owner["headers"])
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "hello", "model": "does-not-exist"},
        headers=owner["headers"],
    )
    assert response.status_code == 409
    assert "not available" in response.json()["detail"]


async def test_tags_attach_detach_and_filter(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await create_conversation(client, owner["headers"])
    created = await client.post(
        "/api/v1/tags", json={"name": "work", "color": "#22c55e"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    tag = created.json()

    duplicate = await client.post("/api/v1/tags", json={"name": "work"}, headers=owner["headers"])
    assert duplicate.status_code == 409

    attached = await client.put(
        f"/api/v1/conversations/{conversation['id']}/tags/{tag['id']}",
        headers=owner["headers"],
    )
    assert attached.status_code == 200
    assert [item["name"] for item in attached.json()["tags"]] == ["work"]

    filtered = await client.get(
        f"/api/v1/conversations?tag_id={tag['id']}", headers=owner["headers"]
    )
    assert filtered.json()["total"] == 1

    detached = await client.delete(
        f"/api/v1/conversations/{conversation['id']}/tags/{tag['id']}",
        headers=owner["headers"],
    )
    assert detached.json()["tags"] == []


async def test_search_finds_messages_by_word_and_model(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "needle in the haystack"},
        headers=owner["headers"],
    )

    found = await client.get("/api/v1/search?q=needle", headers=owner["headers"])
    assert found.status_code == 200
    items = found.json()["items"]
    # The mock assistant echoes the question, so both the user and assistant messages match.
    assert len(items) >= 1
    assert all(item["conversation_id"] == conversation["id"] for item in items)
    assert any("needle" in item["snippet"] for item in items)

    wrong_model = await client.get(
        "/api/v1/search?q=needle&model=other-model", headers=owner["headers"]
    )
    assert wrong_model.json()["items"] == []


async def test_search_treats_wildcards_as_literal(client: httpx.AsyncClient, owner: dict) -> None:
    first = await create_conversation(client, owner["headers"])
    second = await create_conversation(client, owner["headers"])
    await client.post(
        f"/api/v1/conversations/{first['id']}/messages/stream",
        json={"content": "progress is 100% done"},
        headers=owner["headers"],
    )
    await client.post(
        f"/api/v1/conversations/{second['id']}/messages/stream",
        json={"content": "plain text without wildcards"},
        headers=owner["headers"],
    )

    found = await client.get("/api/v1/search?q=%25", headers=owner["headers"])
    assert found.status_code == 200
    items = found.json()["items"]
    assert items
    assert all(item["conversation_id"] == first["id"] for item in items)


async def test_manual_summary_and_usage(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "remember the plan"},
        headers=owner["headers"],
    )
    summary = await client.put(
        f"/api/v1/conversations/{conversation['id']}/summary",
        json={"summary": "The plan is to ship Stage 1."},
        headers=owner["headers"],
    )
    assert summary.status_code == 200
    assert summary.json()["summary"] == "The plan is to ship Stage 1."

    usage = await client.get("/api/v1/usage/summary", headers=owner["headers"])
    assert usage.status_code == 200
    assert usage.json()["messages"] == 2
    assert usage.json()["input_tokens"] > 0


class FailingProvider:
    name = "failing"

    async def stream(
        self, messages: list[ProviderMessage], model: str, tools: Sequence[ToolSpec] = ()
    ) -> AsyncIterator[ProviderChunk]:
        raise ProviderError("provider is down")
        yield ProviderChunk()

    async def complete(self, messages: list[ProviderMessage], model: str):
        raise ProviderError("provider is down")


async def test_provider_failure_keeps_user_message(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    app.state.provider = FailingProvider()
    conversation = await create_conversation(client, owner["headers"])
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "will fail"},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    events = parse_sse(response.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "provider_error"

    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    assert [item["role"] for item in messages.json()["items"]] == ["user"]


async def test_whitespace_search_returns_empty(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.get("/api/v1/search", params={"q": "   "}, headers=owner["headers"])
    assert response.status_code == 200
    assert response.json()["items"] == []


async def test_message_length_limit(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await create_conversation(client, owner["headers"])
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "a" * 100_001},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_service_message_limit_is_configurable(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    app.state.settings.max_message_chars = 10
    conversation = await create_conversation(client, owner["headers"])
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "a" * 11},
        headers=owner["headers"],
    )
    assert response.status_code == 413
    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    assert messages.json()["items"] == []


class CrashProvider(FailingProvider):
    name = "crash"

    async def stream(
        self, messages: list[ProviderMessage], model: str, tools: Sequence[ToolSpec] = ()
    ) -> AsyncIterator[ProviderChunk]:
        raise RuntimeError("database password leaked?")
        yield ProviderChunk()


async def test_generic_provider_crash_hides_details(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    app.state.provider = CrashProvider()
    conversation = await create_conversation(client, owner["headers"])
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "crash"},
        headers=owner["headers"],
    )
    events = parse_sse(response.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "internal_error"
    assert "password" not in events[-1][1]["message"]


@pytest.mark.parametrize("field", ["content"])
async def test_empty_message_is_rejected(
    client: httpx.AsyncClient, owner: dict, field: str
) -> None:
    conversation = await create_conversation(client, owner["headers"])
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={field: "   "},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_truncated_answer_is_continued(app, client: httpx.AsyncClient, owner: dict) -> None:
    """A partial answer cut by max_tokens is continued and joined (Claude-style)."""
    from app.models.chat import Conversation
    from app.services.chat import PreparedChat, stream_reply

    conversation = await create_conversation(client, owner["headers"])

    class ContinueProvider:
        name = "test-continue"

        def __init__(self) -> None:
            self.calls = 0

        async def stream(self, messages, model, tools=()):
            self.calls += 1
            if self.calls == 1:
                yield ProviderChunk(text="Начало ответа, ", model=model)
                yield ProviderChunk(
                    input_tokens=5, output_tokens=10, model=model, finish_reason="length"
                )
            else:
                yield ProviderChunk(text="и его конец.", model=model)
                yield ProviderChunk(
                    input_tokens=5, output_tokens=5, model=model, finish_reason="stop"
                )

    provider = ContinueProvider()
    settings = app.state.settings
    async with app.state.db.session_factory() as session:
        row = await session.get(Conversation, uuid.UUID(str(conversation["id"])))
        prepared = PreparedChat(
            conversation_id=str(row.id),
            user_message_id="00000000-0000-0000-0000-000000000000",
            model="test-model",
            title="T",
            context=[],
        )
        events = [
            event
            async for event in stream_reply(session, provider, row, prepared, settings=settings)
        ]
        await session.commit()

    assert provider.calls == 2
    assert not [event for event in events if event.kind == "error"]
    async with app.state.db.session_factory() as session:
        from sqlalchemy import select

        from app.models.chat import Message

        row = await session.scalar(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(str(conversation["id"])))
            .where(Message.role == "assistant")
        )
        assert row is not None
        assert row.content == "Начало ответа, и его конец."


async def test_stalled_provider_first_token_times_out(app, client, owner) -> None:
    """BUG-027: a provider that sends nothing within the first-token timeout
    surfaces a clear provider_error instead of hanging the UI."""
    import asyncio as _asyncio

    from app.models.chat import Conversation
    from app.services.chat import PreparedChat, stream_reply

    conversation = await create_conversation(client, owner["headers"])

    class StalledProvider:
        name = "test-stalled"

        async def stream(self, messages, model, tools=()):
            await _asyncio.sleep(5)
            yield ProviderChunk(text="never", model=model)

    settings = app.state.settings
    original = settings.ai_first_token_timeout_seconds
    settings.ai_first_token_timeout_seconds = 0.05
    try:
        async with app.state.db.session_factory() as session:
            row = await session.get(Conversation, uuid.UUID(str(conversation["id"])))
            prepared = PreparedChat(
                conversation_id=str(row.id),
                user_message_id="00000000-0000-0000-0000-000000000000",
                model="test-model",
                title="T",
                context=[],
            )
            events = [
                event
                async for event in stream_reply(
                    session, StalledProvider(), row, prepared, settings=settings
                )
            ]
    finally:
        settings.ai_first_token_timeout_seconds = original

    errors = [event for event in events if event.kind == "error"]
    assert errors, "a stalled provider must yield an error event"
    assert errors[0].data["code"] == "provider_error"
    assert "не начал отвечать" in errors[0].data["message"]


async def test_offloads_large_tool_output_to_workspace() -> None:
    from app.services.chat import _offload_tool_content
    from app.services.code_sandbox import cleanup_workspace

    class _Conv:
        id = uuid.uuid4()

    content = "A" * 9000 + "B" * 1000
    out = await _offload_tool_content(_Conv(), None, "fetch_url", content)
    try:
        assert "tool-output/" in out
        assert "read_file" in out
        assert out.startswith("A" * 100)
        assert out.rstrip().endswith("B" * 100)
        assert len(out) < len(content)
    finally:
        cleanup_workspace(str(_Conv.id))


async def test_reasoning_truncation_is_not_reported_as_empty_response(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    """A reasoning model that hits the output limit (finish_reason="length")
    without emitting a final answer must surface `truncated`, not `empty_response`."""
    from app.models.chat import Conversation
    from app.services.chat import PreparedChat, stream_reply

    conversation = await create_conversation(client, owner["headers"])

    class LimitProvider:
        name = "test-limit"

        async def stream(self, messages, model, tools=()):
            yield ProviderChunk(reasoning="размышляю над файлом долго ", model=model)
            yield ProviderChunk(reasoning="и ещё рассуждаю, лимит вот-вот кончится", model=model)
            yield ProviderChunk(
                input_tokens=5,
                output_tokens=9000,
                model=model,
                finish_reason="length",
            )

    settings = app.state.settings
    async with app.state.db.session_factory() as session:
        row = await session.get(Conversation, uuid.UUID(str(conversation["id"])))
        prepared = PreparedChat(
            conversation_id=str(row.id),
            user_message_id="00000000-0000-0000-0000-000000000000",
            model="test-model",
            title="T",
            context=[],
        )
        events = [
            event
            async for event in stream_reply(
                session, LimitProvider(), row, prepared, settings=settings
            )
        ]

    errors = [event for event in events if event.kind == "error"]
    assert errors, "expected an error event"
    assert errors[-1].data["code"] == "truncated"
    assert "лимит вывода" in errors[-1].data["message"]


def test_repetition_guard_detects_degenerate_loop_but_not_normal_text() -> None:
    from app.services.stream_guard import RepetitionGuard, find_repetition_cut

    normal = (
        "Привет! Это обычный ответ с разными предложениями. Вот список: один, два, три. Готово."
    )
    assert find_repetition_cut(normal) is None
    assert find_repetition_cut("Одинаковая строка\n" * 8) is not None

    looping = "Пишу. Приветствие. " * 20
    cut = find_repetition_cut(looping)
    assert cut is not None
    assert cut <= 40

    guard = RepetitionGuard()
    results = [guard.feed("Пишу. Приветствие. ") for _ in range(10)]
    assert results[:3] == [True, True, True]
    assert not any(results[3:])
    assert guard.triggered
    assert guard.cleaned_text.count("Пишу. Приветствие.") == 1


async def test_degenerate_answer_is_broken_and_retried(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    """A model stuck on repeating one phrase must not flood the answer."""
    from sqlalchemy import select

    from app.models.chat import Conversation, Message
    from app.services.chat import PreparedChat, stream_reply

    conversation = await create_conversation(client, owner["headers"])

    class RepeatingProvider:
        name = "test-repeat"

        def __init__(self) -> None:
            self.calls = 0

        async def stream(self, messages, model, tools=()):
            self.calls += 1
            if self.calls == 1:
                for _ in range(30):
                    yield ProviderChunk(text="Пишу. Приветствие. ", model=model)
                yield ProviderChunk(
                    input_tokens=10,
                    output_tokens=60,
                    model=model,
                    finish_reason="stop",
                )
            else:
                yield ProviderChunk(text="Готовый ответ.", model=model)
                yield ProviderChunk(
                    input_tokens=10,
                    output_tokens=5,
                    model=model,
                    finish_reason="stop",
                )

    provider = RepeatingProvider()
    async with app.state.db.session_factory() as session:
        row = await session.get(Conversation, uuid.UUID(str(conversation["id"])))
        prepared = PreparedChat(
            conversation_id=str(row.id),
            user_message_id="00000000-0000-0000-0000-000000000000",
            model="test-model",
            title="T",
            context=[],
        )
        events = [
            event
            async for event in stream_reply(
                session, provider, row, prepared, settings=app.state.settings
            )
        ]

    assert provider.calls == 2
    streamed = "".join(
        str(event.data.get("text") or "") for event in events if event.kind == "delta"
    )
    # The loop is cut off after a few copies, not streamed thirty times.
    assert streamed.count("Пишу. Приветствие.") <= 3
    replaces = [str(event.data.get("text") or "") for event in events if event.kind == "replace"]
    assert "" in replaces
    assert not [event for event in events if event.kind == "error"]

    async with app.state.db.session_factory() as session:
        saved = await session.scalar(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(str(conversation["id"])))
            .where(Message.role == "assistant")
            .order_by(Message.sequence.desc())
            .limit(1)
        )
    assert saved is not None
    assert saved.content == "Готовый ответ."


async def test_degenerate_reasoning_loop_is_broken_and_retried(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    """A model looping in its reasoning stream is stopped before it floods the UI."""
    from sqlalchemy import select

    from app.models.chat import Conversation, Message
    from app.services.chat import PreparedChat, stream_reply

    conversation = await create_conversation(client, owner["headers"])

    class ReasoningLoopProvider:
        name = "test-reasoning-loop"

        def __init__(self) -> None:
            self.calls = 0

        async def stream(self, messages, model, tools=()):
            self.calls += 1
            if self.calls == 1:
                for _ in range(30):
                    yield ProviderChunk(reasoning="Пишу. Приветствие. ", model=model)
                yield ProviderChunk(text="неверный ответ", model=model)
                yield ProviderChunk(input_tokens=10, output_tokens=60, model=model)
            else:
                yield ProviderChunk(text="Чистый ответ.", model=model)
                yield ProviderChunk(
                    input_tokens=10,
                    output_tokens=5,
                    model=model,
                    finish_reason="stop",
                )

    provider = ReasoningLoopProvider()
    async with app.state.db.session_factory() as session:
        row = await session.get(Conversation, uuid.UUID(str(conversation["id"])))
        prepared = PreparedChat(
            conversation_id=str(row.id),
            user_message_id="00000000-0000-0000-0000-000000000000",
            model="test-model",
            title="T",
            context=[],
        )
        events = [
            event
            async for event in stream_reply(
                session, provider, row, prepared, settings=app.state.settings
            )
        ]

    assert provider.calls == 2
    reasoning_stream = "".join(
        str(event.data.get("text") or "") for event in events if event.kind == "reasoning"
    )
    assert reasoning_stream.count("Пишу. Приветствие.") <= 3
    assert not [event for event in events if event.kind == "error"]
    replaces = [str(event.data.get("text") or "") for event in events if event.kind == "replace"]
    assert "" in replaces

    async with app.state.db.session_factory() as session:
        saved = await session.scalar(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(str(conversation["id"])))
            .where(Message.role == "assistant")
            .order_by(Message.sequence.desc())
            .limit(1)
        )
    assert saved is not None
    assert saved.content == "Чистый ответ."


async def test_stale_conversation_model_falls_back_to_allowed_default(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    """A chat pinned to an old model no longer offered by the provider heals on the next turn."""
    from app.models.chat import Conversation
    from app.schemas.chat import ChatRequest
    from app.services.chat import prepare_chat

    created = await create_conversation(client, owner["headers"])
    settings = app.state.settings
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(created["id"]))
        conversation.model = "deepseek-v4-flash-0731"
        await session.commit()
        prepared = await prepare_chat(
            session,
            settings,
            conversation,
            ChatRequest(content="что это за икра?"),
            allowed_models=["deepseek-v4.1-flash-1214"],
            default_model="deepseek-v4.1-flash-1214",
        )
        assert prepared.model == "deepseek-v4.1-flash-1214"
        await session.refresh(conversation)
        assert conversation.model == "deepseek-v4.1-flash-1214"


async def test_prepare_chat_passes_image_to_vision_model_and_warns_text_model(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    """The full prepare_chat path attaches images for vision and adds the note otherwise."""
    from app.models.chat import Conversation
    from app.schemas.chat import ChatRequest
    from app.services.chat import prepare_chat

    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    settings = app.state.settings
    previous_vision_models = settings.vision_models
    settings.vision_models = ["deepseek-v4.1-flash-1214"]

    async def upload(conversation_id: str) -> None:
        response = await client.post(
            f"/api/v1/conversations/{conversation_id}/attachments/upload",
            files={"file": ("ikra.png", png, "image/png")},
            headers=owner["headers"],
        )
        assert response.status_code == 201, response.text

    try:
        vision_conv = await create_conversation(client, owner["headers"])
        await upload(vision_conv["id"])
        async with app.state.db.session_factory() as session:
            conversation = await session.get(Conversation, uuid.UUID(vision_conv["id"]))
            prepared = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="что это за икра?"),
                allowed_models=["deepseek-v4.1-flash-1214"],
                default_model="deepseek-v4.1-flash-1214",
            )
        user_messages = [item for item in prepared.context if item.role == "user"]
        assert user_messages[-1].images
        assert user_messages[-1].images[0].startswith("data:image/png;base64,")

        text_conv = await create_conversation(client, owner["headers"])
        await upload(text_conv["id"])
        async with app.state.db.session_factory() as session:
            conversation = await session.get(Conversation, uuid.UUID(text_conv["id"]))
            prepared_text = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="что это за икра?"),
                allowed_models=["test-model-2"],
                default_model="test-model-2",
            )
        assert any(
            "не поддерживает работу с изображениями" in item.content
            for item in prepared_text.context
        )
        assert not any(item.images for item in prepared_text.context)
    finally:
        settings.vision_models = previous_vision_models


async def test_flow_with_image_heals_stale_non_vision_model(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    """A Flow chat on an old text model switches to an allowed vision model on image input."""
    from app.models.chat import Conversation
    from app.schemas.chat import ChatRequest
    from app.services.chat import prepare_chat

    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    settings = app.state.settings
    previous_vision_models = settings.vision_models
    settings.vision_models = ["deepseek-v4.1-flash-1214"]
    try:
        created = await create_conversation(client, owner["headers"])
        upload = await client.post(
            f"/api/v1/conversations/{created['id']}/attachments/upload",
            files={"file": ("ikra.png", png, "image/png")},
            headers=owner["headers"],
        )
        assert upload.status_code == 201, upload.text
        async with app.state.db.session_factory() as session:
            conversation = await session.get(Conversation, uuid.UUID(created["id"]))
            conversation.mode = "flow"
            conversation.model = "deepseek-v4-flash-0731"
            await session.commit()
            prepared = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="что это за икра?"),
                allowed_models=["deepseek-v4.1-flash-1214"],
                default_model="deepseek-v4.1-flash-1214",
            )
            assert prepared.model == "deepseek-v4.1-flash-1214"
            await session.refresh(conversation)
            assert conversation.model == "deepseek-v4.1-flash-1214"
        user_messages = [item for item in prepared.context if item.role == "user"]
        assert user_messages[-1].images
        assert not any(
            "не поддерживает работу с изображениями" in item.content for item in prepared.context
        )
    finally:
        settings.vision_models = previous_vision_models


async def test_persistent_answer_repetition_is_bounded_and_flagged(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    """If the retry also loops, the saved answer contains one copy plus an explicit notice."""
    from sqlalchemy import select

    from app.models.chat import Conversation, Message
    from app.services.chat import PreparedChat, stream_reply

    conversation = await create_conversation(client, owner["headers"])

    class AlwaysRepeatingProvider:
        name = "test-always-repeat"

        def __init__(self) -> None:
            self.calls = 0

        async def stream(self, messages, model, tools=()):
            self.calls += 1
            for _ in range(40):
                yield ProviderChunk(text="Пишу. Приветствие. ", model=model)
            yield ProviderChunk(input_tokens=10, output_tokens=60, model=model)

    provider = AlwaysRepeatingProvider()
    async with app.state.db.session_factory() as session:
        row = await session.get(Conversation, uuid.UUID(str(conversation["id"])))
        prepared = PreparedChat(
            conversation_id=str(row.id),
            user_message_id="00000000-0000-0000-0000-000000000000",
            model="test-model",
            title="T",
            context=[],
        )
        events = [
            event
            async for event in stream_reply(
                session, provider, row, prepared, settings=app.state.settings
            )
        ]

    assert provider.calls == 2
    streamed = "".join(
        str(event.data.get("text") or "") for event in events if event.kind == "delta"
    )
    assert streamed.count("Пишу. Приветствие.") <= 6
    async with app.state.db.session_factory() as session:
        saved = await session.scalar(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(str(conversation["id"])))
            .where(Message.role == "assistant")
            .order_by(Message.sequence.desc())
            .limit(1)
        )
    assert saved is not None
    assert saved.content.count("Пишу. Приветствие.") == 1
    assert "модель начала повторяться" in saved.content


async def test_followup_turn_keeps_recent_image_without_reattachment(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    """«фото выше» without a new attachment still sends the previous image to vision."""
    import base64

    from app.models.chat import Conversation
    from app.schemas.chat import ChatRequest
    from app.services.chat import prepare_chat

    png_first = b"\x89PNG\r\n\x1a\n" + b"first-image-bytes"
    png_second = b"\x89PNG\r\n\x1a\n" + b"second-image-bytes"
    settings = app.state.settings
    previous_vision_models = settings.vision_models
    settings.vision_models = ["deepseek-v4.1-flash-1214"]
    try:
        created = await create_conversation(client, owner["headers"])

        async def upload(filename: str, data: bytes) -> None:
            response = await client.post(
                f"/api/v1/conversations/{created['id']}/attachments/upload",
                files={"file": (filename, data, "image/png")},
                headers=owner["headers"],
            )
            assert response.status_code == 201, response.text

        await upload("first.png", png_first)
        async with app.state.db.session_factory() as session:
            conversation = await session.get(Conversation, uuid.UUID(created["id"]))
            conversation.mode = "flow"
            await session.commit()
            first = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="что на фото?"),
                allowed_models=["deepseek-v4.1-flash-1214"],
                default_model="deepseek-v4.1-flash-1214",
            )
            first_user = [item for item in first.context if item.role == "user"][-1]
            assert len(first_user.images) == 1

            # Follow-up with no attachment: the previous message's image must
            # still be attached to the latest user turn.
            followup = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="что это за икра? фото выше"),
                allowed_models=["deepseek-v4.1-flash-1214"],
                default_model="deepseek-v4.1-flash-1214",
            )
            followup_user = [item for item in followup.context if item.role == "user"][-1]
            assert len(followup_user.images) == 1
            assert base64.b64encode(png_first).decode("ascii") in followup_user.images[0]

            # A fresh attachment on the new turn takes precedence over older ones.
            await upload("second.png", png_second)
            fresh = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content="а теперь это?"),
                allowed_models=["deepseek-v4.1-flash-1214"],
                default_model="deepseek-v4.1-flash-1214",
            )
            fresh_user = [item for item in fresh.context if item.role == "user"][-1]
            assert len(fresh_user.images) == 1
            assert base64.b64encode(png_second).decode("ascii") in fresh_user.images[0]
    finally:
        settings.vision_models = previous_vision_models


async def test_answer_constraint_violation_is_retried_once(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    """A format/constraint violation triggers one targeted regeneration."""
    from sqlalchemy import select

    from app.models.chat import Conversation, Message
    from app.services.chat import PreparedChat, stream_reply

    conversation = await create_conversation(client, owner["headers"])

    class ConstraintProvider:
        name = "test-constraints"

        def __init__(self) -> None:
            self.calls = 0
            self.messages_seen: list[list[ProviderMessage]] = []

        async def stream(self, messages, model, tools=()):
            self.calls += 1
            self.messages_seen.append(list(messages))
            if self.calls == 1:
                yield ProviderChunk(
                    text="Этот первый ответ содержит слишком много лишних слов и не подходит.",
                    model=model,
                    finish_reason="stop",
                )
            else:
                yield ProviderChunk(text="Готовый ответ из пяти слов.", model=model)
                yield ProviderChunk(
                    input_tokens=5,
                    output_tokens=5,
                    model=model,
                    finish_reason="stop",
                )

    provider = ConstraintProvider()
    prompt = "Напиши ответ объёмом 5–10 слов."
    async with app.state.db.session_factory() as session:
        row = await session.get(Conversation, uuid.UUID(str(conversation["id"])))
        prepared = PreparedChat(
            conversation_id=str(row.id),
            user_message_id="00000000-0000-0000-0000-000000000000",
            model="test-model",
            title="T",
            context=[ProviderMessage(role="user", content=prompt)],
        )
        events = [
            event
            async for event in stream_reply(
                session, provider, row, prepared, settings=app.state.settings
            )
        ]

    assert provider.calls == 2
    assert any(
        "не прошёл проверку ограничений" in item.content
        or "не прошел проверку ограничений" in item.content
        for message in provider.messages_seen[1]
        for item in [message]
        if item.role == "system"
    )
    assert any(event.kind == "replace" for event in events)
    async with app.state.db.session_factory() as session:
        saved = await session.scalar(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(str(conversation["id"])))
            .where(Message.role == "assistant")
            .order_by(Message.sequence.desc())
            .limit(1)
        )
    assert saved is not None
    assert saved.content == "Готовый ответ из пяти слов."


async def test_code_assert_failure_is_retried_via_sandbox(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    from sqlalchemy import select

    from app.models.chat import Conversation, Message
    from app.services.chat import PreparedChat, stream_reply

    conversation = await create_conversation(client, owner["headers"])
    settings = app.state.settings
    previous_sandbox_url = settings.sandbox_url
    settings.sandbox_url = ""

    bad_code = "```python\n" + "def f(x):\n    return x + 1\n" + "assert f(1) == 1\n" * 5 + "```"
    good_code = "```python\n" + "def f(x):\n    return x\n" + "assert f(1) == 1\n" * 5 + "```"

    class CodeProvider:
        name = "test-code-check"

        def __init__(self) -> None:
            self.calls = 0
            self.seen: list[list[ProviderMessage]] = []

        async def stream(self, messages, model, tools=()):
            self.calls += 1
            self.seen.append(list(messages))
            yield ProviderChunk(
                text=bad_code if self.calls == 1 else good_code,
                model=model,
                finish_reason="stop",
            )

    provider = CodeProvider()
    prompt = "Напиши на Python функцию f и 5 примеров assert."
    try:
        async with app.state.db.session_factory() as session:
            row = await session.get(Conversation, uuid.UUID(str(conversation["id"])))
            prepared = PreparedChat(
                conversation_id=str(row.id),
                user_message_id="00000000-0000-0000-0000-000000000000",
                model="test-model",
                title="T",
                context=[ProviderMessage(role="user", content=prompt)],
            )
            events = [
                event
                async for event in stream_reply(session, provider, row, prepared, settings=settings)
            ]
    finally:
        settings.sandbox_url = previous_sandbox_url

    assert provider.calls == 2
    assert any("проверка примеров assert не прошла" in item.content for item in provider.seen[1])
    assert any(event.kind == "replace" for event in events)
    async with app.state.db.session_factory() as session:
        saved = await session.scalar(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(str(conversation["id"])))
            .where(Message.role == "assistant")
            .order_by(Message.sequence.desc())
            .limit(1)
        )
    assert saved is not None
    assert saved.content == good_code
