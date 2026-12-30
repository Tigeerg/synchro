from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest

from app.models.tool_run import ToolRun
from app.models.user import User
from app.services.ai.base import (
    ProviderChunk,
    ProviderMessage,
    ProviderResult,
    ToolCall,
    ToolSpec,
)
from app.skills.handlers import SkillResult
from app.skills.registry import Skill
from tests.conftest import register_second_user

# Fullwidth vertical bars used by leaked DeepSeek DSML markup.
_DSML_TAG = chr(0xFF5C) + "DSML" + chr(0xFF5C)


def test_prune_old_tool_outputs_keeps_recent_and_file_reference() -> None:
    from app.services.chat import (
        _estimate_messages_tokens,
        _prune_old_tool_outputs,
    )

    old_output = "x" * 3000 + "\nполный текст в tool-output/run_python-abcd1234.txt, если нужно"
    messages = [
        ProviderMessage(role="tool", content=old_output, tool_call_id="c1", name="run_python"),
        ProviderMessage(role="tool", content="y" * 3000, tool_call_id="c2", name="run_python"),
        ProviderMessage(role="tool", content="z" * 50, tool_call_id="c3", name="run_python"),
        ProviderMessage(role="tool", content="w" * 50, tool_call_id="c4", name="run_python"),
    ]
    before = _estimate_messages_tokens(messages)
    assert _prune_old_tool_outputs(messages, keep_recent=2, max_chars=200) == 2
    assert "tool-output/run_python-abcd1234.txt" in messages[0].content
    assert len(messages[0].content) < 500
    assert len(messages[1].content) < 500
    assert messages[2].content == "z" * 50
    assert messages[3].content == "w" * 50
    assert _estimate_messages_tokens(messages) < before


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


async def create_project_conversation(
    client: httpx.AsyncClient, headers: dict
) -> tuple[dict, dict]:
    project_response = await client.post(
        "/api/v1/projects",
        json={"name": "Skills project", "preset_key": "personal_assistant"},
        headers=headers,
    )
    assert project_response.status_code == 201, project_response.text
    project = project_response.json()

    conversation_response = await client.post(
        "/api/v1/conversations",
        json={
            "model": "test-model",
            "project_id": project["id"],
            "preset_key": project["preset_key"],
            "agent_key": project["default_agent_key"],
        },
        headers=headers,
    )
    assert conversation_response.status_code == 201, conversation_response.text
    return project, conversation_response.json()


async def create_plain_conversation(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def stream_message(
    client: httpx.AsyncClient, headers: dict, conversation_id: str, content: str
) -> list[tuple[str, dict]]:
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/stream",
        json={"content": content},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


async def tool_runs(client: httpx.AsyncClient, headers: dict, conversation_id: str) -> dict:
    response = await client.get(
        f"/api/v1/conversations/{conversation_id}/tool-runs",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_mock_calls_time_tool_and_persists_only_final_text(
    client: httpx.AsyncClient, owner: dict
) -> None:
    _, conversation = await create_project_conversation(client, owner["headers"])

    events = await stream_message(
        client, owner["headers"], conversation["id"], "Какое сейчас время?"
    )
    names = [name for name, _ in events]
    assert names[0] == "meta"
    assert "tool" in names
    assert names[-1] == "done"
    assert "error" not in names

    tool_events = [data for name, data in events if name == "tool"]
    assert len(tool_events) == 2
    start_event = dict(tool_events[0])
    assert start_event.pop("call_id")
    assert start_event == {
        "phase": "start",
        "skill": "get_current_time",
        "status": "running",
    }
    assert tool_events[1]["phase"] == "done"
    assert tool_events[1]["call_id"] == tool_events[0]["call_id"]
    assert tool_events[1]["skill"] == "get_current_time"
    assert tool_events[1]["status"] == "ok"
    assert "UTC" in tool_events[1]["summary"]
    assert "type" not in tool_events[1]

    streamed = "".join(data["text"] for name, data in events if name == "delta")
    assert "Демо-режим: инструмент get_current_time выполнен" in streamed

    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    items = messages.json()["items"]
    assert [item["role"] for item in items] == ["user", "assistant"]
    assert items[1]["content"] == streamed
    assert all("tool" not in item["role"] for item in items)
    # Tool steps are persisted as message parts and restored after reload.
    steps = items[1]["steps"]
    assert len(steps) == 1
    assert steps[0]["skill"] == "get_current_time"
    assert steps[0]["status"] == "ok"
    assert "UTC" in steps[0]["summary"]

    runs = await tool_runs(client, owner["headers"], conversation["id"])
    assert runs["total"] == 1
    run = runs["items"][0]
    assert run["skill_key"] == "get_current_time"
    assert run["arguments"] == {}
    assert run["status"] == "ok"
    assert run["error"] is None
    assert run["completed_at"] is not None
    assert "timezone" in run["result"]


async def test_mock_calls_search_history_with_arguments(
    client: httpx.AsyncClient, owner: dict
) -> None:
    other = await create_plain_conversation(client, owner["headers"])
    await stream_message(client, owner["headers"], other["id"], "remember the roadmap decision")
    _, conversation = await create_project_conversation(client, owner["headers"])

    events = await stream_message(
        client, owner["headers"], conversation["id"], "Что мы решали про roadmap?"
    )
    tool_events = [data for name, data in events if name == "tool"]
    assert tool_events[0]["skill"] == "search_history"
    assert tool_events[0]["status"] == "running"
    assert tool_events[1]["status"] == "ok"
    assert tool_events[1]["summary"].startswith("найдено ")

    assert [name for name, _ in events][-1] == "done"
    runs = await tool_runs(client, owner["headers"], conversation["id"])
    assert runs["total"] == 1
    run = runs["items"][0]
    assert run["skill_key"] == "search_history"
    assert run["arguments"]["query"] == "Что мы решали про roadmap?"
    assert run["arguments"]["limit"] == 5
    assert run["status"] == "ok"
    assert "roadmap" in run["result"]


async def test_mock_calls_list_project_chats(client: httpx.AsyncClient, owner: dict) -> None:
    project, conversation = await create_project_conversation(client, owner["headers"])
    second = await client.post(
        "/api/v1/conversations",
        json={"model": "test-model", "project_id": project["id"]},
        headers=owner["headers"],
    )
    assert second.status_code == 201, second.text

    events = await stream_message(
        client, owner["headers"], conversation["id"], "Покажи чаты проекта"
    )
    tool_events = [data for name, data in events if name == "tool"]
    assert tool_events[0]["skill"] == "list_project_chats"
    assert tool_events[1]["status"] == "ok"
    assert tool_events[1]["summary"] == "найдено 2"

    runs = await tool_runs(client, owner["headers"], conversation["id"])
    assert runs["items"][0]["skill_key"] == "list_project_chats"
    assert runs["items"][0]["arguments"] == {}


async def test_non_project_conversation_gets_only_chat_management_tools(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(
        client, owner["headers"], conversation["id"], "Покажи настройки этого чата"
    )
    # Step 2.2 §2.1: every chat, including one without an agent role, gets the
    # core tools, and chat-management tools are exposed when the turn asks about
    # the chat settings. Role tools (e.g. get_current_time) are NOT present, so
    # the mock falls back to the first matching core/management tool.
    tool_names = [data["skill"] for name, data in events if name == "tool"]
    assert "tool" in [name for name, _ in events]
    assert "get_current_time" not in tool_names
    assert "get_chat_settings" in tool_names
    assert [name for name, _ in events][-1] == "done"
    runs = await tool_runs(client, owner["headers"], conversation["id"])
    assert runs["total"] == 1
    assert runs["items"][0]["skill_key"] == "get_chat_settings"


async def test_tool_runs_endpoint_ownership_ordering_and_paging(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    conversation = await create_plain_conversation(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        session.add_all(
            [
                ToolRun(
                    user_id=user.id,
                    conversation_id=uuid.UUID(conversation["id"]),
                    skill_key="older",
                    arguments={"query": "a"},
                    result="old",
                    status="ok",
                    created_at=datetime(2026, 1, 1, tzinfo=UTC),
                    completed_at=datetime(2026, 1, 1, tzinfo=UTC),
                ),
                ToolRun(
                    user_id=user.id,
                    conversation_id=uuid.UUID(conversation["id"]),
                    skill_key="newer",
                    arguments={"query": "b"},
                    result=None,
                    status="error",
                    error="failed",
                    created_at=datetime(2026, 1, 2, tzinfo=UTC),
                    completed_at=datetime(2026, 1, 2, tzinfo=UTC),
                ),
            ]
        )
        await session.commit()

    listed = await tool_runs(client, owner["headers"], conversation["id"])
    assert listed["total"] == 2
    assert [item["skill_key"] for item in listed["items"]] == ["newer", "older"]
    assert listed["items"][0]["status"] == "error"
    assert listed["items"][0]["error"] == "failed"

    paged = await client.get(
        f"/api/v1/conversations/{conversation['id']}/tool-runs?limit=1&offset=1",
        headers=owner["headers"],
    )
    assert paged.status_code == 200
    assert paged.json()["total"] == 2
    assert [item["skill_key"] for item in paged.json()["items"]] == ["older"]

    other = await register_second_user(client)
    forbidden = await client.get(
        f"/api/v1/conversations/{conversation['id']}/tool-runs",
        headers=other["headers"],
    )
    assert forbidden.status_code == 404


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
        raise AssertionError("complete is not used in the tool loop")


class _MultiRoundProvider:
    name = "scripted-multi"

    def __init__(self, calls: list[ToolCall]) -> None:
        self._calls = calls

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:
        done = sum(1 for item in messages if item.role == "tool")
        if done < len(self._calls):
            yield ProviderChunk(tool_calls=(self._calls[done],), model=model)
        else:
            yield ProviderChunk(text="Итерации завершены.", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        raise AssertionError("complete is not used in the tool loop")


async def test_run_python_supports_multi_round_iteration(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Step 3.2 A4: the model can call run_python, read the output and call again
    # (iterate) within one reply. Two tool calls here stand in for edit->check.
    executed: list[str] = []

    async def handler(context, arguments):
        executed.append(arguments.get("code", ""))
        return SkillResult(
            summary="python ok",
            payload={"status": "ok", "stdout": "42\n", "stderr": ""},
        )

    run_skill = Skill(
        key="run_python",
        name="Run python",
        description="Sandbox",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (run_skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)

    app.state.provider = _MultiRoundProvider(
        [
            ToolCall(id="r1", name="run_python", arguments='{"code": "print(1)", "confirm": true}'),
            ToolCall(id="r2", name="run_python", arguments='{"code": "print(2)", "confirm": true}'),
        ]
    )
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "посчитай")
    tool_events = [data for name, data in events if name == "tool"]
    # Two start+done pairs => two rounds of the tool loop actually ran.
    assert [e["phase"] for e in tool_events] == ["start", "done", "start", "done"]
    # The sandbox stdout is forwarded to the UI step feed as `detail`.
    assert any(e.get("detail") == "42" for e in tool_events if e["phase"] == "done")
    assert executed == ["print(1)", "print(2)"]
    runs = await tool_runs(client, owner["headers"], conversation["id"])
    assert runs["total"] == 2
    assert [name for name, _ in events][-1] == "done"
    # Repeated calls of the same skill are separate persisted message parts.
    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    steps = messages.json()["items"][1]["steps"]
    assert [(step["skill"], step["status"]) for step in steps] == [
        ("run_python", "ok"),
        ("run_python", "ok"),
    ]
    assert steps[0]["id"] != steps[1]["id"]


async def test_unknown_skill_is_reported_without_breaking_chat(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    app.state.provider = ScriptedProvider(
        ToolCall(id="call-ghost", name="ghost_skill", arguments="{}")
    )
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "run ghost")

    assert "error" not in [name for name, _ in events]
    tool_events = [data for name, data in events if name == "tool"]
    assert tool_events[-1]["status"] == "error"
    assert "неизвестный" in tool_events[-1]["summary"]

    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    items = messages.json()["items"]
    assert [item["role"] for item in items] == ["user", "assistant"]
    assert items[1]["content"] == "Готово: инструмент обработан."

    runs = await tool_runs(client, owner["headers"], conversation["id"])
    assert runs["total"] == 1
    assert runs["items"][0]["skill_key"] == "ghost_skill"
    assert runs["items"][0]["status"] == "error"
    assert "неизвестный" in runs["items"][0]["error"]


async def test_model_confirm_does_not_execute_a_confirm_skill(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    executed: list[dict] = []

    async def handler(context, arguments):
        executed.append(arguments)
        return SkillResult(summary="applied")

    danger_skill = Skill(
        key="danger_zone",
        name="Danger zone",
        description="Needs confirmation",
        danger="confirm",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (danger_skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)

    # No `confirm` argument: the call becomes a pending confirmation (1.45.0)
    # and is never executed.
    app.state.provider = ScriptedProvider(
        ToolCall(id="call-danger", name="danger_zone", arguments="{}")
    )
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "do it")
    tool_events = [data for name, data in events if name == "tool"]
    assert tool_events[-1]["status"] == "pending"
    assert tool_events[-1].get("pending_tool_id")
    assert executed == []

    runs = await tool_runs(client, owner["headers"], conversation["id"])
    assert runs["total"] == 0

    # BUG-046: `confirm: true` inside the model's arguments is NOT user consent.
    # The call still waits for the dialog and is not executed.
    app.state.provider = ScriptedProvider(
        ToolCall(id="call-danger-2", name="danger_zone", arguments='{"confirm": true}')
    )
    conversation2 = await create_plain_conversation(client, owner["headers"])
    events2 = await stream_message(client, owner["headers"], conversation2["id"], "yes, do it")
    tool_events2 = [data for name, data in events2 if name == "tool"]
    assert tool_events2[-1]["status"] == "pending"
    assert executed == []

    # The owner's explicit auto-approve policy is the only non-dialog path; the
    # server then mints `confirm` for the handler.
    app.state.settings.auto_approve_skills = ["danger_zone"]
    try:
        app.state.provider = ScriptedProvider(
            ToolCall(id="call-danger-3", name="danger_zone", arguments="{}")
        )
        conversation3 = await create_plain_conversation(client, owner["headers"])
        events3 = await stream_message(
            client, owner["headers"], conversation3["id"], "policy allows it"
        )
        tool_events3 = [data for name, data in events3 if name == "tool"]
        assert tool_events3[-1]["status"] == "ok"
    finally:
        app.state.settings.auto_approve_skills = []
    assert len(executed) == 1
    assert executed[0].get("confirm") is True

    runs3 = await tool_runs(client, owner["headers"], conversation3["id"])
    assert runs3["total"] == 1
    assert runs3["items"][0]["status"] == "ok"

    # The model-confirmed call stays awaiting the dialog and leaves no tool run.
    runs2 = await tool_runs(client, owner["headers"], conversation2["id"])
    assert runs2["total"] == 0


async def test_tool_exception_is_reported_without_aborting_stream(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crashing skill must surface as an error tool event and still finish with
    ``done`` — never abort the SSE stream (BUG-031 hardening)."""

    async def handler(context, arguments):
        raise RuntimeError("boom")

    skill = Skill(
        key="boom_skill",
        name="Boom",
        description="Explodes",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    app.state.provider = ScriptedProvider(
        ToolCall(id="call-boom", name="boom_skill", arguments="{}")
    )

    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "go")
    names = [name for name, _ in events]
    assert "done" in names, "stream must complete instead of aborting"
    done_tools = [data for name, data in events if name == "tool" and data.get("phase") == "done"]
    assert done_tools and done_tools[-1]["status"] == "error"


async def test_mock_tool_loop_is_bounded_to_one_tool_round(
    client: httpx.AsyncClient, owner: dict
) -> None:
    _, conversation = await create_project_conversation(client, owner["headers"])
    events = await stream_message(
        client, owner["headers"], conversation["id"], "Какое сейчас время?"
    )
    assert len([name for name, _ in events if name == "tool"]) == 2
    runs = await tool_runs(client, owner["headers"], conversation["id"])
    assert runs["total"] == 1


class _ProgressProvider:
    """Emits an interim report with the tool call, then the final answer."""

    name = "scripted-progress"

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:
        if not any(item.role == "tool" for item in messages):
            yield ProviderChunk(
                text="Сначала проверю данные.",
                tool_calls=(ToolCall(id="p1", name="probe_skill", arguments="{}"),),
                model=model,
            )
        else:
            yield ProviderChunk(text="Готово: всё проверено.", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        raise AssertionError("complete is not used in the normal tool loop")


class _ExhaustedProvider:
    """Always asks for another tool call; ``complete`` gives the final answer."""

    name = "scripted-exhausted"

    def __init__(self) -> None:
        self.complete_calls = 0
        self.final_calls = 0

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:
        done = sum(1 for item in messages if item.role == "tool")
        yield ProviderChunk(
            text=f"Шаг {done + 1}: проверяю.",
            tool_calls=(ToolCall(id=f"e{done + 1}", name="probe_skill", arguments="{}"),),
            model=model,
        )
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        self.complete_calls += 1
        if any("Лимит шагов" in item.content for item in messages):
            self.final_calls += 1
        return ProviderResult(
            text="Итог: всё готово.",
            input_tokens=3,
            output_tokens=2,
            cost_rub=0.0,
            model=model,
        )


def _probe_monkeypatch(monkeypatch: pytest.MonkeyPatch) -> None:
    async def handler(context, arguments):
        return SkillResult(summary="probe ok", payload={"status": "ok"})

    skill = Skill(
        key="probe_skill",
        name="Probe",
        description="Probe",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)


async def test_interim_progress_text_is_streamed_and_persisted(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    _probe_monkeypatch(monkeypatch)
    app.state.provider = _ProgressProvider()
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "проверь")
    streamed = "".join(data["text"] for name, data in events if name == "delta")
    assert streamed == "Сначала проверю данные.\n\nГотово: всё проверено."

    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    items = messages.json()["items"]
    assert items[1]["content"] == streamed
    # Ordered parts: interim text -> tool step -> final text.
    parts = items[1]["parts"]
    assert [part["type"] for part in parts] == ["text", "tool", "text"]
    assert parts[0]["text"] == "Сначала проверю данные."
    assert parts[1]["skill"] == "probe_skill"
    assert parts[1]["status"] == "ok"
    assert parts[1]["tool_run_id"]
    assert parts[2]["text"] == "Готово: всё проверено."


class _ReasoningProgressProvider:
    """Emits reasoning around a tool call and reports the tool query as action."""

    name = "scripted-reasoning-progress"

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:
        if not any(item.role == "tool" for item in messages):
            yield ProviderChunk(reasoning="Думаю над проверкой. ", model=model)
            yield ProviderChunk(
                text="Проверяю.",
                tool_calls=(ToolCall(id="r1", name="probe_skill", arguments='{"query": "abc"}'),),
                model=model,
            )
        else:
            yield ProviderChunk(reasoning="Данных достаточно.", model=model)
            yield ProviderChunk(text="Готово.", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(self, messages, model, tools=()):  # type: ignore[no-untyped-def]
        raise AssertionError("complete is not used in the normal tool loop")


async def test_reasoning_parts_and_tool_action_are_persisted(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    _probe_monkeypatch(monkeypatch)
    app.state.provider = _ReasoningProgressProvider()
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "проверь")
    reasoning_stream = "".join(
        str(data.get("text") or "") for name, data in events if name == "reasoning"
    )
    assert "Думаю над проверкой." in reasoning_stream
    assert "Данных достаточно." in reasoning_stream
    tool_done = next(
        data for name, data in events if name == "tool" and data.get("phase") == "done"
    )
    assert tool_done["action"] == "abc"

    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    items = messages.json()["items"]
    parts = items[1]["parts"]
    assert [part["type"] for part in parts] == ["reasoning", "text", "tool", "reasoning", "text"]
    assert parts[0]["text"] == "Думаю над проверкой."
    assert parts[1]["text"] == "Проверяю."
    assert parts[2]["action"] == "abc"
    assert parts[3]["text"] == "Данных достаточно."
    assert parts[4]["text"] == "Готово."


async def test_exhausted_tool_rounds_gives_final_tool_free_answer(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    _probe_monkeypatch(monkeypatch)
    provider = _ExhaustedProvider()
    app.state.provider = provider
    previous_rounds = app.state.settings.max_tool_rounds
    app.state.settings.max_tool_rounds = 2
    try:
        conversation = await create_plain_conversation(client, owner["headers"])
        events = await stream_message(client, owner["headers"], conversation["id"], "сделай")
    finally:
        app.state.settings.max_tool_rounds = previous_rounds

    names = [name for name, _ in events]
    assert "error" not in names
    assert names[-1] == "done"
    streamed = "".join(data["text"] for name, data in events if name == "delta")
    assert "Шаг 1: проверяю." in streamed
    assert "Шаг 2: проверяю." in streamed
    assert streamed.endswith("\n\nИтог: всё готово.")
    assert provider.final_calls == 1

    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    items = messages.json()["items"]
    assert items[1]["content"] == streamed


class _NoFinalProvider(_ExhaustedProvider):
    async def complete(  # type: ignore[override]
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        self.complete_calls += 1
        return ProviderResult(text="", input_tokens=1, output_tokens=0, cost_rub=0.0, model=model)


async def test_budget_exhausted_gives_final_tool_free_answer(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    _probe_monkeypatch(monkeypatch)
    provider = _ExhaustedProvider()
    app.state.provider = provider
    previous_tokens = app.state.settings.agent_turn_max_tokens
    app.state.settings.agent_turn_max_tokens = 5
    try:
        conversation = await create_plain_conversation(client, owner["headers"])
        events = await stream_message(client, owner["headers"], conversation["id"], "сделай")
    finally:
        app.state.settings.agent_turn_max_tokens = previous_tokens

    names = [name for name, _ in events]
    assert "error" not in names
    assert names[-1] == "done"
    streamed = "".join(data["text"] for name, data in events if name == "delta")
    assert "Шаг 1: проверяю." in streamed
    assert "Шаг 2: проверяю." in streamed
    assert streamed.endswith("\n\nИтог: всё готово.")
    # The tool request cut by the budget is not executed; one final tool-free
    # completion still summarizes what was collected (BR-0033/0034).
    assert provider.final_calls == 1
    runs = await tool_runs(client, owner["headers"], conversation["id"])
    assert len(runs["items"]) == 1

    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    assert messages.json()["items"][1]["content"] == streamed


async def test_budget_exhausted_never_ends_silently_on_progress_only(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    _probe_monkeypatch(monkeypatch)
    provider = _NoFinalProvider()
    app.state.provider = provider
    previous_tokens = app.state.settings.agent_turn_max_tokens
    app.state.settings.agent_turn_max_tokens = 5
    try:
        conversation = await create_plain_conversation(client, owner["headers"])
        events = await stream_message(client, owner["headers"], conversation["id"], "сделай")
    finally:
        app.state.settings.agent_turn_max_tokens = previous_tokens

    names = [name for name, _ in events]
    assert names[-1] == "done"
    streamed = "".join(data["text"] for name, data in events if name == "delta")
    assert "Ответ не завершён" in streamed
    assert "продолжи" in streamed
    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    assert messages.json()["items"][1]["content"] == streamed


async def test_repeated_file_edit_calls_are_capped_per_turn(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    executed: list[dict] = []

    async def handler(context, arguments):
        executed.append(arguments)
        return SkillResult(summary="spreadsheet saved")

    edit_skill = Skill(
        key="spreadsheet_edit",
        name="Spreadsheet edit",
        description="Edit spreadsheet",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (edit_skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)

    async def _no_postcondition(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.chat._verify_artifact_outcome", _no_postcondition)

    calls = [
        ToolCall(
            id=f"edit-{index}",
            name="spreadsheet_edit",
            arguments=json.dumps({"ops": [index], "confirm": True}),
        )
        for index in range(1, 5)
    ]
    app.state.provider = _MultiRoundProvider(calls)
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "сделай таблицу")

    done = [data for name, data in events if name == "tool" and data["phase"] == "done"]
    assert [event["status"] for event in done] == ["ok", "ok", "error", "error"]
    assert all("лимит" in event["summary"] for event in done[2:])
    assert [argument["ops"] for argument in executed] == [[1], [2]]
    assert [name for name, _ in events][-1] == "done"


async def test_informational_question_gets_all_tools_without_plan_hint(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    class SimpleProvider:
        name = "simple-info"

        def __init__(self) -> None:
            self.tools: set[str] = set()
            self.messages: list[ProviderMessage] = []

        async def stream(self, messages, model, tools=()):
            self.tools = {spec.name for spec in tools}
            self.messages = list(messages)
            yield ProviderChunk(text="Краткий обзор систем.", model=model)
            yield ProviderChunk(input_tokens=1, output_tokens=1, model=model)

        async def complete(self, messages, model, tools=()):
            raise AssertionError("complete is not used in the normal loop")

    provider = SimpleProvider()
    app.state.provider = provider
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(
        client,
        owner["headers"],
        conversation["id"],
        "Можешь мне подобрать мировые системы контроля пристегнут ли водитель?",
    )
    assert {"update_plan", "run_subagent", "research"} <= provider.tools
    assert not any(
        item.role == "system" and "Планирование шагов" in item.content for item in provider.messages
    )
    assert events[-1][0] == "done"


async def test_actionable_task_gets_plan_tool_without_forced_hint(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    class SimpleProvider:
        name = "simple-action"

        def __init__(self) -> None:
            self.tools: set[str] = set()
            self.messages: list[ProviderMessage] = []

        async def stream(self, messages, model, tools=()):
            self.tools = {spec.name for spec in tools}
            self.messages = list(messages)
            yield ProviderChunk(text="Готово.", model=model)
            yield ProviderChunk(input_tokens=1, output_tokens=1, model=model)

        async def complete(self, messages, model, tools=()):
            raise AssertionError("complete is not used in the normal loop")

    provider = SimpleProvider()
    app.state.provider = provider
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(
        client,
        owner["headers"],
        conversation["id"],
        "Посчитай продажи за три месяца и выведи таблицу.",
    )
    assert "update_plan" in provider.tools
    assert not any(
        item.role == "system" and "Планирование шагов" in item.content for item in provider.messages
    )
    assert events[-1][0] == "done"


async def test_web_tool_calls_are_capped_per_turn(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    executed: list[dict] = []

    async def handler(context, arguments):
        executed.append(arguments)
        return SkillResult(summary="page fetched")

    fetch_skill = Skill(
        key="fetch_url",
        name="Fetch URL",
        description="Fetch page",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (fetch_skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    monkeypatch.setattr("app.services.chat._MAX_WEB_TOOL_CALLS_PER_TURN", 1)

    calls = [
        ToolCall(
            id=f"web-{index}", name="fetch_url", arguments=json.dumps({"url": f"https://e/{index}"})
        )
        for index in range(1, 4)
    ]

    class FinalProvider(_MultiRoundProvider):
        final_calls = 0

        async def complete(  # type: ignore[override]
            self,
            messages: list[ProviderMessage],
            model: str,
            tools: tuple[ToolSpec, ...] = (),
        ) -> ProviderResult:
            if not any(
                item.role == "system" and "Лимит веб-вызовов" in item.content for item in messages
            ):
                return ProviderResult(text="Чат", input_tokens=0, output_tokens=0, model=model)
            self.final_calls += 1
            return ProviderResult(
                text="Готовый ответ по собранным данным.",
                input_tokens=1,
                output_tokens=1,
                cost_rub=0.0,
                model=model,
            )

    provider = FinalProvider(calls)
    app.state.provider = provider
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(
        client, owner["headers"], conversation["id"], "найди и построй график"
    )
    done = [data for name, data in events if name == "tool" and data["phase"] == "done"]
    assert [event["status"] for event in done] == ["ok"]
    assert len(executed) == 1
    assert provider.final_calls == 1
    names = [name for name, _ in events]
    assert "error" not in names
    visible = ""
    for name, data in events:
        if name == "delta":
            visible += data["text"]
        elif name == "replace":
            visible = data["text"]
    assert "Готовый ответ по собранным данным." in visible


async def test_web_tools_are_removed_from_provider_after_limit(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    executed: list[dict] = []

    async def handler(context, arguments):
        executed.append(arguments)
        return SkillResult(summary="page fetched")

    fetch_skill = Skill(
        key="fetch_url",
        name="Fetch URL",
        description="Fetch page",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (fetch_skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    monkeypatch.setattr("app.services.chat._MAX_WEB_TOOL_CALLS_PER_TURN", 1)

    calls = [
        ToolCall(
            id=f"web-{index}", name="fetch_url", arguments=json.dumps({"url": f"https://e/{index}"})
        )
        for index in range(1, 3)
    ]

    class RecordingProvider(_MultiRoundProvider):
        def __init__(self, scripted: list[ToolCall]) -> None:
            super().__init__(scripted)
            self.tools_seen: list[set[str]] = []
            self.messages_seen: list[list[ProviderMessage]] = []
            self.final_messages: list[ProviderMessage] = []
            self.final_calls = 0

        async def stream(self, messages, model, tools=()):
            self.tools_seen.append({spec.name for spec in tools})
            self.messages_seen.append(list(messages))
            async for chunk in super().stream(messages, model, tools):
                yield chunk

        async def complete(  # type: ignore[override]
            self,
            messages: list[ProviderMessage],
            model: str,
            tools: tuple[ToolSpec, ...] = (),
        ) -> ProviderResult:
            if not any(
                item.role == "system" and "Лимит веб-вызовов" in item.content for item in messages
            ):
                return ProviderResult(text="Чат", input_tokens=0, output_tokens=0, model=model)
            self.final_calls += 1
            self.final_messages = list(messages)
            return ProviderResult(
                text="Итог по собранным данным.",
                input_tokens=1,
                output_tokens=1,
                cost_rub=0.0,
                model=model,
            )

    provider = RecordingProvider(calls)
    app.state.provider = provider
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(
        client, owner["headers"], conversation["id"], "найди и построй график"
    )
    assert provider.tools_seen
    assert "fetch_url" in provider.tools_seen[0]
    assert all("fetch_url" not in seen for seen in provider.tools_seen[1:])
    assert len(executed) == 1
    assert provider.final_calls == 1
    done = [data for name, data in events if name == "tool" and data["phase"] == "done"]
    assert [event["status"] for event in done] == ["ok"]
    assert any(
        item.role == "system" and "Не выводи вызов инструмента текстом" in item.content
        for item in provider.messages_seen[-1]
    )
    assert any(
        item.role == "system" and "Лимит веб-вызовов на этот ход исчерпан" in item.content
        for item in provider.final_messages
    )


async def test_web_calls_over_remaining_budget_are_dropped_and_finalized(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    executed: list[dict] = []

    async def handler(context, arguments):
        executed.append(arguments)
        return SkillResult(summary="page fetched")

    fetch_skill = Skill(
        key="fetch_url",
        name="Fetch URL",
        description="Fetch page",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (fetch_skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    monkeypatch.setattr("app.services.chat._MAX_WEB_TOOL_CALLS_PER_TURN", 1)

    class TwoCallsProvider:
        name = "scripted-two-web-calls"

        def __init__(self) -> None:
            self.calls = 0
            self.complete_calls = 0

        async def stream(self, messages, model, tools=()):
            self.calls += 1
            yield ProviderChunk(
                tool_calls=(
                    ToolCall(
                        id="web-1",
                        name="fetch_url",
                        arguments=json.dumps({"url": "https://e/1"}),
                    ),
                    ToolCall(
                        id="web-2",
                        name="fetch_url",
                        arguments=json.dumps({"url": "https://e/2"}),
                    ),
                ),
                model=model,
            )
            yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

        async def complete(self, messages, model, tools=()):
            if not any(
                item.role == "system" and "Лимит веб-вызовов" in item.content for item in messages
            ):
                return ProviderResult(text="Чат", input_tokens=0, output_tokens=0, model=model)
            self.complete_calls += 1
            return ProviderResult(
                text="Итог по одному источнику.",
                input_tokens=1,
                output_tokens=1,
                cost_rub=0.0,
                model=model,
            )

    provider = TwoCallsProvider()
    app.state.provider = provider
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "найди данные")

    assert len(executed) == 1
    assert provider.calls == 1
    assert provider.complete_calls == 1
    done = [data for name, data in events if name == "tool" and data["phase"] == "done"]
    assert [event["status"] for event in done] == ["ok"]
    visible = ""
    for name, data in events:
        if name == "delta":
            visible += data["text"]
        elif name == "replace":
            visible = data["text"]
    assert "Итог по одному источнику." in visible


def test_raw_tool_markup_detection_and_stripping() -> None:
    from app.services.chat import _looks_like_raw_tool_markup, _strip_raw_tool_markup

    leaked = (
        f'<{_DSML_TAG} invoke name="fetch_url">\n'
        f'<{_DSML_TAG} parameter name="urls" string="false">'
        '["https://www.forlinx.com/product/core-board.htm"]<'
    )
    assert _looks_like_raw_tool_markup(leaked)
    assert _strip_raw_tool_markup(leaked) == ""

    complete = (
        "Готовый ответ.\n"
        f'<{_DSML_TAG} invoke name="fetch_url">\n'
        f'<{_DSML_TAG} parameter name="urls" string="false">[]\n'
        f"</{_DSML_TAG}invoke>\n"
        "Конец."
    )
    assert _looks_like_raw_tool_markup(complete)
    assert _strip_raw_tool_markup(complete) == "Готовый ответ.\n\nКонец."

    multi_param = (
        f'<{_DSML_TAG} invoke name="fetch_url">\n'
        f'<{_DSML_TAG} parameter name="urls">[]</{_DSML_TAG}parameter>\n'
        f'<{_DSML_TAG} parameter name="max_chars">6000</{_DSML_TAG}parameter>\n'
        f"</{_DSML_TAG}invoke>"
    )
    assert _strip_raw_tool_markup(multi_param) == ""

    assert _looks_like_raw_tool_markup("<|tool_calls|>[]")
    assert _strip_raw_tool_markup("До <|tool_calls|>[]") == "До"
    assert not _looks_like_raw_tool_markup("Обычный ответ про XML <tag>.")


class _RawMarkupThenAnswerProvider:
    name = "scripted-raw-markup"

    def __init__(self, leaked: str) -> None:
        self.leaked = leaked
        self.calls = 0
        self.seen: list[list[ProviderMessage]] = []

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:
        self.calls += 1
        self.seen.append(list(messages))
        if self.calls == 1:
            yield ProviderChunk(text=self.leaked, model=model)
        else:
            yield ProviderChunk(text="Готовый ответ по существу.", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        raise AssertionError("complete is not used in the normal tool loop")


async def test_raw_tool_markup_as_text_is_retried_and_not_persisted(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    provider = _RawMarkupThenAnswerProvider(
        leaked=f'<{_DSML_TAG} invoke name="fetch_url">\n'
        f'<{_DSML_TAG} parameter name="urls" string="false">["https://e/1"]<'
    )
    app.state.provider = provider
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "что на сайте?")

    assert provider.calls == 2
    assert any(
        item.role == "system" and "служебную разметку" in item.content for item in provider.seen[1]
    )
    visible = ""
    for name, data in events:
        if name == "delta":
            visible += data["text"]
        elif name == "replace":
            visible = data["text"]
    assert visible == "Готовый ответ по существу."
    names = [name for name, _ in events]
    assert "error" not in names
    assert names[-1] == "done"

    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    items = messages.json()["items"]
    assert items[1]["content"] == "Готовый ответ по существу."
    assert "DSML" not in json.dumps(items[1], ensure_ascii=False)


class _MarkupFinalProvider(_ExhaustedProvider):
    async def complete(  # type: ignore[override]
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        self.complete_calls += 1
        self.final_calls += 1
        return ProviderResult(
            text=(
                f'<{_DSML_TAG} invoke name="fetch_url">\n'
                f'<{_DSML_TAG} parameter name="urls">[]</{_DSML_TAG}invoke>\n\n'
                "Итог: всё готово."
            ),
            input_tokens=3,
            output_tokens=2,
            cost_rub=0.0,
            model=model,
        )


async def test_final_completion_strips_raw_tool_markup(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    _probe_monkeypatch(monkeypatch)
    app.state.provider = _MarkupFinalProvider()
    previous_rounds = app.state.settings.max_tool_rounds
    app.state.settings.max_tool_rounds = 2
    try:
        conversation = await create_plain_conversation(client, owner["headers"])
        events = await stream_message(client, owner["headers"], conversation["id"], "сделай")
    finally:
        app.state.settings.max_tool_rounds = previous_rounds

    visible = ""
    for name, data in events:
        if name == "delta":
            visible += data["text"]
        elif name == "replace":
            visible = data["text"]
    assert "Итог: всё готово." in visible
    assert "DSML" not in visible
    names = [name for name, _ in events]
    assert "error" not in names
    assert names[-1] == "done"

    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    items = messages.json()["items"]
    assert items[1]["content"].endswith("Итог: всё готово.")
    assert "DSML" not in json.dumps(items[1], ensure_ascii=False)


async def test_failed_file_tool_attempts_are_capped_per_turn(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.skills.handlers import SkillError

    executed: list[dict] = []

    async def handler(context, arguments):
        executed.append(arguments)
        raise SkillError("плохие аргументы")

    edit_skill = Skill(
        key="spreadsheet_edit",
        name="Spreadsheet edit",
        description="Edit spreadsheet",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (edit_skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    monkeypatch.setattr("app.services.chat._FILE_SKILL_ATTEMPT_LIMIT", 1)

    calls = [
        ToolCall(
            id=f"bad-{index}",
            name="spreadsheet_edit",
            arguments=json.dumps({"ops": [index], "confirm": True}),
        )
        for index in range(1, 4)
    ]
    app.state.provider = _MultiRoundProvider(calls)
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "сделай таблицу")

    done = [data for name, data in events if name == "tool" and data["phase"] == "done"]
    assert [event["status"] for event in done] == ["error", "error", "error"]
    assert done[0]["summary"] != "лимит попыток файлового инструмента"
    assert all("лимит попыток" in event["summary"] for event in done[1:])
    assert len(executed) == 1


class _BatchProvider:
    name = "scripted-batch"

    def __init__(self, batches: list[tuple[ToolCall, ...]]) -> None:
        self._batches = batches

    async def stream(self, messages, model, tools=()):
        done = sum(1 for item in messages if item.role == "tool")
        if done < sum(len(batch) for batch in self._batches):
            index = 0
            seen = 0
            for batch in self._batches:
                if done < seen + len(batch):
                    index = done - seen
                    yield ProviderChunk(tool_calls=(batch[index],), model=model)
                    yield ProviderChunk(input_tokens=1, output_tokens=1, model=model)
                    return
                seen += len(batch)
        yield ProviderChunk(text="Готово.", model=model)
        yield ProviderChunk(input_tokens=1, output_tokens=1, model=model)

    async def complete(self, messages, model, tools=()):
        raise AssertionError("complete is not used in the tool loop")


class _ParallelBatchProvider:
    name = "scripted-parallel"

    def __init__(self, batch: tuple[ToolCall, ...]) -> None:
        self._batch = batch

    async def stream(self, messages, model, tools=()):
        if not any(item.role == "tool" for item in messages):
            yield ProviderChunk(tool_calls=self._batch, model=model)
        else:
            yield ProviderChunk(text="Оба ответа получены.", model=model)
        yield ProviderChunk(input_tokens=1, output_tokens=1, model=model)

    async def complete(self, messages, model, tools=()):
        raise AssertionError("complete is not used in the tool loop")


async def test_artifact_skill_without_attachment_is_reported_as_error(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def handler(context, arguments):
        return SkillResult(summary="Файл готов", payload={"filename": "report.docx"})

    skill = Skill(
        key="doc_generate",
        name="Doc generate",
        description="Generate doc",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    app.state.provider = _MultiRoundProvider(
        [ToolCall(id="doc-1", name="doc_generate", arguments='{"format":"docx"}')]
    )
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "сделай файл")

    done = [data for name, data in events if name == "tool" and data["phase"] == "done"]
    assert done and done[0]["status"] == "error"
    assert "не создан и не прикреплён" in done[0]["summary"]
    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    steps = messages.json()["items"][1]["steps"]
    assert steps[0]["status"] == "error"


async def test_same_failed_tool_call_is_not_executed_twice(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.skills.handlers import SkillError

    executed: list[dict] = []

    async def handler(context, arguments):
        executed.append(arguments)
        raise SkillError("поиск недоступен")

    skill = Skill(
        key="web_search",
        name="Web search",
        description="Search",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    call = ToolCall(id="ws-1", name="web_search", arguments='{"query":"погода"}')
    app.state.provider = _MultiRoundProvider(
        [call, ToolCall(id="ws-2", name="web_search", arguments='{"query":"погода"}')]
    )
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "найди погоду")

    done = [data for name, data in events if name == "tool" and data["phase"] == "done"]
    assert [item["status"] for item in done] == ["error", "error"]
    assert "повторный вызов после ошибки" in done[1]["summary"]
    assert len(executed) == 1


async def test_failed_url_is_not_fetched_again_with_changed_args(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.skills.handlers import SkillError

    executed: list[dict] = []

    async def handler(context, arguments):
        executed.append(arguments)
        raise SkillError("remote server returned HTTP 404")

    skill = Skill(
        key="fetch_url",
        name="Fetch URL",
        description="Fetch",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (skill,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    calls = [
        ToolCall(id="f-1", name="fetch_url", arguments='{"url":"https://bad.example/x"}'),
        ToolCall(
            id="f-2",
            name="fetch_url",
            arguments='{"url":"https://bad.example/x","max_chars":2000}',
        ),
    ]
    app.state.provider = _MultiRoundProvider(calls)
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "открой страницу")

    done = [data for name, data in events if name == "tool" and data["phase"] == "done"]
    assert [item["status"] for item in done] == ["error", "error"]
    assert "повторный недоступный URL" in done[1]["summary"]
    assert len(executed) == 1


async def test_parallel_read_only_tool_calls_run_concurrently(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    events_trace: list[tuple[str, str]] = []

    async def handler(context, arguments):
        events_trace.append(
            ("start", context.arguments.get("url") or context.arguments.get("path"))
        )
        await asyncio.sleep(0.15)
        events_trace.append(("end", context.arguments.get("url") or context.arguments.get("path")))
        return SkillResult(summary="ok", payload={"content": "page"})

    fetch_skill = Skill(
        key="fetch_url",
        name="Fetch URL",
        description="Fetch",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    read_skill = Skill(
        key="read_file",
        name="Read file",
        description="Read",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr(
        "app.services.chat.skills_for_agent", lambda agent_key: (fetch_skill, read_skill)
    )
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    batch = (
        ToolCall(id="p-1", name="fetch_url", arguments='{"url":"https://a.example"}'),
        ToolCall(id="p-2", name="read_file", arguments='{"path":"notes.txt"}'),
    )
    app.state.provider = _ParallelBatchProvider(batch)
    conversation = await create_plain_conversation(client, owner["headers"])
    events = await stream_message(client, owner["headers"], conversation["id"], "прочитай оба")

    tool_events = [data for name, data in events if name == "tool"]
    phases = [(item["phase"], item["skill"]) for item in tool_events]
    assert phases[:2] == [("start", "fetch_url"), ("start", "read_file")]
    assert [item["status"] for item in tool_events if item["phase"] == "done"] == ["ok", "ok"]
    # Both handlers started before the first one finished: they overlapped.
    assert [item[0] for item in events_trace[:2]] == ["start", "start"]
    assert len(events_trace) == 4
