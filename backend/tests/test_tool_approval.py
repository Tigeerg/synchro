"""Tool consent must come from the user, never from the model (BUG-046).

A model can put any string into tool arguments, so ``{"confirm": true}`` cannot
be treated as the user's approval. These tests pin the server-side rule:

* a model-supplied ``confirm`` is ignored and the call waits as ``pending``;
* the UI resolves exactly the stored action, once;
* changing the arguments does not inherit the old approval;
* the explicit owner policy ``auto_approve_skills`` still works;
* the device route is not reachable before the approval gate.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models.chat import Conversation
from app.models.pending_tool import PendingTool
from app.models.user import User
from app.services.ai.base import ToolCall
from app.services.attachments import attach_file, get_or_create_attachments_project
from app.services.chat import _execute_tool_call, _resolve_skills
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file
from app.skills.handlers import SkillResult
from tests.conftest import register_second_user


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


async def _setup_many(app, owner: dict, names: list[str]):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await get_or_create_attachments_project(session, app.state.settings, user)
        conversation = Conversation(user_id=user.id, model="test-model", project_id=None)
        session.add(conversation)
        await session.flush()
        ids = []
        for name in names:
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
            ids.append(row.id)
        await session.commit()
        return conversation.id, ids


async def _delete_call(app, owner: dict, conversation_id, arguments: dict) -> tuple:
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        allowed = {skill.key: skill for skill in _resolve_skills(conversation, app.state.settings)}
        call = ToolCall(id="c1", name="delete_file", arguments=json.dumps(arguments))
        outcome = await _execute_tool_call(
            session, user, conversation, allowed, call, settings=app.state.settings
        )
        await session.commit()
        return outcome


async def _file_exists(app, file_id: uuid.UUID) -> bool:
    from app.models.workspace import WorkspaceFile

    async with app.state.db.session_factory() as session:
        return await session.get(WorkspaceFile, file_id) is not None


async def _pending_status(app, pending_id: uuid.UUID) -> str:
    async with app.state.db.session_factory() as session:
        row = await session.get(PendingTool, pending_id)
        assert row is not None
        return row.status


async def test_model_confirm_is_not_user_consent(app, owner) -> None:
    conversation_id, file_id = await _setup(app, owner, "model-consent.txt")

    outcome = await _delete_call(
        app, owner, conversation_id, {"name": "model-consent.txt", "confirm": True}
    )

    assert outcome.status == "pending", outcome.content
    assert outcome.pending_tool_id is not None
    assert await _file_exists(app, file_id), "the model must not delete the file by itself"


async def test_approval_bound_to_other_arguments_is_rejected(app, owner) -> None:
    conversation_id, file_id = await _setup(app, owner, "bound.txt")

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        allowed = {skill.key: skill for skill in _resolve_skills(conversation, app.state.settings)}
        # An approval issued for a different file cannot execute this call.
        from app.services.tool_approval import ToolApproval

        wrong = ToolApproval.issue(
            user_id=user.id,
            conversation_id=conversation.id,
            skill_key="delete_file",
            arguments={"name": "other.txt"},
        )
        outcome = await _execute_tool_call(
            session,
            user,
            conversation,
            allowed,
            ToolCall(id="bound", name="delete_file", arguments=json.dumps({"name": "bound.txt"})),
            settings=app.state.settings,
            approval=wrong,
        )
        await session.commit()

    assert outcome.status == "error"
    assert "подтверждение" in outcome.content
    assert await _file_exists(app, file_id)


async def test_approved_action_replay_returns_stored_result(app, owner, client) -> None:
    conversation_id, file_id = await _setup(app, owner, "once.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "once.txt"})
    assert pending.status == "pending"

    url = f"/api/v1/conversations/{conversation_id}/pending-tools/{pending.pending_tool_id}/resolve"
    first = await client.post(url, json={"approve": True}, headers=owner["headers"])
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "approved"
    assert not await _file_exists(app, file_id)

    second = await client.post(url, json={"approve": True}, headers=owner["headers"])
    assert second.status_code == 200
    repeated = second.json()
    assert repeated["status"] == "approved"
    assert repeated["already_resolved"] is True
    assert repeated["result"]


async def test_resolve_with_changed_arguments_does_not_reuse_approval(app, owner, client) -> None:
    conversation_id, file_id = await _setup(app, owner, "approved.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "approved.txt"})
    assert pending.status == "pending"

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/pending-tools/{pending.pending_tool_id}/resolve",
        json={"approve": True, "arguments": {"name": "other.txt"}},
        headers=owner["headers"],
    )

    assert response.status_code == 409, response.text
    assert await _file_exists(app, file_id), "changed arguments must not execute"
    assert await _pending_status(app, pending.pending_tool_id) == "pending"


async def test_explicit_auto_approve_policy_still_runs_without_a_dialog(app, owner) -> None:
    conversation_id, file_id = await _setup(app, owner, "auto.txt")
    settings = app.state.settings
    previous = list(settings.auto_approve_skills or [])
    settings.auto_approve_skills = ["delete_file"]
    try:
        # No `confirm` argument at all: the owner policy is the only approval.
        outcome = await _delete_call(app, owner, conversation_id, {"name": "auto.txt"})
    finally:
        settings.auto_approve_skills = previous

    assert outcome.status == "ok", outcome.content
    assert not await _file_exists(app, file_id)


async def test_failed_approval_is_recorded_as_failed(app, owner, client, monkeypatch) -> None:
    from app.skills.handlers import SkillError

    conversation_id, file_id = await _setup(app, owner, "fails.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "fails.txt"})
    assert pending.status == "pending"

    async def failing_handler(context, arguments):
        raise SkillError("storage is unavailable")

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: failing_handler)

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/pending-tools/{pending.pending_tool_id}/resolve",
        json={"approve": True},
        headers=owner["headers"],
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "failed"
    assert "storage is unavailable" in body["result"]
    assert await _file_exists(app, file_id)
    assert await _pending_status(app, pending.pending_tool_id) == "failed"


async def test_concurrent_approve_and_reject_resolve_once(app, owner, client) -> None:
    conversation_id, file_id = await _setup(app, owner, "race.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "race.txt"})
    action_url = f"/api/v1/conversations/{conversation_id}/pending-tools/{pending.pending_tool_id}"
    url = f"{action_url}/resolve"

    approve, reject = await asyncio.gather(
        client.post(url, json={"approve": True}, headers=owner["headers"]),
        client.post(url, json={"approve": False}, headers=owner["headers"]),
    )

    assert approve.status_code in {200, 202}, approve.text
    assert reject.status_code in {200, 202}, reject.text
    statuses = [approve.json().get("status"), reject.json().get("status")]
    assert any(status in {"approved", "rejected"} for status in statuses)

    # The final row is a single consistent decision; file state matches it.
    final = await client.get(action_url, headers=owner["headers"])
    assert final.status_code == 200
    if final.json()["status"] == "approved":
        assert not await _file_exists(app, file_id)
    else:
        assert final.json()["status"] == "rejected"
        assert await _file_exists(app, file_id)


async def test_approved_device_skill_runs_after_resolve(app, owner, client) -> None:
    """The resolve path must pass live device connections to the tool loop.

    After BUG-046 the dialog is the only consent path, so a device-only confirm
    skill that cannot dispatch from resolve would be impossible to execute.
    """
    from app.models.agent import AgentTask
    from app.services.agents import apply_task_result
    from tests.test_skill_run import (
        _add_online_device,
        _bind_user_skill,
        _device_run_python_skill,
        _new_chat,
    )

    class _Socket:
        def __init__(self) -> None:
            self.sent: list[dict] = []
            self.event = asyncio.Event()

        async def send_json(self, message: dict) -> None:
            self.sent.append(message)
            self.event.set()

    # This test pins the consent dialog for run_python; routine workspace tools
    # are auto-approved by default, so exclude it from the default list here.
    app.state.settings.auto_approve_skills = [
        item for item in app.state.settings.auto_approve_skills if item != "run_python"
    ]
    fake = _Socket()
    await _add_online_device(app, owner, ["skill.run"], fake)
    await _bind_user_skill(app, owner, executors=["device"], agent_key="developer")
    skill = _device_run_python_skill()

    session, user, conversation = await _new_chat(app, owner, agent_key="developer")
    pending = await _execute_tool_call(
        session,
        user,
        conversation,
        {skill.key: skill},
        ToolCall(id="device-1", name=skill.key, arguments=json.dumps({"code": "print(1)"})),
        app.state.settings,
        app.state.agent_connections,
    )
    assert pending.status == "pending"

    async def device_answers() -> None:
        await fake.event.wait()
        task_id = uuid.UUID(fake.sent[0]["id"])
        await asyncio.sleep(0.05)
        async with app.state.db.session_factory() as apply_session:
            await apply_task_result(
                apply_session, task_id, status="ok", exit_code=0, output="42\n", error=None
            )

    responder = asyncio.create_task(device_answers())
    response = await client.post(
        f"/api/v1/conversations/{conversation.id}/pending-tools/{pending.pending_tool_id}/resolve",
        json={"approve": True},
        headers=owner["headers"],
    )
    await responder

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    assert response.json()["result"] == "Выполнено на устройстве"
    assert response.json()["detail"] == "42\n"
    async with app.state.db.session_factory() as check:
        rows = await check.scalars(select(AgentTask).where(AgentTask.kind == "skill_run"))
        assert len(list(rows)) == 1


async def test_list_restores_multiple_pending_and_keeps_results(app, owner, client) -> None:
    conversation_id, _ = await _setup_many(app, owner, ["a.txt", "b.txt"])
    first = await _delete_call(app, owner, conversation_id, {"name": "a.txt"})
    second = await _delete_call(app, owner, conversation_id, {"name": "b.txt"})
    list_url = f"/api/v1/conversations/{conversation_id}/pending-tools"

    listing = await client.get(list_url, headers=owner["headers"])
    assert listing.status_code == 200, listing.text
    items = {item["id"]: item for item in listing.json()["items"]}
    assert set(items) == {str(first.pending_tool_id), str(second.pending_tool_id)}
    assert all(item["status"] == "pending" for item in items.values())

    one = await client.get(f"{list_url}/{second.pending_tool_id}", headers=owner["headers"])
    assert one.status_code == 200
    assert one.json()["skill_key"] == "delete_file"

    rejected = await client.post(
        f"{list_url}/{first.pending_tool_id}/resolve",
        json={"approve": False},
        headers=owner["headers"],
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    after = await client.get(list_url, headers=owner["headers"])
    by_id = {item["id"]: item for item in after.json()["items"]}
    assert by_id[str(first.pending_tool_id)]["status"] == "rejected"
    assert by_id[str(first.pending_tool_id)]["result"] == "Отклонено пользователем."
    assert by_id[str(second.pending_tool_id)]["status"] == "pending"

    other = await register_second_user(client)
    assert (await client.get(list_url, headers=other["headers"])).status_code == 404
    foreign_one = await client.get(f"{list_url}/{second.pending_tool_id}", headers=other["headers"])
    assert foreign_one.status_code == 404


async def test_repeated_resolve_returns_result_without_second_execution(
    app, owner, client, monkeypatch
) -> None:
    conversation_id, _ = await _setup(app, owner, "once.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "once.txt"})
    calls: list[dict] = []

    async def handler(context, arguments):
        calls.append(arguments)
        return SkillResult(summary="executed once", payload={})

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    url = f"/api/v1/conversations/{conversation_id}/pending-tools/{pending.pending_tool_id}/resolve"

    first = await client.post(url, json={"approve": True}, headers=owner["headers"])
    second = await client.post(url, json={"approve": True}, headers=owner["headers"])

    assert first.status_code == 200
    assert first.json()["status"] == "approved"
    assert first.json()["result"] == "executed once"
    assert second.status_code == 200
    assert second.json()["already_resolved"] is True
    assert second.json()["status"] == "approved"
    assert second.json()["result"] == "executed once"
    assert len(calls) == 1, "a repeated resolve must not execute the action again"


async def test_concurrent_approvals_execute_the_action_once(
    app, owner, client, monkeypatch
) -> None:
    conversation_id, _ = await _setup(app, owner, "concurrent-once.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "concurrent-once.txt"})
    calls: list[dict] = []

    async def handler(context, arguments):
        calls.append(arguments)
        await asyncio.sleep(0.1)
        return SkillResult(summary="concurrent once", payload={})

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    url = f"/api/v1/conversations/{conversation_id}/pending-tools/{pending.pending_tool_id}/resolve"

    first, second = await asyncio.gather(
        client.post(url, json={"approve": True}, headers=owner["headers"]),
        client.post(url, json={"approve": True}, headers=owner["headers"]),
    )

    assert first.status_code in {200, 202}
    assert second.status_code in {200, 202}
    assert len(calls) == 1, "concurrent approvals must not execute twice"


async def test_resolve_of_fresh_executing_returns_202(app, owner, client, monkeypatch) -> None:
    conversation_id, _ = await _setup(app, owner, "running.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "running.txt"})
    async with app.state.db.session_factory() as session:
        row = await session.get(PendingTool, pending.pending_tool_id)
        assert row is not None
        row.status = "executing"
        row.started_at = datetime.now(UTC)
        await session.commit()

    calls: list[dict] = []

    async def handler(context, arguments):
        calls.append(arguments)
        return SkillResult(summary="should not run", payload={})

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    url = f"/api/v1/conversations/{conversation_id}/pending-tools/{pending.pending_tool_id}/resolve"

    response = await client.post(url, json={"approve": True}, headers=owner["headers"])

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "executing"
    assert calls == []


async def test_opposite_decision_after_completion_reports_conflict(app, owner, client) -> None:
    conversation_id, file_id = await _setup(app, owner, "conflict.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "conflict.txt"})
    url = f"/api/v1/conversations/{conversation_id}/pending-tools/{pending.pending_tool_id}/resolve"

    rejected = await client.post(url, json={"approve": False}, headers=owner["headers"])
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    late_approve = await client.post(url, json={"approve": True}, headers=owner["headers"])
    assert late_approve.status_code == 200
    body = late_approve.json()
    assert body["status"] == "rejected"
    assert body["already_resolved"] is True
    assert body["conflict"] is True
    assert await _file_exists(app, file_id)


async def test_lifespan_startup_marks_orphaned_executing(app, owner) -> None:
    conversation_id, _ = await _setup(app, owner, "lifespan.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "lifespan.txt"})
    async with app.state.db.session_factory() as session:
        row = await session.get(PendingTool, pending.pending_tool_id)
        assert row is not None
        row.status = "executing"
        row.started_at = datetime.now(UTC)
        await session.commit()

    async with app.router.lifespan_context(app):
        pass

    async with app.state.db.session_factory() as session:
        refreshed = await session.get(PendingTool, pending.pending_tool_id)
        assert refreshed is not None
        assert refreshed.status == "unknown"
        assert "не повторяется" in (refreshed.result or "")


async def test_startup_marks_orphaned_executing_as_unknown(app, owner) -> None:
    from app.services.pending_tools import mark_orphaned_executing

    conversation_id, _ = await _setup(app, owner, "orphan.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "orphan.txt"})
    async with app.state.db.session_factory() as session:
        row = await session.get(PendingTool, pending.pending_tool_id)
        assert row is not None
        row.status = "executing"
        row.started_at = datetime.now(UTC)
        await session.commit()

        marked = await mark_orphaned_executing(session)
        await session.commit()
        assert marked == 1
        session.expire_all()
        refreshed = await session.get(PendingTool, pending.pending_tool_id)
        assert refreshed is not None
        assert refreshed.status == "unknown"
        assert "не повторяется" in (refreshed.result or "")


async def test_stale_executing_becomes_unknown_and_is_not_retried(
    app, owner, client, monkeypatch
) -> None:
    conversation_id, _ = await _setup(app, owner, "stale.txt")
    pending = await _delete_call(app, owner, conversation_id, {"name": "stale.txt"})

    async with app.state.db.session_factory() as session:
        row = await session.get(PendingTool, pending.pending_tool_id)
        assert row is not None
        row.status = "executing"
        row.started_at = datetime.now(UTC) - timedelta(hours=2)
        await session.commit()

    calls: list[dict] = []

    async def handler(context, arguments):
        calls.append(arguments)
        return SkillResult(summary="should not run", payload={})

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    settings = app.state.settings
    previous = settings.pending_tool_stale_seconds
    settings.pending_tool_stale_seconds = 60
    list_url = f"/api/v1/conversations/{conversation_id}/pending-tools"
    resolve_url = f"{list_url}/{pending.pending_tool_id}/resolve"
    try:
        listing = await client.get(list_url, headers=owner["headers"])
        assert listing.status_code == 200
        item = next(
            it for it in listing.json()["items"] if it["id"] == str(pending.pending_tool_id)
        )
        assert item["status"] == "unknown"
        assert "не повторяется" in item["result"]

        response = await client.post(resolve_url, json={"approve": True}, headers=owner["headers"])
        assert response.status_code == 200
        assert response.json()["status"] == "unknown"
        assert response.json()["already_resolved"] is True
        assert calls == [], "an unknown action must never be retried automatically"
    finally:
        settings.pending_tool_stale_seconds = previous


async def test_model_confirm_cannot_reach_the_device_route(app, owner, monkeypatch) -> None:
    from tests.test_skill_run import (
        _add_online_device,
        _bind_user_skill,
        _device_run_python_skill,
        _new_chat,
    )

    class _Socket:
        async def send_json(self, message: dict) -> None:
            self.sent = message

    await _add_online_device(app, owner, ["skill.run"], _Socket())
    await _bind_user_skill(app, owner, executors=["device"])
    skill = _device_run_python_skill()

    # Exercise the confirm gate itself: run_python is in the default routine
    # auto-approve list, so remove it for this simulation of a gated skill.
    app.state.settings.auto_approve_skills = [
        item for item in app.state.settings.auto_approve_skills if item != "run_python"
    ]
    dispatched: list[str] = []

    async def fake_dispatch(*args, **kwargs):
        dispatched.append(kwargs.get("tool", "?"))
        raise AssertionError("the device must not be reached without user approval")

    monkeypatch.setattr("app.services.device_routing.dispatch_and_wait", fake_dispatch)

    session, user, conversation = await _new_chat(app, owner, agent_key="curator")
    outcome = await _execute_tool_call(
        session,
        user,
        conversation,
        {skill.key: skill},
        ToolCall(
            id="device-confirm",
            name=skill.key,
            arguments=json.dumps({"code": "print(1)", "confirm": True}),
        ),
        app.state.settings,
        app.state.agent_connections,
    )

    assert outcome.status == "pending", outcome.content
    assert dispatched == []
