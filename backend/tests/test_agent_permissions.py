"""Unified tool permission policy: project allow/ask/deny and evaluation (Stage 4)."""

from __future__ import annotations

import uuid

import httpx
import pytest

from app.models.chat import Conversation
from app.models.project import Project
from app.models.user import User
from app.services.agent_permissions import (
    evaluate,
    list_permissions,
    project_decision,
    resource_for,
    revoke_permission,
    set_permission,
)
from app.services.ai.base import ToolCall
from app.services.chat import _execute_tool_call, _resolve_skills
from app.skills.handlers import SkillContext
from app.skills.registry import Skill
from tests.conftest import register_second_user


def _skill(key: str, danger: str) -> Skill:
    return Skill(
        key=key,
        name=key,
        description="test",
        danger=danger,
        input_schema={"type": "object"},
        tier="base",
    )


@pytest.fixture
async def ctx(app, owner):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Perms")
        session.add(project)
        await session.flush()
        conversation = Conversation(user_id=user.id, model="test-model", project_id=project.id)
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        yield (
            SkillContext(
                session=session,
                user=user,
                conversation=conversation,
                settings=app.state.settings,
            ),
            project,
        )


async def _call(context: SkillContext, name: str, arguments: str, *, danger_status: str = "ok"):
    allowed = {
        skill.key: skill for skill in _resolve_skills(context.conversation, context.settings)
    }
    outcome = await _execute_tool_call(
        context.session,
        context.user,
        context.conversation,
        allowed,
        ToolCall(id="c1", name=name, arguments=arguments),
        settings=context.settings,
    )
    return outcome


async def test_catalog_defaults(ctx) -> None:
    context, _project = ctx
    safe = await evaluate(context.session, context.conversation, _skill("x", "safe"), {}, None)
    assert (safe.decision, safe.source) == ("allow", "catalog")
    confirm = await evaluate(
        context.session, context.conversation, _skill("y", "confirm"), {}, None
    )
    assert (confirm.decision, confirm.source) == ("ask", "catalog")
    critical = await evaluate(
        context.session, context.conversation, _skill("z", "critical"), {}, None
    )
    assert (critical.decision, critical.source) == ("deny", "critical")


async def test_resource_for_picks_folder_like_keys() -> None:
    assert resource_for({"folder": "Docs"}) == "Docs"
    assert resource_for({"name": "a.txt"}) == ""
    assert resource_for({"folder": ""}) == ""


async def test_project_permission_scopes_resource(ctx) -> None:
    context, project = ctx
    await set_permission(
        context.session,
        context.user,
        project.id,
        skill_key="write_file",
        resource_pattern="Docs",
        decision="allow",
    )
    assert (
        await project_decision(context.session, project.id, "write_file", "Docs")
    ).decision == "allow"
    assert (
        await project_decision(context.session, project.id, "write_file", "Docs/2026")
    ).decision == "allow"
    assert await project_decision(context.session, project.id, "write_file", "Other") is None
    assert await project_decision(context.session, project.id, "git_commit", "Docs") is None


async def test_most_specific_pattern_wins(ctx) -> None:
    context, project = ctx
    await set_permission(
        context.session,
        context.user,
        project.id,
        skill_key="write_file",
        resource_pattern="",
        decision="ask",
    )
    await set_permission(
        context.session,
        context.user,
        project.id,
        skill_key="write_file",
        resource_pattern="Docs",
        decision="allow",
    )
    broad = await project_decision(context.session, project.id, "write_file", "Other")
    narrow = await project_decision(context.session, project.id, "write_file", "Docs")
    assert broad is not None and broad.decision == "ask"
    assert narrow is not None and narrow.decision == "allow"


async def test_project_allow_executes_confirm_without_pending(ctx) -> None:
    context, project = ctx
    assert (await _call(context, "create_project", '{"name": "X"}')).status == "pending"

    await set_permission(
        context.session,
        context.user,
        project.id,
        skill_key="create_project",
        resource_pattern="",
        decision="allow",
    )
    outcome = await _call(context, "create_project", '{"name": "Y"}')
    assert outcome.status == "ok", outcome.content
    assert outcome.pending_tool_id is None


async def test_project_allow_does_not_unlock_critical(ctx) -> None:
    context, project = ctx
    await set_permission(
        context.session,
        context.user,
        project.id,
        skill_key="dangerous_tool",
        resource_pattern="",
        decision="allow",
    )
    decision = await evaluate(
        context.session, context.conversation, _skill("dangerous_tool", "critical"), {}, None
    )
    assert (decision.decision, decision.source) == ("deny", "critical")


async def test_project_deny_blocks_safe_skill_and_confirm_is_not_consent(ctx) -> None:
    context, project = ctx
    await set_permission(
        context.session,
        context.user,
        project.id,
        skill_key="list_projects",
        resource_pattern="",
        decision="deny",
    )

    denied = await _call(context, "list_projects", "{}")
    assert denied.status == "error"
    assert "запрещён политикой" in denied.content

    forged = await _call(context, "list_projects", '{"confirm": true}')
    assert forged.status == "error"
    assert "запрещён политикой" in forged.content


async def test_revoke_restores_catalog_behaviour(ctx) -> None:
    context, project = ctx
    await set_permission(
        context.session,
        context.user,
        project.id,
        skill_key="list_projects",
        resource_pattern="",
        decision="deny",
    )
    assert (await _call(context, "list_projects", "{}")).status == "error"

    assert await revoke_permission(context.session, project.id, skill_key="list_projects")
    remaining = await list_permissions(context.session, project.id)
    assert remaining == []
    assert (await _call(context, "list_projects", "{}")).status == "ok"


async def test_auto_approve_still_allows_confirm(ctx) -> None:
    context, _project = ctx
    if context.settings is None:
        return
    context.settings.auto_approve_skills = ["create_project"]
    try:
        outcome = await _call(context, "create_project", '{"name": "Auto"}')
        assert outcome.status == "ok", outcome.content
    finally:
        context.settings.auto_approve_skills = []


async def test_permissions_api_is_owner_scoped(app, client: httpx.AsyncClient, owner) -> None:
    project = await client.post(
        "/api/v1/projects", json={"name": "API perms"}, headers=owner["headers"]
    )
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]

    put = await client.put(
        f"/api/v1/projects/{project_id}/permissions",
        json={"skill_key": "list_projects", "resource_pattern": "", "decision": "deny"},
        headers=owner["headers"],
    )
    assert put.status_code == 200, put.text
    assert put.json()["decision"] == "deny"

    listed = await client.get(
        f"/api/v1/projects/{project_id}/permissions", headers=owner["headers"]
    )
    assert listed.status_code == 200, listed.text
    assert [row["skill_key"] for row in listed.json()] == ["list_projects"]

    removed = await client.delete(
        f"/api/v1/projects/{project_id}/permissions?skill_key=list_projects",
        headers=owner["headers"],
    )
    assert removed.status_code == 204

    second = await register_second_user(client)
    foreign = await client.get(
        f"/api/v1/projects/{project_id}/permissions", headers=second["headers"]
    )
    assert foreign.status_code == 404
