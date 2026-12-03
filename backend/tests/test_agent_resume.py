"""Resume of a run after a tool confirmation decision (Stage 4.3)."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.agent_execution import AgentQueueItem, AgentRun, AgentToolCall
from app.models.chat import Conversation
from app.models.pending_tool import PendingTool
from app.models.user import User


async def _seed(
    app, owner, skill_key: str, arguments: dict, *, status: str = "pending"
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
