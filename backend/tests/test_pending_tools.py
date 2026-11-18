"""Interactive confirmation of confirm-gated tool calls (1.45.0)."""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select

from app.models.chat import Conversation, Message
from app.models.user import User
from app.services.ai.base import ToolCall
from app.services.attachments import attach_file, get_or_create_attachments_project
from app.services.chat import _execute_tool_call, _resolve_skills
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file


async def _setup(app, owner: dict, name: str = "a.txt"):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await get_or_create_attachments_project(session, app.state.settings, user)
        conversation = Conversation(user_id=user.id, model="test-model", project_id=None)
        session.add(conversation)
        await session.flush()
        row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(b"data"),
            name,
            "text/plain",
            f"chat-{conversation.id}",
        )
        await attach_file(session, user, conversation, row.id, app.state.settings)
        await session.commit()
        return conversation.id, row.id


async def _pending_delete(app, owner: dict, conversation_id, name: str) -> uuid.UUID:
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        allowed = {skill.key: skill for skill in _resolve_skills(conversation, app.state.settings)}
        call = ToolCall(
            id="c1", name="delete_file", arguments=json.dumps({"name": name})
        )
        outcome = await _execute_tool_call(
            session, user, conversation, allowed, call, settings=app.state.settings
        )
        assert outcome.status == "pending"
        assert outcome.pending_tool_id is not None
        await session.commit()
        return outcome.pending_tool_id


async def test_confirm_tool_waits_then_approve_executes(app, owner, client) -> None:
    conversation_id, file_id = await _setup(app, owner)
    pending_id = await _pending_delete(app, owner, conversation_id, "a.txt")

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/pending-tools/{pending_id}/resolve",
        json={"approve": True},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"

    from app.models.workspace import WorkspaceFile

    async with app.state.db.session_factory() as session:
        assert await session.get(WorkspaceFile, file_id) is None
        note = await session.scalar(
            select(Message).where(
                Message.conversation_id == conversation_id, Message.role == "assistant"
            )
        )
        assert note is not None


async def test_confirm_tool_reject_keeps_file(app, owner, client) -> None:
    conversation_id, file_id = await _setup(app, owner, "b.txt")
    pending_id = await _pending_delete(app, owner, conversation_id, "b.txt")

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/pending-tools/{pending_id}/resolve",
        json={"approve": False},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"

    from app.models.workspace import WorkspaceFile

    async with app.state.db.session_factory() as session:
        assert await session.get(WorkspaceFile, file_id) is not None


async def test_resolve_foreign_pending_is_404(app, owner, client) -> None:
    from tests.conftest import register_second_user

    second = await register_second_user(client)
    conversation_id, _ = await _setup(app, owner)
    pending_id = await _pending_delete(app, owner, conversation_id, "a.txt")
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/pending-tools/{pending_id}/resolve",
        json={"approve": True},
        headers=second["headers"],
    )
    assert response.status_code == 404
