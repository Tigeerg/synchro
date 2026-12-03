"""Resume of a run after a tool confirmation decision (Stage 4.3)."""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy import select

from app.models.agent_execution import AgentQueueItem, AgentRun, AgentToolCall
from app.models.chat import Conversation, Message, MessageRole
from app.models.pending_tool import PendingTool
from app.models.user import User
from app.services.ai.base import ProviderChunk, ToolCall


async def _create_chat(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_real_confirmation_pauses_stream_and_resumes(app, client, owner) -> None:
    """The real tool loop must stop at a confirm skill, keep the run waiting and
    enqueue a continuation after approval (Stage 4.3)."""
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True
    chat = await _create_chat(client, owner["headers"])
    calls = {"n": 0}

    class ConfirmProvider:
        name = "confirm"

        async def stream(self, messages, model, tools=()):  # noqa: ANN001, ANN202
            calls["n"] += 1
            yield ProviderChunk(
                tool_calls=(
                    ToolCall(id="t1", name="create_project", arguments='{"name": "Resume"}'),
                ),
                model=model,
                finish_reason="tool_calls",
            )

    from app.services.chat import PreparedChat, stream_reply

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(chat["id"]))
        assert conversation is not None
        prepared = PreparedChat(
            conversation_id=chat["id"],
            user_message_id="00000000-0000-0000-0000-000000000000",
            model="test-model",
            title="T",
            context=[],
        )
        events = [
            event
            async for event in stream_reply(
                session,
                ConfirmProvider(),
                conversation,
                prepared,
                settings=app.state.settings,
                database=app.state.db,
            )
        ]

    assert any(event.kind == "done" for event in events), [
        (event.kind, event.data) for event in events
    ]
    assert calls["n"] == 1, "the loop must stop after a pending confirmation"

    async with app.state.db.session_factory() as session:
        run = await session.scalar(
            select(AgentRun)
            .where(AgentRun.conversation_id == uuid.UUID(chat["id"]))
            .order_by(AgentRun.created_at.desc())
        )
        assert run is not None
        assert run.status == "awaiting_confirmation"
        pending = await session.scalar(
            select(PendingTool).where(PendingTool.conversation_id == run.conversation_id)
        )
        assert pending is not None
        pending_id = pending.id

    response = await client.post(
        f"/api/v1/conversations/{chat['id']}/pending-tools/{pending_id}/resolve",
        json={"approve": True},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text

    async with app.state.db.session_factory() as session:
        continuation = await session.scalar(
            select(AgentQueueItem).where(AgentQueueItem.idempotency_key == f"resume-{pending_id}")
        )
        assert continuation is not None
        run = await session.scalar(
            select(AgentRun)
            .where(AgentRun.conversation_id == uuid.UUID(chat["id"]))
            .order_by(AgentRun.created_at.desc())
        )
        assert run is not None
        assert run.status == "done"


async def _seed(
    app, owner, skill_key: str, arguments: dict, *, status: str = "pending", branch_id=None
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, model="test-model")
        session.add(conversation)
        await session.flush()
        run = AgentRun(
            user_id=user.id,
            conversation_id=conversation.id,
            kind="chat",
            status="awaiting_confirmation",
            model="test-model",
            attempts=1,
            max_attempts=1,
            branch_id=branch_id,
        )
        session.add(run)
        await session.flush()
        pending = PendingTool(
            conversation_id=conversation.id,
            user_id=user.id,
            skill_key=skill_key,
            arguments=arguments,
            summary=f"{skill_key}: test",
            status=status,
        )
        session.add(pending)
        await session.flush()
        call = AgentToolCall(
            run_id=run.id,
            conversation_id=conversation.id,
            call_index=0,
            skill_key=skill_key,
            arguments=arguments,
            args_digest="digest",
            status="awaiting_confirmation",
            pending_tool_id=pending.id,
        )
        session.add(call)
        await session.commit()
        return conversation.id, run.id, pending.id, call.id


async def test_approved_confirmation_resumes_with_a_continuation(app, client, owner) -> None:
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True
    conversation_id, run_id, pending_id, _call_id = await _seed(
        app, owner, "create_project", {"name": "FromApproval"}
    )

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/pending-tools/{pending_id}/resolve",
        json={"approve": True},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text

    async with app.state.db.session_factory() as session:
        run = await session.get(AgentRun, run_id)
        assert run is not None
        assert run.status == "done"
        continuation = await session.scalar(
            select(AgentQueueItem).where(AgentQueueItem.idempotency_key == f"resume-{pending_id}")
        )
        assert continuation is not None
        assert continuation.conversation_id == conversation_id


async def test_resume_keeps_the_branch_context(app, client, owner) -> None:
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True
    from app.models.chat import ConversationBranch

    conversation_id, _run_id, pending_id, _call_id = await _seed(
        app, owner, "create_project", {"name": "InBranch"}
    )
    async with app.state.db.session_factory() as session:
        message = Message(
            conversation_id=conversation_id,
            sequence=1,
            role=MessageRole.user,
            content="ветка",
        )
        session.add(message)
        await session.flush()
        branch = ConversationBranch(
            conversation_id=conversation_id,
            parent_message_id=message.id,
            user_id=uuid.UUID(owner["user"]["id"]),
            title="B",
        )
        session.add(branch)
        await session.commit()
        branch_id = branch.id
        pending = await session.get(PendingTool, pending_id)
        assert pending is not None
        run = await session.scalar(
            select(AgentRun).where(AgentRun.conversation_id == conversation_id)
        )
        assert run is not None
        run.branch_id = branch_id
        await session.commit()

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/pending-tools/{pending_id}/resolve",
        json={"approve": True},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text

    async with app.state.db.session_factory() as session:
        continuation = await session.scalar(
            select(AgentQueueItem).where(AgentQueueItem.idempotency_key == f"resume-{pending_id}")
        )
        assert continuation is not None
        assert continuation.branch_id == branch_id


async def test_rejected_confirmation_fails_the_run(app, client, owner) -> None:
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True
    conversation_id, run_id, pending_id, _call_id = await _seed(
        app, owner, "create_project", {"name": "Rejected"}
    )

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/pending-tools/{pending_id}/resolve",
        json={"approve": False},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text

    async with app.state.db.session_factory() as session:
        run = await session.get(AgentRun, run_id)
        assert run is not None
        assert run.status == "failed"
        continuation = await session.scalar(
            select(AgentQueueItem).where(AgentQueueItem.idempotency_key == f"resume-{pending_id}")
        )
        assert continuation is None
