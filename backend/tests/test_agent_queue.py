"""Durable incoming queue and its executor (Stage 2.1)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select

from app.models.agent_execution import AgentQueueItem, AgentRun
from app.models.attachment import ConversationAttachment
from app.models.chat import Message
from app.models.user import User
from app.services import agent_queue
from app.services.attachments import get_or_create_attachments_project
from app.services.workspace import create_file


class _Stream:
    """Async-readable in-memory stream for create_file."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.offset = 0

    async def read(self, size: int = -1) -> bytes:
        if self.offset >= len(self.data):
            return b""
        if size is None or size < 0:
            size = len(self.data)
        chunk = self.data[self.offset : self.offset + size]
        self.offset += len(chunk)
        return chunk


def _enable(app) -> None:
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True


async def _create_chat(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _accept(
    client: httpx.AsyncClient, headers: dict, conversation_id: str, *, key: str | None = None
) -> httpx.Response:
    request_headers = dict(headers)
    if key is not None:
        request_headers["Idempotency-Key"] = key
    return await client.post(
        f"/api/v1/conversations/{conversation_id}/turns",
        json={"content": "Скажи привет"},
        headers=request_headers,
    )


async def test_turns_disabled_by_default(app, client, owner) -> None:
    chat = await _create_chat(client, owner["headers"])
    response = await _accept(client, owner["headers"], chat["id"])
    assert response.status_code == 404


async def test_enqueue_is_idempotent(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])

    first = await _accept(client, owner["headers"], chat["id"], key="turn-1")
    assert first.status_code == 202, first.text
    second = await _accept(client, owner["headers"], chat["id"], key="turn-1")
    assert second.status_code == 202, second.text

    assert first.json()["queue_item_id"] == second.json()["queue_item_id"]
    assert first.json()["queue_position"] == 1

    async with app.state.db.session_factory() as session:
        count = await session.scalar(
            select(func.count(AgentQueueItem.id)).where(
                AgentQueueItem.conversation_id == uuid.UUID(chat["id"])
            )
        )
    assert count == 1


async def test_process_next_runs_and_persists(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    accepted = await _accept(client, owner["headers"], chat["id"], key="run-1")
    assert accepted.status_code == 202, accepted.text
    item_id = uuid.UUID(accepted.json()["queue_item_id"])

    processed = await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider)
    assert processed is True
    assert (
        await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider)
        is False
    )

    async with app.state.db.session_factory() as session:
        item = await session.get(AgentQueueItem, item_id)
        assert item is not None
        assert item.status == "done"
        assert item.run_id is not None
        run = await session.get(AgentRun, item.run_id)
        assert run is not None
        assert run.status == "done"
        assistant = await session.scalar(
            select(Message).where(
                Message.conversation_id == uuid.UUID(chat["id"]),
                Message.role == "assistant",
            )
        )
        assert assistant is not None


async def test_cancel_before_run_stops_execution(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    accepted = await _accept(client, owner["headers"], chat["id"], key="cancel-1")
    item_id = accepted.json()["queue_item_id"]

    cancel = await client.post(
        f"/api/v1/conversations/{chat['id']}/turns/{item_id}/cancel",
        headers=owner["headers"],
    )
    assert cancel.status_code == 200, cancel.text
    assert cancel.json()["status"] == "cancelled"

    assert (
        await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider)
        is False
    )
    async with app.state.db.session_factory() as session:
        item = await session.get(AgentQueueItem, uuid.UUID(item_id))
        assert item is not None
        assert item.status == "cancelled"
        assistant = await session.scalar(
            select(func.count(Message.id)).where(
                Message.conversation_id == uuid.UUID(chat["id"]),
                Message.role == "assistant",
            )
        )
    assert assistant == 0


async def test_claim_is_exclusive(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    await _accept(client, owner["headers"], chat["id"], key="claim-1")

    async with app.state.db.session_factory() as session:
        first = await agent_queue.claim_next(session, executor_id="a")
        assert first is not None
        second = await agent_queue.claim_next(session, executor_id="b")
        assert second is None


async def test_idempotency_key_is_chat_scoped(app, client, owner) -> None:
    _enable(app)
    first_chat = await _create_chat(client, owner["headers"])
    second_chat = await _create_chat(client, owner["headers"])

    first = await _accept(client, owner["headers"], first_chat["id"], key="same-key")
    assert first.status_code == 202, first.text
    second = await _accept(client, owner["headers"], second_chat["id"], key="same-key")
    assert second.status_code == 409, second.text


async def test_claim_increments_attempts(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    accepted = await _accept(client, owner["headers"], chat["id"], key="attempt-1")
    item_id = uuid.UUID(accepted.json()["queue_item_id"])

    async with app.state.db.session_factory() as session:
        claimed = await agent_queue.claim_next(session, executor_id="a")
        assert claimed is not None

    async with app.state.db.session_factory() as session:
        item = await session.get(AgentQueueItem, item_id)
        assert item is not None
        assert item.attempts == 1
        assert item.status == "claimed"


async def test_reconcile_requeues_stale_claimed(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    accepted = await _accept(client, owner["headers"], chat["id"], key="stale-1")
    item_id = uuid.UUID(accepted.json()["queue_item_id"])

    async with app.state.db.session_factory() as session:
        item = await session.get(AgentQueueItem, item_id)
        assert item is not None
        item.status = "claimed"
        item.claimed_at = datetime.now(UTC) - timedelta(
            seconds=app.state.settings.agent_queue_stale_seconds + 60
        )
        item.attempts = 1
        await session.commit()
        changed = await agent_queue.reconcile_stale_queue(session, app.state.settings)
    assert changed == 1

    async with app.state.db.session_factory() as session:
        item = await session.get(AgentQueueItem, item_id)
        assert item is not None
        assert item.status == "queued"
        assert item.claimed_at is None


async def test_turns_accept_attachments_and_bind_them(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    conversation_id = uuid.UUID(chat["id"])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = await get_or_create_attachments_project(session, app.state.settings, user)
        file_row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"payload"),
            "note.txt",
            "text/plain",
            None,
        )
        attachment = ConversationAttachment(
            conversation_id=conversation_id,
            file_id=file_row.id,
            user_id=user.id,
        )
        session.add(attachment)
        await session.commit()
        attachment_id = attachment.id

    response = await client.post(
        f"/api/v1/conversations/{chat['id']}/turns",
        json={"content": "смотри файл", "attachment_ids": [str(attachment_id)]},
        headers=owner["headers"],
    )
    assert response.status_code == 202, response.text

    assert (
        await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider) is True
    )

    async with app.state.db.session_factory() as session:
        stored = await session.get(ConversationAttachment, attachment_id)
        assert stored is not None and stored.message_id is not None
        message = await session.get(Message, stored.message_id)
        assert message is not None
        assert message.content == "смотри файл"


async def test_flow_chat_uses_the_durable_queue(app, client, owner) -> None:
    _enable(app)
    flow = await client.get("/api/v1/flow", headers=owner["headers"])
    assert flow.status_code == 200, flow.text
    conversation_id = flow.json()["id"]

    accepted = await client.post(
        f"/api/v1/conversations/{conversation_id}/turns",
        json={"content": "Коротко: как дела?"},
        headers=owner["headers"],
    )
    assert accepted.status_code == 202, accepted.text

    assert (
        await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider) is True
    )
    async with app.state.db.session_factory() as session:
        assistant = await session.scalar(
            select(Message).where(
                Message.conversation_id == uuid.UUID(conversation_id),
                Message.role == "assistant",
            )
        )
        assert assistant is not None
