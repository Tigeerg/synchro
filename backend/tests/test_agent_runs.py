"""Run state and ordered event stream (Stage 3.1)."""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy import select

from app.models.agent_execution import AgentQueueItem, AgentRun, AgentToolCall
from app.models.chat import Message, MessageRole
from app.services import agent_journal, agent_queue
from tests.conftest import register_second_user


def _enable(app) -> None:
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True


async def _create_project_chat(client: httpx.AsyncClient, headers: dict) -> dict:
    project = await client.post(
        "/api/v1/projects",
        json={"name": "Runs project", "preset_key": "personal_assistant"},
        headers=headers,
    )
    assert project.status_code == 201, project.text
    body = project.json()
    response = await client.post(
        "/api/v1/conversations",
        json={
            "model": "test-model",
            "project_id": body["id"],
            "preset_key": body["preset_key"],
            "agent_key": body["default_agent_key"],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _stream(client: httpx.AsyncClient, headers: dict, conversation_id: str) -> None:
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/stream",
        json={"content": "Какое сейчас время?"},
        headers=headers,
    )
    assert response.status_code == 200, response.text


async def _latest_run(app, conversation_id: str) -> uuid.UUID:
    async with app.state.db.session_factory() as session:
        run = await session.scalar(
            select(AgentRun)
            .where(AgentRun.conversation_id == uuid.UUID(conversation_id))
            .order_by(AgentRun.created_at.desc())
        )
        assert run is not None
        return run.id


async def test_run_state_and_ordered_events(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    await _stream(client, owner["headers"], chat["id"])
    run_id = await _latest_run(app, chat["id"])

    state = await client.get(f"/api/v1/agent-runs/{run_id}", headers=owner["headers"])
    assert state.status_code == 200, state.text
    assert state.json()["status"] == "done"
    assert state.json()["last_seq"] >= 2

    events = await client.get(f"/api/v1/agent-runs/{run_id}/events", headers=owner["headers"])
    assert events.status_code == 200, events.text
    body = events.json()
    seqs = [item["seq"] for item in body]
    assert seqs == sorted(seqs)
    types = [item["type"] for item in body]
    assert "tool" in types
    assert "done" in types

    resumed = await client.get(
        f"/api/v1/agent-runs/{run_id}/events?after={seqs[0]}",
        headers=owner["headers"],
    )
    assert resumed.status_code == 200, resumed.text
    assert all(item["seq"] > seqs[0] for item in resumed.json())


async def test_run_is_owner_scoped(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    await _stream(client, owner["headers"], chat["id"])
    run_id = await _latest_run(app, chat["id"])

    second = await register_second_user(client)
    response = await client.get(f"/api/v1/agent-runs/{run_id}", headers=second["headers"])
    assert response.status_code == 404


async def test_subagent_run_is_journaled(app, client, owner) -> None:
    app.state.settings.agent_journal_enabled = True
    chat = await _create_project_chat(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        session.add(
            Message(
                conversation_id=uuid.UUID(chat["id"]),
                sequence=1,
                role=MessageRole.user,
                content="Сделай подзадачу",
            )
        )
        await session.commit()

    response = await client.post(
        f"/api/v1/conversations/{chat['id']}/subagents/stream",
        json={"task": "Сделай подзадачу", "role": "curator"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text

    async with app.state.db.session_factory() as session:
        run = await session.scalar(
            select(AgentRun)
            .where(
                AgentRun.conversation_id == uuid.UUID(chat["id"]),
                AgentRun.kind == "subagent",
            )
            .order_by(AgentRun.created_at.desc())
        )
        assert run is not None
        assert run.status == "done"
        assert run.branch_id is not None
        events = await agent_journal.list_events(session, run.id)
        assert any(event.type == "role" for event in events)


async def test_active_run_is_discoverable_without_local_state(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    url = f"/api/v1/conversations/{chat['id']}/active-run"

    empty = await client.get(url, headers=owner["headers"])
    assert empty.status_code == 200, empty.text
    assert empty.json()["run_id"] is None

    accepted = await client.post(
        f"/api/v1/conversations/{chat['id']}/turns",
        json={"content": "Hello"},
        headers=owner["headers"],
    )
    assert accepted.status_code == 202, accepted.text

    queued = await client.get(url, headers=owner["headers"])
    assert queued.status_code == 200, queued.text
    assert queued.json()["queue_item_id"] == accepted.json()["queue_item_id"]
    assert queued.json()["status"] == "queued"

    await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider)
    finished = await client.get(url, headers=owner["headers"])
    assert finished.status_code == 200, finished.text
    assert finished.json()["run_id"] is None


async def test_cancel_run_cancels_its_queue_item(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    conversation_id = uuid.UUID(chat["id"])
    async with app.state.db.session_factory() as session:
        run = AgentRun(
            user_id=uuid.UUID(owner["user"]["id"]),
            conversation_id=conversation_id,
            kind="chat",
            status="running",
            model="test-model",
        )
        session.add(run)
        await session.flush()
        item = AgentQueueItem(
            user_id=run.user_id,
            conversation_id=conversation_id,
            run_id=run.id,
            content="long task",
            status="running",
        )
        session.add(item)
        await session.commit()
        run_id, item_id = run.id, item.id

    response = await client.post(f"/api/v1/agent-runs/{run_id}/cancel", headers=owner["headers"])
    assert response.status_code == 200, response.text
    assert response.json()["cancelled"] is True

    async with app.state.db.session_factory() as session:
        stored_run = await session.get(AgentRun, run_id)
        stored_item = await session.get(AgentQueueItem, item_id)
        assert stored_run is not None and stored_run.cancel_requested_at is not None
        assert stored_item is not None and stored_item.status == "cancelled"


async def test_cancel_terminal_run_is_a_noop(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        run = AgentRun(
            user_id=uuid.UUID(owner["user"]["id"]),
            conversation_id=uuid.UUID(chat["id"]),
            kind="chat",
            status="done",
            model="test-model",
        )
        session.add(run)
        await session.commit()
        run_id = run.id

    response = await client.post(f"/api/v1/agent-runs/{run_id}/cancel", headers=owner["headers"])
    assert response.status_code == 200, response.text
    assert response.json()["cancelled"] is False


async def test_cancel_run_is_owner_scoped(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        run = AgentRun(
            user_id=uuid.UUID(owner["user"]["id"]),
            conversation_id=uuid.UUID(chat["id"]),
            kind="chat",
            status="running",
            model="test-model",
        )
        session.add(run)
        await session.commit()
        run_id = run.id

    second = await register_second_user(client)
    response = await client.post(f"/api/v1/agent-runs/{run_id}/cancel", headers=second["headers"])
    assert response.status_code == 404


async def test_cancel_awaiting_run_rejects_pending_and_frees_chat(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    conversation_id = uuid.UUID(chat["id"])
    from app.models.pending_tool import PendingTool

    async with app.state.db.session_factory() as session:
        run = AgentRun(
            user_id=uuid.UUID(owner["user"]["id"]),
            conversation_id=conversation_id,
            kind="chat",
            status="awaiting_confirmation",
            model="test-model",
        )
        session.add(run)
        await session.flush()
        pending = PendingTool(
            conversation_id=conversation_id,
            user_id=run.user_id,
            skill_key="create_project",
            arguments={},
            summary="wait",
        )
        session.add(pending)
        await session.flush()
        call = AgentToolCall(
            run_id=run.id,
            conversation_id=conversation_id,
            call_index=0,
            skill_key="create_project",
            arguments={},
            args_digest="d",
            status="awaiting_confirmation",
            pending_tool_id=pending.id,
        )
        session.add(call)
        session.add(
            AgentQueueItem(
                user_id=run.user_id,
                conversation_id=conversation_id,
                content="next task",
                status="queued",
            )
        )
        await session.commit()
        run_id, pending_id, call_id = run.id, pending.id, call.id

    response = await client.post(f"/api/v1/agent-runs/{run_id}/cancel", headers=owner["headers"])
    assert response.status_code == 200, response.text
    assert response.json()["cancelled"] is True

    async with app.state.db.session_factory() as session:
        stored_run = await session.get(AgentRun, run_id)
        stored_pending = await session.get(PendingTool, pending_id)
        stored_call = await session.get(AgentToolCall, call_id)
        assert stored_run is not None and stored_run.status == "cancelled"
        assert stored_pending is not None and stored_pending.status == "rejected"
        # The journal row is closed with the reason, not left "awaiting".
        assert stored_call is not None and stored_call.status == "rejected"
        assert stored_call.error
        # The chat is no longer blocked: the next queued task is claimable.
        claimed = await agent_queue.claim_next(session, executor_id="review")
        assert claimed is not None

    # An executing action is not revoked: cancelling then is a no-op.
    async with app.state.db.session_factory() as session:
        run2 = AgentRun(
            user_id=uuid.UUID(owner["user"]["id"]),
            conversation_id=conversation_id,
            kind="chat",
            status="awaiting_confirmation",
            model="test-model",
        )
        session.add(run2)
        await session.flush()
        pending2 = PendingTool(
            conversation_id=conversation_id,
            user_id=run2.user_id,
            skill_key="create_project",
            arguments={},
            summary="running",
            status="executing",
        )
        session.add(pending2)
        await session.flush()
        session.add(
            AgentToolCall(
                run_id=run2.id,
                conversation_id=conversation_id,
                call_index=0,
                skill_key="create_project",
                arguments={},
                args_digest="d2",
                status="awaiting_confirmation",
                pending_tool_id=pending2.id,
            )
        )
        await session.commit()
        run2_id, pending2_id = run2.id, pending2.id

    refused = await client.post(f"/api/v1/agent-runs/{run2_id}/cancel", headers=owner["headers"])
    assert refused.status_code == 200, refused.text
    assert refused.json()["cancelled"] is False
    async with app.state.db.session_factory() as session:
        stored_pending2 = await session.get(PendingTool, pending2_id)
        assert stored_pending2 is not None and stored_pending2.status == "executing"


async def test_event_stream_replays_and_closes(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    await _stream(client, owner["headers"], chat["id"])
    run_id = await _latest_run(app, chat["id"])

    response = await client.get(f"/api/v1/agent-runs/{run_id}/stream", headers=owner["headers"])
    assert response.status_code == 200, response.text
    assert "id: " in response.text
    assert "event: done" in response.text
