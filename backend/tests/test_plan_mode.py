"""Plan/Act mode (stage 9): plan first, read-only guard and approval."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator

import httpx
from sqlalchemy import func, select

from app.models.agent_execution import AgentQueueItem, AgentToolCall
from app.models.chat import Conversation
from app.models.note import Note
from app.models.pending_tool import PendingTool
from app.models.task import Task
from app.models.tool_run import ToolRun
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.chat import ChatRequest
from app.services import agent_queue
from app.services.ai.base import (
    ProviderChunk,
    ProviderMessage,
    ProviderResult,
    ToolCall,
    ToolSpec,
)
from app.services.attachments import get_or_create_attachments_project
from app.services.chat import (
    PLAN_MODE_HEADER,
    PLAN_MODE_INSTRUCTION,
    PLAN_MODE_READ_ONLY_SKILLS,
    _execute_tool_call,
    prepare_chat,
)
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file
from app.skills.registry import load_skills


def _parse_sse(text: str) -> list[tuple[str, dict]]:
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


class ScriptedProvider:
    name = "scripted"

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
            yield ProviderChunk(text="Готово: инструмент обработан.", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        return ProviderResult(
            text="Title",
            input_tokens=1,
            output_tokens=1,
            cost_rub=0.0,
            model=model,
        )


async def _create_plain_conversation(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _patch_plan_mode(
    client: httpx.AsyncClient, headers: dict, conversation_id: str, value: bool
) -> dict:
    response = await client.patch(
        f"/api/v1/conversations/{conversation_id}",
        json={"plan_mode": value},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _system_context(app, conversation_id: str) -> list[str]:
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        prepared = await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="hello"),
            allowed_models=["test-model"],
            default_model="test-model",
        )
        return [m.content for m in prepared.context if m.role == "system"]


async def test_plan_mode_toggles_and_persists_via_patch(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await _create_plain_conversation(client, owner["headers"])
    assert conversation["plan_mode"] is False

    updated = await _patch_plan_mode(client, owner["headers"], conversation["id"], True)
    assert updated["plan_mode"] is True

    fetched = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["plan_mode"] is True

    turned_off = await _patch_plan_mode(client, owner["headers"], conversation["id"], False)
    assert turned_off["plan_mode"] is False


async def test_plan_mode_instruction_injected_into_context(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    conversation = await _create_plain_conversation(client, owner["headers"])

    off_system = await _system_context(app, conversation["id"])
    assert not any(PLAN_MODE_HEADER in text for text in off_system)

    await _patch_plan_mode(client, owner["headers"], conversation["id"], True)
    on_system = await _system_context(app, conversation["id"])
    blocks = [text for text in on_system if PLAN_MODE_HEADER in text]
    assert blocks
    instruction = blocks[0]
    assert PLAN_MODE_INSTRUCTION in instruction
    for marker in (
        "только чтением",
        "пошаговый план",
        "update_plan",
        "не выполняй изменяющие действия",
        "до утверждения",
        "кратко опиши",
        "остановись",
    ):
        assert marker in instruction, marker


async def test_plain_chat_in_plan_mode_offers_update_plan(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch
) -> None:
    from app.services.chat import _resolve_skills

    conversation = await _patch_plan_mode(
        client,
        owner["headers"],
        (await _create_plain_conversation(client, owner["headers"]))["id"],
        True,
    )
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, uuid.UUID(conversation["id"]))
        assert conv is not None
        keys = {skill.key for skill in _resolve_skills(conv, app.state.settings)}
    assert "update_plan" in keys


async def test_plan_mode_allows_read_only_skills_and_blocks_mutations(app, client, owner) -> None:
    unknown = "00000000-0000-0000-0000-000000000000"
    assert unknown not in PLAN_MODE_READ_ONLY_SKILLS
    for key in (
        "search_documents",
        "read_lines",
        "update_plan",
        "list_files",
        "doc_read",
        "spreadsheet_read",
    ):
        assert key in PLAN_MODE_READ_ONLY_SKILLS

    conversation = await _create_plain_conversation(client, owner["headers"])
    await _patch_plan_mode(client, owner["headers"], conversation["id"], True)

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conv = await session.get(Conversation, uuid.UUID(conversation["id"]))
        assert conv is not None
        hidden = await get_or_create_attachments_project(session, app.state.settings, user)
        file_row = await create_file(
            session,
            user,
            hidden,
            app.state.settings,
            _BytesStream(b"line1\nline2"),
            "notes.txt",
            "text/plain",
            f"chat-{conv.id}",
        )
        file_row.extracted_text = "line1\nline2"
        file_row.anonymized_text = "line1\nline2"
        await session.commit()
        allowed = {skill.key: skill for skill in load_skills()}

        read = await _execute_tool_call(
            session,
            user,
            conv,
            allowed,
            ToolCall(id="r1", name="read_lines", arguments='{"path": "notes.txt"}'),
            settings=app.state.settings,
        )
        assert read.status == "ok", read.content
        assert "line1" in read.content

        searched = await _execute_tool_call(
            session,
            user,
            conv,
            allowed,
            ToolCall(id="r2", name="search_documents", arguments='{"query": "line1"}'),
            settings=app.state.settings,
        )
        assert searched.status == "ok", searched.content

        planned = await _execute_tool_call(
            session,
            user,
            conv,
            allowed,
            ToolCall(
                id="r3",
                name="update_plan",
                arguments=json.dumps(
                    {
                        "steps": [
                            {"text": "Read materials", "status": "in_progress"},
                            {"text": "Apply changes", "status": "pending"},
                        ]
                    }
                ),
            ),
            settings=app.state.settings,
        )
        assert planned.status == "ok", planned.content
        await session.refresh(conv)
        assert [step["text"] for step in (conv.plan or [])] == [
            "Read materials",
            "Apply changes",
        ]

        # Even an auto-approve policy or confirm argument cannot bypass plan mode.
        previous_auto = list(app.state.settings.auto_approve_skills or [])
        app.state.settings.auto_approve_skills = [
            "doc_edit",
            "spreadsheet_edit",
            "create_task",
            "doc_generate",
            "run_python",
            "generate_image",
        ]
        blocked_names = (
            "doc_edit",
            "spreadsheet_edit",
            "create_task",
            "create_note",
            "doc_generate",
            "run_python",
            "generate_image",
        )
        runs_before = (
            await session.scalar(
                select(func.count(ToolRun.id)).where(ToolRun.conversation_id == conv.id)
            )
            or 0
        )
        try:
            for index, name in enumerate(blocked_names):
                outcome = await _execute_tool_call(
                    session,
                    user,
                    conv,
                    allowed,
                    ToolCall(
                        id=f"blocked-{index}",
                        name=name,
                        arguments='{"confirm": true, "title": "x", "prompt": "x"}',
                    ),
                    settings=app.state.settings,
                )
                assert outcome.status == "error", outcome.content
                assert "Режим планирования" in outcome.content
                assert name in outcome.content
                assert "доступно после утверждения плана" in outcome.content
                assert "update_plan" in outcome.content
                assert outcome.pending_tool_id is None
        finally:
            app.state.settings.auto_approve_skills = previous_auto

        assert (
            await session.scalar(
                select(func.count(PendingTool.id)).where(PendingTool.conversation_id == conv.id)
            )
            == 0
        )
        assert await session.scalar(select(func.count(Task.id))) == 0
        assert await session.scalar(select(func.count(Note.id))) == 0
        assert (
            await session.scalar(
                select(func.count(WorkspaceFile.id)).where(WorkspaceFile.project_id == hidden.id)
            )
            == 1
        )
        runs_after = (
            await session.scalar(
                select(func.count(ToolRun.id)).where(ToolRun.conversation_id == conv.id)
            )
            or 0
        )
        assert runs_after == runs_before + len(blocked_names)
        blocked_runs = list(
            await session.scalars(
                select(ToolRun)
                .where(
                    ToolRun.conversation_id == conv.id,
                    ToolRun.status == "error",
                )
                .order_by(ToolRun.created_at)
            )
        )
        assert len(blocked_runs) == len(blocked_names)
        assert all("Режим планирования" in (run.error or "") for run in blocked_runs)


async def test_plan_mode_off_restores_confirm_path(app, client, owner) -> None:
    conversation = await _create_plain_conversation(client, owner["headers"])
    await _patch_plan_mode(client, owner["headers"], conversation["id"], True)

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conv = await session.get(Conversation, uuid.UUID(conversation["id"]))
        assert user is not None and conv is not None
        allowed = {skill.key: skill for skill in load_skills()}
        blocked = await _execute_tool_call(
            session,
            user,
            conv,
            allowed,
            ToolCall(id="c1", name="doc_edit", arguments="{}"),
            settings=app.state.settings,
        )
        assert blocked.status == "error"
        assert "Режим планирования" in blocked.content
        assert blocked.pending_tool_id is None

    await _patch_plan_mode(client, owner["headers"], conversation["id"], False)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conv = await session.get(Conversation, uuid.UUID(conversation["id"]))
        assert user is not None and conv is not None
        allowed = {skill.key: skill for skill in load_skills()}
        # Guarded (not default auto-approved) confirm skills still ask after
        # Plan mode is turned off.
        for index, name in enumerate(("create_project", "generate_image")):
            outcome = await _execute_tool_call(
                session,
                user,
                conv,
                allowed,
                ToolCall(id=f"c{index + 2}", name=name, arguments="{}"),
                settings=app.state.settings,
            )
            assert outcome.status == "pending", outcome.content
            assert outcome.pending_tool_id is not None
        pending_count = await session.scalar(
            select(func.count(PendingTool.id)).where(PendingTool.conversation_id == conv.id)
        )
        assert pending_count == 2


async def test_plan_mode_gate_in_stream_tool_loop(client, owner, app) -> None:
    conversation = await _create_plain_conversation(client, owner["headers"])
    await _patch_plan_mode(client, owner["headers"], conversation["id"], True)
    app.state.provider = ScriptedProvider(
        ToolCall(
            id="stream-1",
            name="spreadsheet_edit",
            arguments='{"confirm": true, "ops": [{"op": "set_cell", "cell": "A1", "value": 1}]}',
        )
    )
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "Обнови таблицу"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    events = _parse_sse(response.text)
    names = [name for name, _ in events]
    assert names[-1] == "done"
    tool_events = [data for name, data in events if name == "tool"]
    done = [event for event in tool_events if event.get("phase") == "done"]
    assert done and done[-1]["status"] == "error"
    assert "Режим планирования" in done[-1]["summary"]
    assert "pending_tool_id" not in done[-1]

    runs = await client.get(
        f"/api/v1/conversations/{conversation['id']}/tool-runs", headers=owner["headers"]
    )
    assert runs.status_code == 200, runs.text
    items = runs.json()["items"]
    assert len(items) == 1
    assert items[0]["status"] == "error"
    assert "Режим планирования" in items[0]["error"]
    async with app.state.db.session_factory() as session:
        assert (
            await session.scalar(
                select(func.count(PendingTool.id)).where(
                    PendingTool.conversation_id == uuid.UUID(conversation["id"])
                )
            )
            == 0
        )


async def test_plan_mode_gate_in_durable_queue(client, owner, app, monkeypatch) -> None:
    monkeypatch.setattr(app.state.settings, "agent_journal_enabled", True)
    monkeypatch.setattr(app.state.settings, "agent_message_queue_enabled", True)
    conversation = await _create_plain_conversation(client, owner["headers"])
    await _patch_plan_mode(client, owner["headers"], conversation["id"], True)
    app.state.provider = ScriptedProvider(
        ToolCall(
            id="queue-1",
            name="doc_generate",
            arguments='{"format": "docx", "title": "Should not exist", "content": "x"}',
        )
    )
    accepted = await client.post(
        f"/api/v1/conversations/{conversation['id']}/turns",
        json={"content": "Создай задачу"},
        headers=owner["headers"],
    )
    assert accepted.status_code == 202, accepted.text
    item_id = uuid.UUID(accepted.json()["queue_item_id"])

    processed = await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider)
    assert processed is True

    async with app.state.db.session_factory() as session:
        item = await session.get(AgentQueueItem, item_id)
        assert item is not None and item.status == "done"
        assert await session.scalar(select(func.count(Task.id))) == 0
        assert (
            await session.scalar(
                select(func.count(PendingTool.id)).where(
                    PendingTool.conversation_id == uuid.UUID(conversation["id"])
                )
            )
            == 0
        )
        runs = list(
            await session.scalars(
                select(ToolRun).where(ToolRun.conversation_id == uuid.UUID(conversation["id"]))
            )
        )
        assert len(runs) == 1
        assert runs[0].skill_key == "doc_generate"
        assert runs[0].status == "error"
        assert "Режим планирования" in (runs[0].error or "")
        calls = list(
            await session.scalars(
                select(AgentToolCall).where(
                    AgentToolCall.conversation_id == uuid.UUID(conversation["id"])
                )
            )
        )
        assert len(calls) == 1
        assert calls[0].status == "error"
