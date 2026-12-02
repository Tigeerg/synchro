"""S4 (skills-platform plan, Part J): user/community code skills run on the
device via ``skill_run`` while Platform ``run_python`` stays on the server.

Covers: the ``skill.run`` capability, the ``skill_run`` AgentTask schema and
WS-frame wiring, the tool-loop device-dispatch branch (with real
``dispatch_and_wait`` creating an ``AgentTask(kind="skill_run")``), the
no-device gate, Platform server-side regression, the default no-marker user-skill
path, and the ``0056`` migration.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.capabilities.registry import load_capabilities
from app.models.agent import AgentTask
from app.models.chat import Conversation
from app.models.user import DeviceKey, User
from app.models.user_skill import UserSkill
from app.schemas.agent import AgentTaskCreate
from app.services.agents import _task_message, apply_task_result
from app.services.ai.base import ToolCall
from app.services.chat import _execute_tool_call
from app.skills.handlers import SkillResult
from app.skills.registry import Skill, load_skills
from tests.approval_helpers import approval_for


def _json_arguments(arguments: dict) -> str:
    return json.dumps(arguments)


def _device_run_python_skill() -> Skill:
    """The REAL catalog ``run_python`` (executors ["server"] for Platform).

    This is the production shape: the platform catalog grants ``run_python`` to
    the server, so the S4 device dispatch must be driven entirely by the bound
    user skill's device-only executors marker - not by the catalog entry.
    """
    return next(s for s in load_skills() if s.key == "run_python")


def _code_call(call_id: str, *, confirm: bool = False) -> ToolCall:
    arguments: dict = {"code": "print(1)"}
    if confirm:
        arguments["confirm"] = True
    return ToolCall(id=call_id, name="run_python", arguments=_json_arguments(arguments))


class _EventSocket:
    """Records the dispatched task frame and signals that dispatch happened."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.event = asyncio.Event()

    async def send_json(self, message: dict) -> None:
        self.sent.append(message)
        self.event.set()


async def _add_online_device(app, owner, caps: list[str], socket) -> str:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        device = DeviceKey(
            user_id=user.id,
            name="pc",
            key_prefix="sk_sync",
            key_hash=f"h-{uuid.uuid4().hex}",
            capabilities=list(caps),
        )
        session.add(device)
        await session.commit()
        await session.refresh(device)
        device_id = str(device.id)
    app.state.agent_connections[device_id] = {socket}
    return device_id


async def _bind_user_skill(app, owner, *, executors=None, agent_key: str = "curator") -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        skill = UserSkill(
            user_id=user.id,
            key="code",
            name="Code",
            instruction_body="run the code skill",
            role_key=agent_key,
            enabled=True,
            executors=executors,
        )
        session.add(skill)
        await session.commit()


async def _new_chat(app, owner, *, agent_key: str | None = None) -> tuple:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conv = Conversation(user_id=user.id, title="Chat", model="test-model", agent_key=agent_key)
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        return session, user, conv


# --- 1. capability -----------------------------------------------------------


def test_skill_run_capability_is_device_only() -> None:
    caps = load_capabilities()
    cap = next((c for c in caps if c.id == "skill.run"), None)
    assert cap is not None
    assert cap.executors == ("device",)


# --- 2. AgentTask schema -----------------------------------------------------


def test_skill_run_task_schema_accepts_tool_and_arguments() -> None:
    task = AgentTaskCreate(
        device_id=uuid.uuid4(),
        kind="skill_run",
        tool="run_python",
        arguments={"code": "print(1)"},
        timeout_seconds=30,
    )
    assert task.kind == "skill_run"
    assert task.tool == "run_python"
    assert task.arguments == {"code": "print(1)"}
    assert task.argv == []


def test_skill_run_task_requires_arguments() -> None:
    with pytest.raises(ValidationError):
        AgentTaskCreate(device_id=uuid.uuid4(), kind="skill_run", tool="run_python")


def test_skill_run_task_rejects_invalid_kind() -> None:
    with pytest.raises(ValidationError):
        AgentTaskCreate(device_id=uuid.uuid4(), kind="bogus", argv=["ls"])


# --- 3. WS frame -------------------------------------------------------------


def test_task_message_includes_tool_for_skill_run() -> None:
    task = AgentTask(
        id=uuid.uuid4(),
        device_id=uuid.uuid4(),
        kind="skill_run",
        argv=[],
        cwd=None,
        tool="run_python",
        arguments={"code": "print(1)"},
        timeout_seconds=30,
    )
    message = _task_message(task)
    assert message["kind"] == "skill_run"
    assert message["tool"] == "run_python"
    assert message["arguments"] == {"code": "print(1)"}
    assert message["argv"] == []


# --- 4. device dispatch creates a real skill_run task ------------------------


async def test_device_code_skill_dispatches_skill_run(app, owner, monkeypatch) -> None:
    monkeypatch.setattr("app.services.device_routing._ROUTE_MAX_WAIT_SECONDS", 6.0)
    monkeypatch.setattr("app.services.device_routing._POLL_INTERVAL_SECONDS", 0.02)

    fake = _EventSocket()
    # Only ``skill.run`` is required for dispatch; the bound user-skill device
    # marker drives it, not the catalog ``code.compile`` availability gate.
    await _add_online_device(app, owner, ["skill.run"], fake)
    await _bind_user_skill(app, owner, executors=["device"])

    skill = _device_run_python_skill()
    call = _code_call("call-rp", confirm=True)

    session, user, conv = await _new_chat(app, owner, agent_key="curator")

    async def run_outcome():
        return await _execute_tool_call(
            session,
            user,
            conv,
            {skill.key: skill},
            call,
            app.state.settings,
            app.state.agent_connections,
            approval=approval_for(user, conv, skill.key, {"code": "print(1)"}),
        )

    async def device_answers():
        await fake.event.wait()
        task_id = uuid.UUID(fake.sent[0]["id"])
        await asyncio.sleep(0.05)
        async with app.state.db.session_factory() as apply_session:
            await apply_task_result(
                apply_session, task_id, status="ok", exit_code=0, output="42\n", error=None
            )

    outcome, _ = await asyncio.gather(run_outcome(), device_answers())
    assert outcome.status == "ok"
    assert "42" in outcome.content

    async with app.state.db.session_factory() as session2:
        rows = await session2.scalars(select(AgentTask).where(AgentTask.kind == "skill_run"))
        tasks = list(rows)
    assert len(tasks) == 1
    assert tasks[0].tool == "run_python"


# --- 5. no online device -> gate blocks --------------------------------------


async def test_device_code_skill_blocked_without_online_device(app, owner, monkeypatch) -> None:
    await _bind_user_skill(app, owner, executors=["device"])
    skill = _device_run_python_skill()
    call = _code_call("call-rp", confirm=True)

    served: list[dict] = []

    async def fake_handler(ctx, args):
        served.append(args)
        return SkillResult(summary="server-run")

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: fake_handler)

    session, user, conv = await _new_chat(app, owner, agent_key="curator")
    outcome = await _execute_tool_call(
        session,
        user,
        conv,
        {skill.key: skill},
        call,
        app.state.settings,
        {},
        approval=approval_for(user, conv, skill.key, {"code": "print(1)"}),
    )
    assert outcome.status == "error"
    assert "требуется устройство" in outcome.content
    async with app.state.db.session_factory() as session2:
        rows = await session2.scalars(select(AgentTask).where(AgentTask.kind == "skill_run"))
        assert list(rows) == []

    # J.7 #4: no device means NO server fallback for a device-marked user skill.
    assert not served, "device-only user skill must not fall back to the server handler"


async def test_device_dispatch_timeout_is_error_not_stream_abort(app, owner, monkeypatch) -> None:
    """A raising dispatch (SpeechDeviceUnavailableError past its deadline) becomes
    an honest tool error via _record_error, not an exception out of the SSE loop,
    and never falls back to the server handler."""
    fake = _EventSocket()
    await _add_online_device(app, owner, ["skill.run"], fake)
    await _bind_user_skill(app, owner, executors=["device"])

    skill = _device_run_python_skill()
    call = _code_call("call-rp", confirm=True)

    served: list[dict] = []

    async def fake_handler(ctx, args):
        served.append(args)
        return SkillResult(summary="server-run")

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: fake_handler)

    from app.services.device_routing import SpeechDeviceUnavailableError

    async def raising_dispatch(*args, **kwargs):
        raise SpeechDeviceUnavailableError("device did not answer within the routing deadline")

    # Patch at the module where the lazy import reads from so the tool loop picks
    # up the raised path.
    monkeypatch.setattr("app.services.device_routing.dispatch_and_wait", raising_dispatch)

    session, user, conv = await _new_chat(app, owner, agent_key="curator")
    outcome = await _execute_tool_call(
        session,
        user,
        conv,
        {skill.key: skill},
        call,
        app.state.settings,
        app.state.agent_connections,
        approval=approval_for(user, conv, skill.key, {"code": "print(1)"}),
    )
    assert outcome.status == "error"
    assert "устройство не ответило" in outcome.content
    assert not served, "timeout must not fall through to the server handler"


# --- 6. Platform run_python stays on the server ------------------------------


async def test_platform_run_python_stays_server_side(app, owner, monkeypatch) -> None:
    platform = next(s for s in load_skills() if s.key == "run_python")
    assert platform.executors == ("server",)

    served: list[dict] = []

    async def fake_handler(ctx, args):
        served.append(args)
        return SkillResult(summary="server-run")

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: fake_handler)

    call = _code_call("call-rp", confirm=True)
    session, user, conv = await _new_chat(app, owner)
    outcome = await _execute_tool_call(
        session,
        user,
        conv,
        {platform.key: platform},
        call,
        app.state.settings,
        {},
        approval=approval_for(user, conv, platform.key, {"code": "print(1)"}),
    )
    assert outcome.status == "ok"
    assert "server-run" in outcome.content
    assert served, "server handler must run for Platform run_python"

    async with app.state.db.session_factory() as session2:
        rows = await session2.scalars(select(AgentTask).where(AgentTask.kind == "skill_run"))
        assert list(rows) == []


# --- 7. default user-skill (no code marker) does not route -------------------


async def test_default_user_skill_no_marker_does_not_route(app, owner, monkeypatch) -> None:
    fake = _EventSocket()
    await _add_online_device(app, owner, ["code.compile", "skill.run"], fake)
    # No executors marker on the bound user skill -> default (server) behavior,
    # even though the catalog grants run_python to the server.
    await _bind_user_skill(app, owner, executors=None)

    skill = _device_run_python_skill()
    call = _code_call("call-rp", confirm=True)

    served: list[dict] = []

    async def fake_handler(ctx, args):
        served.append(args)
        return SkillResult(summary="server-result")

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: fake_handler)

    session, user, conv = await _new_chat(app, owner, agent_key="curator")
    outcome = await _execute_tool_call(
        session,
        user,
        conv,
        {skill.key: skill},
        call,
        app.state.settings,
        app.state.agent_connections,
        approval=approval_for(user, conv, skill.key, {"code": "print(1)"}),
    )
    assert outcome.status == "ok"
    assert "server-result" in outcome.content
    assert served, "no marker means the server handler (not the device) runs"

    async with app.state.db.session_factory() as session2:
        rows = await session2.scalars(select(AgentTask).where(AgentTask.kind == "skill_run"))
        assert list(rows) == []


# --- 8. migration coexistence -------------------------------------------------


def test_migration_0056_chains_after_0055() -> None:
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0056_user_skill_executors.py"
    text = path.read_text(encoding="utf-8")
    assert 'revision: str = "0056_user_skill_executors"' in text
    assert 'down_revision: str | None = "0055_user_skills"' in text
    assert "executors" in text
