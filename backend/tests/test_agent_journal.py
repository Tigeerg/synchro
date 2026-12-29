"""Agent execution journal (Stage 1.1): runs, steps, calls, history, unknown."""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy import func, select

from app.models.agent_execution import (
    AgentRun,
    AgentStep,
    AgentToolCall,
    AgentToolResult,
)
from app.models.chat import Conversation, ConversationBranch, Message, MessageRole
from app.models.user import User
from app.services.agent_journal import (
    finish_run,
    history_for_model,
    read_result_range,
    reconcile_orphaned_runs,
    record_call_proposed,
    record_call_result,
    start_run,
)
from app.services.ai.base import ProviderChunk


def _enable(app) -> None:
    app.state.settings.agent_journal_enabled = True


async def _create_project_chat(client: httpx.AsyncClient, headers: dict) -> dict:
    project = await client.post(
        "/api/v1/projects",
        json={"name": "Journal project", "preset_key": "personal_assistant"},
        headers=headers,
    )
    assert project.status_code == 201, project.text
    project_body = project.json()
    response = await client.post(
        "/api/v1/conversations",
        json={
            "model": "test-model",
            "project_id": project_body["id"],
            "preset_key": project_body["preset_key"],
            "agent_key": project_body["default_agent_key"],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _create_chat(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _stream(client: httpx.AsyncClient, headers: dict, conversation_id: str) -> int:
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/stream",
        json={"content": "Какое сейчас время?"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.status_code


async def test_journal_records_run_step_and_tool_call(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    await _stream(client, owner["headers"], chat["id"])

    async with app.state.db.session_factory() as session:
        runs = list(
            await session.scalars(
                select(AgentRun).where(AgentRun.conversation_id == uuid.UUID(chat["id"]))
            )
        )
        assert len(runs) == 1
        run = runs[0]
        assert run.status == "done"
        assert run.kind == "chat"
        assert run.assistant_message_id is not None
        assert run.finished_at is not None
        assert run.partial_text is None

        steps = list(await session.scalars(select(AgentStep).where(AgentStep.run_id == run.id)))
        assert steps
        assert all(step.status == "done" for step in steps)

        calls = list(
            await session.scalars(select(AgentToolCall).where(AgentToolCall.run_id == run.id))
        )
        time_call = next(call for call in calls if call.skill_key == "get_current_time")
        assert time_call.status == "ok"
        assert time_call.args_digest
        assert time_call.result_preview
        assert time_call.finished_at is not None
        # Exactly one journal row per invocation, and intention precedes result.
        assert sum(1 for call in calls if call.skill_key == "get_current_time") == 1
        assert time_call.started_at is not None
        assert time_call.started_at <= time_call.finished_at


async def test_run_is_unknown_when_the_stream_is_closed_early(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    conversation_id = uuid.UUID(chat["id"])

    from app.services.chat import PreparedChat, stream_reply

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        prepared = PreparedChat(
            conversation_id=str(conversation_id),
            user_message_id="00000000-0000-0000-0000-000000000000",
            model="test-model",
            title="T",
            context=[],
        )
        generator = stream_reply(
            session,
            app.state.provider,
            conversation,
            prepared,
            settings=app.state.settings,
            database=app.state.db,
        )
        first = await generator.__anext__()
        assert first.kind == "meta"
        await generator.aclose()

    async with app.state.db.session_factory() as session:
        run = await session.scalar(
            select(AgentRun)
            .where(AgentRun.conversation_id == conversation_id)
            .order_by(AgentRun.created_at.desc())
        )
        assert run is not None
        assert run.status == "unknown"


async def test_pending_rejection_closes_the_journal_call(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    conversation_id = uuid.UUID(chat["id"])
    user_id = uuid.UUID(owner["user"]["id"])

    from app.models.pending_tool import PendingTool

    async with app.state.db.session_factory() as session:
        run = AgentRun(
            user_id=user_id,
            conversation_id=conversation_id,
            kind="chat",
            status="awaiting_confirmation",
            model="test-model",
            attempts=1,
            max_attempts=1,
        )
        session.add(run)
        await session.flush()
        pending = PendingTool(
            conversation_id=conversation_id,
            user_id=user_id,
            skill_key="git_commit",
            arguments={},
            summary="git_commit: commit",
        )
        session.add(pending)
        await session.flush()
        call = AgentToolCall(
            run_id=run.id,
            conversation_id=conversation_id,
            call_index=0,
            skill_key="git_commit",
            arguments={},
            args_digest="d",
            status="awaiting_confirmation",
            pending_tool_id=pending.id,
        )
        session.add(call)
        await session.commit()
        pending_id, call_id = pending.id, call.id

    response = await client.post(
        f"/api/v1/conversations/{chat['id']}/pending-tools/{pending_id}/resolve",
        json={"approve": False},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text

    async with app.state.db.session_factory() as session:
        closed = await session.get(AgentToolCall, call_id)
        assert closed is not None
        assert closed.status == "rejected"
        assert closed.finished_at is not None


async def test_partial_answer_is_checkpointed(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    conversation_id = uuid.UUID(chat["id"])

    class BigProvider:
        name = "big"

        async def stream(self, messages, model, tools=()):  # noqa: ANN001, ANN202
            yield ProviderChunk(text="A" * 250, model=model)
            yield ProviderChunk(text="B" * 250, model=model, finish_reason="stop")

    from app.services.chat import PreparedChat, stream_reply

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        prepared = PreparedChat(
            conversation_id=str(conversation_id),
            user_message_id="00000000-0000-0000-0000-000000000000",
            model="test-model",
            title="T",
            context=[],
        )
        generator = stream_reply(
            session,
            BigProvider(),
            conversation,
            prepared,
            settings=app.state.settings,
            database=app.state.db,
        )
        async for event in generator:
            if event.kind == "delta":
                break
        await generator.aclose()

    async with app.state.db.session_factory() as session:
        run = await session.scalar(
            select(AgentRun)
            .where(AgentRun.conversation_id == conversation_id)
            .order_by(AgentRun.created_at.desc())
        )
        assert run is not None
        assert run.status == "unknown"
        assert run.partial_text is not None
        assert len(run.partial_text) >= 200


async def test_usage_is_recorded_once(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    conversation_id = uuid.UUID(chat["id"])
    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        user = await session.get(User, user_id)
        assert user is not None and conversation is not None
        run_id = await start_run(session, conversation, user=user, kind="chat", model="test-model")
        await finish_run(
            session, run_id, status="done", input_tokens=10, output_tokens=5, cost_rub=0.25
        )
        # A second finish (retry / duplicate) must not accrue again.
        await finish_run(
            session, run_id, status="done", input_tokens=10, output_tokens=5, cost_rub=0.25
        )
        await session.refresh(user)
        run = await session.get(AgentRun, run_id)
        assert run is not None
        assert run.usage_recorded is True
        assert run.output_tokens == 5
        assert float(user.total_cost_rub) == 0.25


async def test_prepare_chat_does_not_inject_synchro_journal_history(app, client, owner) -> None:
    _enable(app)
    chat = await _create_project_chat(client, owner["headers"])
    await _stream(client, owner["headers"], chat["id"])

    from app.schemas.chat import ChatRequest
    from app.services.chat import prepare_chat

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(chat["id"]))
        assert conversation is not None
        prepared = await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="а теперь ещё раз"),
        )

    system_texts = [message.content for message in prepared.context if message.role == "system"]
    assert not any("История инструментов" in text for text in system_texts)
    assert system_texts and system_texts[0]


async def test_journal_disabled_writes_nothing(app, client, owner) -> None:
    chat = await _create_chat(client, owner["headers"])
    await _stream(client, owner["headers"], chat["id"])

    async with app.state.db.session_factory() as session:
        count = await session.scalar(
            select(func.count(AgentRun.id)).where(AgentRun.conversation_id == uuid.UUID(chat["id"]))
        )
    assert count == 0


async def _seed_call(
    app,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    skill: str,
    result: str,
) -> uuid.UUID:
    async with app.state.db.session_factory() as session:
        run = AgentRun(
            user_id=user_id,
            conversation_id=conversation_id,
            branch_id=branch_id,
            kind="branch" if branch_id else "chat",
            status="done",
            model="test-model",
            attempts=1,
            max_attempts=1,
        )
        session.add(run)
        await session.flush()
        session.add(
            AgentToolCall(
                run_id=run.id,
                conversation_id=conversation_id,
                branch_id=branch_id,
                call_index=0,
                skill_key=skill,
                arguments={"query": skill},
                args_digest="digest",
                status="ok",
                result_preview=result,
            )
        )
        await session.commit()
        return run.id


async def test_history_is_branch_scoped(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    user_id = uuid.UUID(owner["user"]["id"])
    conversation_id = uuid.UUID(chat["id"])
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
            user_id=user_id,
            title="B",
        )
        session.add(branch)
        await session.commit()
        branch_id = branch.id

    await _seed_call(
        app,
        conversation_id,
        user_id,
        branch_id=None,
        skill="main_skill",
        result="main result",
    )
    await _seed_call(
        app,
        conversation_id,
        user_id,
        branch_id=branch_id,
        skill="branch_skill",
        result="branch result",
    )

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        main = await history_for_model(
            session, conversation, branch_id=None, limit=8, preview_chars=2000
        )
        branch_text = await history_for_model(
            session, conversation, branch_id=branch_id, limit=8, preview_chars=2000
        )

    assert main is not None and "main_skill" in main and "main result" in main
    assert "branch_skill" not in main
    assert branch_text is not None and "branch_skill" in branch_text
    assert "branch result" in branch_text
    assert "main_skill" not in branch_text


async def test_reconcile_marks_orphans_unknown(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    user_id = uuid.UUID(owner["user"]["id"])
    conversation_id = uuid.UUID(chat["id"])

    async with app.state.db.session_factory() as session:
        run = AgentRun(
            user_id=user_id,
            conversation_id=conversation_id,
            kind="chat",
            status="running",
            model="test-model",
            attempts=1,
            max_attempts=1,
        )
        session.add(run)
        await session.flush()
        executing = AgentToolCall(
            run_id=run.id,
            conversation_id=conversation_id,
            call_index=0,
            skill_key="ssh_run",
            arguments={"command": "ls"},
            args_digest="d",
            status="executing",
        )
        waiting = AgentToolCall(
            run_id=run.id,
            conversation_id=conversation_id,
            call_index=1,
            skill_key="git_commit",
            arguments={},
            args_digest="d",
            status="awaiting_confirmation",
        )
        session.add_all([executing, waiting])
        await session.commit()
        run_id, executing_id, waiting_id = run.id, executing.id, waiting.id

    async with app.state.db.session_factory() as session:
        runs, calls = await reconcile_orphaned_runs(session)
        await session.commit()
    assert runs == 1
    assert calls == 1

    async with app.state.db.session_factory() as session:
        assert (await session.get(AgentRun, run_id)).status == "unknown"
        assert (await session.get(AgentToolCall, executing_id)).status == "unknown"
        assert (await session.get(AgentToolCall, waiting_id)).status == "awaiting_confirmation"


async def test_large_result_is_stored_by_reference(app, client, owner) -> None:
    _enable(app)
    app.state.settings.agent_journal_result_chars = 16
    app.state.settings.agent_journal_preview_chars = 8
    chat = await _create_chat(client, owner["headers"])
    user_id = uuid.UUID(owner["user"]["id"])
    conversation_id = uuid.UUID(chat["id"])

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        user = await session.get(User, user_id)
        run_id = await start_run(session, conversation, user=user, kind="chat", model="test-model")
        call_id = await record_call_proposed(
            session,
            run_id=run_id,
            step_id=None,
            conversation=conversation,
            branch_id=None,
            call_index=0,
            provider_call_id="call-1",
            skill_key="web_search",
            arguments={"query": "long"},
        )
        await record_call_result(
            session,
            call_id,
            settings=app.state.settings,
            user_id=user_id,
            status="ok",
            result="R" * 200,
        )
        await finish_run(session, run_id, status="done")
        assert call_id is not None
        call = await session.get(AgentToolCall, call_id)
        assert call is not None
        assert call.result_preview is not None
        assert len(call.result_preview) <= 8
        stored = await session.scalar(
            select(AgentToolResult).where(AgentToolResult.tool_call_id == call_id)
        )
        assert stored is not None
        assert stored.size == 200
        assert stored.storage_key

        chunk = await read_result_range(app.state.settings, stored.storage_key, offset=0, limit=10)
        assert chunk == "R" * 10
