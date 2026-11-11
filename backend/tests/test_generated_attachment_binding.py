from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator

import httpx
from sqlalchemy import select

from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation, Message, MessageRole
from app.services.ai.base import (
    ProviderChunk,
    ProviderMessage,
    ProviderResult,
    ToolCall,
    ToolSpec,
)
from app.services.chat import _attachment_ids_from_payload, _bind_generated_attachments
from tests.test_attachments import attach, upload
from tests.test_projects import create_project, create_project_conversation
from tests.test_tool_loop import create_plain_conversation, stream_message


class ScriptedDocProvider:
    """Streams one doc_generate tool call, then a plain final answer."""

    name = "scripted-doc"

    def __init__(self, call: ToolCall) -> None:
        self._call = call

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:
        if not any(item.role == "tool" for item in messages):
            yield ProviderChunk(tool_calls=(self._call,), model=model)
        else:
            yield ProviderChunk(text="Файл готов.", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        raise AssertionError("complete is not used in the tool loop")


async def test_generated_attachment_binds_to_assistant_message(
    app, owner: dict, client: httpx.AsyncClient, tmp_path
) -> None:
    """A file created by a skill during the reply is bound to the assistant
    message, so the frontend never shows it as a free composer chip."""
    app.state.settings.workspace_dir = str(tmp_path / "workspace")
    conversation = await create_plain_conversation(client, owner["headers"])
    app.state.provider = ScriptedDocProvider(
        ToolCall(
            id="call-doc-1",
            name="doc_generate",
            arguments=json.dumps({"format": "docx", "title": "План", "content": "Раздел\n- пункт"}),
        )
    )

    events = await stream_message(client, owner["headers"], conversation["id"], "Создай документ")
    names = [name for name, _ in events]
    assert "error" not in names
    done = [data for name, data in events if name == "done"]
    assert len(done) == 1
    assistant_id = done[0]["message_id"]

    listed = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments",
        headers=owner["headers"],
    )
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1
    # Red before the fix: the generated attachment stayed unbound (message_id null).
    assert items[0]["message_id"] == assistant_id

    async with app.state.db.session_factory() as session:
        free = (
            (
                await session.execute(
                    select(ConversationAttachment).where(
                        ConversationAttachment.conversation_id == uuid.UUID(conversation["id"]),
                        ConversationAttachment.message_id.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert free == []


async def test_payload_attachment_id_extraction_is_robust() -> None:
    attachment_id = uuid.uuid4()
    assert _attachment_ids_from_payload(None) == ()
    assert _attachment_ids_from_payload({}) == ()
    assert _attachment_ids_from_payload({"summary": "no attachment"}) == ()
    assert _attachment_ids_from_payload({"attachment_id": None}) == ()
    assert _attachment_ids_from_payload({"attachment_id": "not-a-uuid"}) == ()
    assert _attachment_ids_from_payload({"attachment_id": 123}) == ()
    assert _attachment_ids_from_payload({"attachment_id": str(attachment_id)}) == (attachment_id,)
    assert _attachment_ids_from_payload({"attachment_id": attachment_id}) == (attachment_id,)


async def test_bind_generated_attachments_is_idempotent_and_scoped(
    app, owner: dict, client: httpx.AsyncClient
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    other_conversation = await create_project_conversation(client, owner["headers"], project["id"])

    file_one = await upload(client, owner["headers"], project["id"], name="one.txt")
    file_two = await upload(client, owner["headers"], project["id"], name="two.txt")
    file_three = await upload(client, owner["headers"], project["id"], name="three.txt")
    attachment_one = (
        await attach(client, owner["headers"], conversation["id"], file_one["id"])
    ).json()
    attachment_two = (
        await attach(client, owner["headers"], conversation["id"], file_two["id"])
    ).json()
    foreign_attachment = (
        await attach(client, owner["headers"], other_conversation["id"], file_three["id"])
    ).json()

    async with app.state.db.session_factory() as session:
        conversation_row = await session.get(Conversation, uuid.UUID(conversation["id"]))
        assert conversation_row is not None
        assistant = Message(
            conversation_id=conversation_row.id,
            sequence=1,
            role=MessageRole.assistant,
            content="answer",
        )
        other = Message(
            conversation_id=conversation_row.id,
            sequence=2,
            role=MessageRole.assistant,
            content="later answer",
        )
        session.add_all([assistant, other])
        await session.commit()
        await session.refresh(assistant)
        await session.refresh(other)

        ids = (uuid.UUID(attachment_one["id"]), uuid.UUID(attachment_two["id"]))
        # The same id twice must collapse into a single update.
        await _bind_generated_attachments(
            session, conversation_row, (ids[0], ids[0], ids[1]), assistant.id
        )

        rows = (
            (
                await session.execute(
                    select(ConversationAttachment).where(
                        ConversationAttachment.conversation_id == conversation_row.id
                    )
                )
            )
            .scalars()
            .all()
        )
        by_id = {row.id: row for row in rows}
        assert by_id[uuid.UUID(attachment_one["id"])].message_id == assistant.id
        assert by_id[uuid.UUID(attachment_two["id"])].message_id == assistant.id

        # Already bound rows are left untouched (a later target does not steal it).
        await _bind_generated_attachments(session, conversation_row, (ids[0],), other.id)
        refreshed = await session.get(ConversationAttachment, uuid.UUID(attachment_one["id"]))
        assert refreshed is not None
        assert refreshed.message_id == assistant.id

        # A free attachment of another conversation is out of scope.
        foreign_row = await session.get(ConversationAttachment, uuid.UUID(foreign_attachment["id"]))
        assert foreign_row is not None
        assert foreign_row.message_id is None
