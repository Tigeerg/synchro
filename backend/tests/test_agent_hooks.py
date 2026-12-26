"""Project hooks (.synchro/hooks.json): pre_tool, post_tool and stop."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import select

from app.models.chat import Conversation
from app.models.project import Project
from app.models.tool_run import ToolRun
from app.models.user import User
from app.services.agent_hooks import (
    HOOKS_PATH,
    HookConfigError,
    load_project_hooks,
    parse_hooks_payload,
)
from app.services.ai.base import ProviderChunk, ProviderMessage, ProviderResult, ToolCall
from app.services.code_sandbox import validate_workspace_command
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file, resolve_file_path
from app.skills.handlers import SkillResult
from app.skills.registry import get_skill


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
            try:
                events.append((event_name, json.loads(data)))
            except ValueError:
                pass
    return events


@pytest.fixture
async def hook_project(app, owner):
    """A project with a .synchro/hooks.json file and a persisted conversation."""
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Hook project", mode="code")
        session.add(project)
        await session.flush()
        conversation = Conversation(
            user_id=user.id,
            project_id=project.id,
            title="Hooks",
            model="test-model",
        )
        session.add(conversation)
        await session.commit()

        async def set_hooks(payload: dict | str) -> None:
            text = payload if isinstance(payload, str) else json.dumps(payload)
            existing = await session.scalar(select(Project).where(Project.id == project.id))
            assert existing is not None
            row = await create_file(
                session,
                user,
                project,
                app.state.settings,
                _BytesStream(text.encode("utf-8")),
                "hooks.json",
                "application/json",
                ".synchro",
            )
            assert row.path == HOOKS_PATH
            await session.commit()

        yield session, user, project, conversation, set_hooks


def test_parse_hooks_payload_validation_and_matching() -> None:
    config = parse_hooks_payload(
        {
            "hooks": [
                {
                    "name": "tests-before-commit",
                    "event": "pre_tool",
                    "matcher": ["git_commit"],
                    "command": ["pytest", "-q"],
                    "on_failure": "block",
                },
                {
                    "name": "compile-after-edit",
                    "event": "post_tool",
                    "matcher": "edit_*",
                    "command": ["python", "-m", "compileall", "-q", "."],
                },
                {
                    "name": "tests-on-stop",
                    "event": "stop",
                    "command": ["npm", "test"],
                },
            ]
        }
    )
    assert config.error is None
    assert [hook.name for hook in config.hooks] == [
        "tests-before-commit",
        "compile-after-edit",
        "tests-on-stop",
    ]
    assert [h.name for h in config.matching("pre_tool", "git_commit")] == ["tests-before-commit"]
    assert [h.name for h in config.matching("post_tool", "edit_file")] == ["compile-after-edit"]
    assert [h.name for h in config.matching("stop")] == ["tests-on-stop"]

    with pytest.raises(HookConfigError, match="event"):
        parse_hooks_payload({"hooks": [{"event": "before", "command": ["pytest", "-q"]}]})
    with pytest.raises(HookConfigError, match="не разрешена"):
        parse_hooks_payload({"hooks": [{"event": "pre_tool", "command": ["rm", "-rf", "/"]}]})
    with pytest.raises(HookConfigError, match="массивом строк"):
        parse_hooks_payload({"hooks": [{"event": "pre_tool", "command": "pytest -q"}]})
    with pytest.raises(HookConfigError, match="post_tool"):
        parse_hooks_payload(
            {
                "hooks": [
                    {
                        "event": "post_tool",
                        "command": ["pytest", "-q"],
                        "on_failure": "block",
                    }
                ]
            }
        )
    assert validate_workspace_command(["rm", "-rf", "/"]) == "command not allowed"


async def test_project_hooks_api_put_get_and_invalid(
    client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    created = await client.post(
        "/api/v1/projects",
        json={"name": "API hooks project", "mode": "code"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]
    empty = await client.get(f"/api/v1/projects/{project_id}/hooks", headers=headers)
    assert empty.status_code == 200
    assert empty.json() == {"hooks": [], "error": None}

    payload = {
        "hooks": [
            {
                "name": "tests",
                "event": "stop",
                "command": ["pytest", "-q"],
                "timeout_seconds": 15,
                "on_failure": "block",
            }
        ]
    }
    saved = await client.put(f"/api/v1/projects/{project_id}/hooks", json=payload, headers=headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["hooks"] == payload["hooks"]
    loaded = await client.get(f"/api/v1/projects/{project_id}/hooks", headers=headers)
    assert loaded.status_code == 200
    assert loaded.json()["hooks"] == payload["hooks"]
    files = await client.get(f"/api/v1/projects/{project_id}/files", headers=headers)
    assert any(item["path"] == HOOKS_PATH for item in files.json()["items"])

    invalid = await client.put(
        f"/api/v1/projects/{project_id}/hooks",
        json={"hooks": [{"event": "pre_tool", "command": ["rm", "-rf", "/"]}]},
        headers=headers,
    )
    assert invalid.status_code == 422
    assert "не разрешена" in invalid.text


async def test_load_project_hooks_from_workspace(hook_project, app) -> None:
    session, _user, _project, conversation, set_hooks = hook_project
    await set_hooks(
        {
            "hooks": [
                {
                    "name": "tests",
                    "event": "stop",
                    "command": ["pytest", "-q"],
                }
            ]
        }
    )
    config = await load_project_hooks(session, conversation, app.state.settings)
    assert config.error is None
    assert [hook.name for hook in config.hooks] == ["tests"]

    # A malformed file is reported as a config error, never raised.
    from app.models.workspace import WorkspaceFile

    row = await session.scalar(
        select(WorkspaceFile).where(
            WorkspaceFile.project_id == conversation.project_id,
            WorkspaceFile.path == HOOKS_PATH,
        )
    )
    assert row is not None
    disk = resolve_file_path(app.state.settings, row)
    disk.write_bytes(b"{not json")
    row.size_bytes = len(b"{not json")
    await session.commit()
    broken = await load_project_hooks(session, conversation, app.state.settings)
    assert broken.hooks == ()
    assert broken.error and "JSON" in broken.error


async def test_pre_tool_hook_blocks_and_audits_call(
    app, hook_project, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import chat as chat_service

    session, user, _project, conversation, set_hooks = hook_project
    await set_hooks(
        {
            "hooks": [
                {
                    "name": "guard",
                    "event": "pre_tool",
                    "matcher": ["run_python"],
                    "command": ["pytest", "-q"],
                    "on_failure": "block",
                }
            ]
        }
    )
    executed: list[dict] = []
    commands: list[list[str]] = []

    async def handler(context, arguments):
        executed.append(arguments)
        return SkillResult(summary="ran", payload={"stdout": "ok"})

    def fake_command(workspace, command, runner_url="", timeout_seconds=20):
        commands.append(list(command))
        return {"status": "failed", "exit_code": 1, "stdout": "1 failed", "stderr": ""}

    monkeypatch.setattr(chat_service, "get_handler", lambda key: handler)
    monkeypatch.setattr("app.services.code_sandbox.run_workspace_command", fake_command)
    skill = get_skill("run_python")
    assert skill is not None
    call = ToolCall(id="call-1", name="run_python", arguments='{"code":"print(1)"}')
    outcome = await chat_service._execute_tool_call(
        session,
        user,
        conversation,
        {"run_python": skill},
        call,
        settings=app.state.settings,
    )
    assert outcome.status == "error"
    assert "хук «guard»" in outcome.summary
    assert "1 failed" in outcome.summary
    assert executed == []
    assert commands == [["pytest", "-q"]]

    runs = list(
        await session.scalars(
            select(ToolRun)
            .where(ToolRun.conversation_id == conversation.id)
            .order_by(ToolRun.created_at)
        )
    )
    keys = [run.skill_key for run in runs]
    assert "hook:pre_tool" in keys
    hook_run = next(run for run in runs if run.skill_key == "hook:pre_tool")
    assert hook_run.status == "error"
    assert "guard" in hook_run.summary


async def test_post_tool_hook_warning_is_returned_to_model(
    app, hook_project, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import chat as chat_service

    session, user, _project, conversation, set_hooks = hook_project
    await set_hooks(
        {
            "hooks": [
                {
                    "name": "compile",
                    "event": "post_tool",
                    "matcher": ["get_current_time"],
                    "command": ["python", "-m", "compileall", "-q", "."],
                    "on_failure": "warn",
                }
            ]
        }
    )

    async def handler(context, arguments):
        return SkillResult(summary="Время получено", payload={"iso": "2026-01-01"})

    def fake_command(workspace, command, runner_url="", timeout_seconds=20):
        return {"status": "failed", "exit_code": 1, "stdout": "", "stderr": "SyntaxError"}

    monkeypatch.setattr(chat_service, "get_handler", lambda key: handler)
    monkeypatch.setattr("app.services.code_sandbox.run_workspace_command", fake_command)
    skill = get_skill("get_current_time")
    assert skill is not None
    call = ToolCall(id="call-2", name="get_current_time", arguments="{}")
    outcome = await chat_service._execute_tool_call(
        session,
        user,
        conversation,
        {"get_current_time": skill},
        call,
        settings=app.state.settings,
    )
    assert outcome.status == "ok"
    assert "хук «compile»" in outcome.content
    assert "SyntaxError" in outcome.content
    assert "хук" in outcome.summary


class _StopHookProvider:
    name = "scripted-stop-hook"

    def __init__(self) -> None:
        self.calls = 0

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple = (),
    ) -> AsyncIterator[ProviderChunk]:
        self.calls += 1
        if self.calls == 1:
            yield ProviderChunk(text="Готово, но тесты не проверены.", model=model)
        else:
            yield ProviderChunk(text="Проверено и исправлено.", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=2, model=model)

    async def complete(self, messages, model, tools=()) -> ProviderResult:
        raise AssertionError("complete is not used in the tool loop")


async def test_stop_hook_retries_final_answer(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = owner["headers"]
    project_resp = await client.post(
        "/api/v1/projects",
        json={
            "name": "Stop hooks",
            "mode": "code",
            "preset_key": "software_development",
            "agent_keys": ["developer"],
            "default_agent_key": "developer",
        },
        headers=headers,
    )
    assert project_resp.status_code == 201, project_resp.text
    project_id = project_resp.json()["id"]
    hooks_payload = json.dumps(
        {
            "hooks": [
                {
                    "name": "tests",
                    "event": "stop",
                    "command": ["pytest", "-q"],
                    "on_failure": "block",
                }
            ]
        }
    ).encode("utf-8")
    upload = await client.post(
        f"/api/v1/projects/{project_id}/files",
        files={"file": ("hooks.json", hooks_payload, "application/json")},
        data={"path": ".synchro"},
        headers=headers,
    )
    assert upload.status_code == 201, upload.text
    assert upload.json()["path"] == HOOKS_PATH
    conv_resp = await client.post(
        "/api/v1/conversations",
        json={
            "project_id": project_id,
            "preset_key": "software_development",
            "agent_key": "developer",
            "model": "test-model",
        },
        headers=headers,
    )
    assert conv_resp.status_code == 201, conv_resp.text
    conversation_id = conv_resp.json()["id"]

    hook_calls = {"count": 0}

    def fake_command(workspace, command, runner_url="", timeout_seconds=20):
        hook_calls["count"] += 1
        if hook_calls["count"] == 1:
            return {"status": "failed", "exit_code": 1, "stdout": "1 failed", "stderr": ""}
        return {"status": "ok", "exit_code": 0, "stdout": "2 passed", "stderr": ""}

    monkeypatch.setattr("app.services.code_sandbox.run_workspace_command", fake_command)
    provider = _StopHookProvider()
    app.state.provider = provider
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/stream",
        json={"content": "Проверь проект"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    events = parse_sse(response.text)
    assert provider.calls == 2
    assert hook_calls["count"] == 2
    messages = await client.get(
        f"/api/v1/conversations/{conversation_id}/messages", headers=headers
    )
    final = [item for item in messages.json()["items"] if item["role"] == "assistant"][-1]
    assert "Проверено и исправлено" in final["content"]
    assert "не проверены" not in final["content"]
    assert any(name == "done" for name, _ in events)
    runs = await client.get(f"/api/v1/conversations/{conversation_id}/tool-runs", headers=headers)
    hook_runs = [item for item in runs.json()["items"] if item["skill_key"] == "hook:stop"]
    assert len(hook_runs) == 2
    assert {item["status"] for item in hook_runs} == {"ok", "error"}
