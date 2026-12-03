"""Acceptance probes turned into permanent regression tests.

Covers the four defects found by the independent execution review plus the
atomicity of usage accrual (Stage 2.2/3.1 review).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from app.models.agent_execution import AgentEvent, AgentQueueItem, AgentRun, AgentToolCall
from app.models.user import User
from app.services import agent_journal, agent_queue


async def _make_chat(client, headers: dict) -> uuid.UUID:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


def _enable(app) -> None:
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True


async def test_restart_must_not_requeue_unknown_side_effect(app, client, owner) -> None:
    _enable(app)
    chat_id = await _make_chat(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        run = AgentRun(
            user_id=uuid.UUID(owner["user"]["id"]),
            conversation_id=chat_id,
            status="running",
            model="test-model",
        )
        session.add(run)
        await session.flush()
        session.add(
            AgentToolCall(
                run_id=run.id,
                conversation_id=chat_id,
                skill_key="send_file",
                arguments={},
                args_digest="probe",
                status="executing",
            )
        )
        item = AgentQueueItem(
            user_id=run.user_id,
            conversation_id=chat_id,
            run_id=run.id,
            content="Perform external action",
            status="running",
            attempts=1,
            claimed_at=datetime.now(UTC) - timedelta(days=1),
        )
        session.add(item)
        await session.commit()
        await agent_journal.reconcile_orphaned_runs(session)
        await session.commit()
        await agent_queue.reconcile_stale_queue(session, app.state.settings)
        await session.refresh(item)
        assert item.status == "unknown", (
            "an unknown external outcome must not be requeued automatically"
        )


async def test_waiting_confirmation_must_block_next_turn(app, client, owner) -> None:
    _enable(app)
    chat_id = await _make_chat(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        session.add(
            AgentRun(
                user_id=uuid.UUID(owner["user"]["id"]),
                conversation_id=chat_id,
                status="awaiting_confirmation",
                model="test-model",
            )
        )
        session.add(
            AgentQueueItem(
                user_id=uuid.UUID(owner["user"]["id"]),
                conversation_id=chat_id,
                content="Next task",
                status="queued",
            )
        )
        await session.commit()
        claimed = await agent_queue.claim_next(session, executor_id="review")
        assert claimed is None, "the next turn must wait for the pending confirmation"


async def test_terminal_stream_must_replay_all_events(app, client, owner) -> None:
    chat_id = await _make_chat(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        run = AgentRun(
            user_id=uuid.UUID(owner["user"]["id"]),
            conversation_id=chat_id,
            status="done",
            model="test-model",
            last_seq=1001,
        )
        session.add(run)
        await session.flush()
        run_id = run.id
        session.add_all(
            [
                AgentEvent(run_id=run_id, seq=index, type="tool", payload={"index": index})
                for index in range(1, 1002)
            ]
        )
        await session.commit()
    response = await client.get(f"/api/v1/agent-runs/{run_id}/stream", headers=owner["headers"])
    assert response.status_code == 200, response.text
    assert response.text.count("id: ") == 1001, "terminal replay must not drop events"


async def test_queue_run_must_keep_usage_and_assistant_link(app, client, owner) -> None:
    _enable(app)
    chat_id = await _make_chat(client, owner["headers"])
    accepted = await client.post(
        f"/api/v1/conversations/{chat_id}/turns",
        json={"content": "Hello"},
        headers=owner["headers"],
    )
    assert accepted.status_code == 202, accepted.text
    await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider)
    async with app.state.db.session_factory() as session:
        item = await session.get(AgentQueueItem, uuid.UUID(accepted.json()["queue_item_id"]))
        assert item is not None and item.run_id is not None
        run = await session.get(AgentRun, item.run_id)
        assert run is not None
        assert run.assistant_message_id is not None
        assert run.output_tokens > 0


async def test_usage_recorded_once_and_not_lost(app, client, owner) -> None:
    """Usage is recorded exactly once, in the same transaction as the totals."""
    from app.models.chat import Conversation
    from app.services.agent_journal import finish_run, start_run

    chat_id = await _make_chat(client, owner["headers"])
    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, chat_id)
        user = await session.get(User, user_id)
        assert conversation is not None and user is not None
        baseline = user.total_output_tokens
        run_id = await start_run(session, conversation, user=user, kind="chat", model="test-model")
        await finish_run(
            session, run_id, status="done", input_tokens=7, output_tokens=3, cost_rub=0.01
        )
        await finish_run(
            session, run_id, status="done", input_tokens=7, output_tokens=3, cost_rub=0.01
        )
        await session.refresh(user)
        stored = await session.get(AgentRun, run_id)
        assert stored is not None
        assert stored.usage_recorded is True
        assert user.total_output_tokens == baseline + 3
