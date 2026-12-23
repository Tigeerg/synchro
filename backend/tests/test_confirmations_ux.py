"""Confirmation UX C1+C2: allow-project/chat rules and conversation permissions."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app.models.chat import Conversation
from app.models.conversation_permission import ConversationToolPermission
from app.models.project import Project
from app.models.project_permission import ProjectToolPermission
from app.models.user import User
from app.services.agent_permissions import (
    conversation_decision,
    evaluate,
    list_conversation_permissions,
    revoke_conversation_permission,
    set_conversation_permission,
    set_permission,
)
from app.services.ai.base import ToolCall
from app.services.chat import _execute_tool_call, _resolve_skills
from app.skills.handlers import SkillResult
from app.skills.registry import Skill, get_skill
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


async def _create_conversation(client: httpx.AsyncClient, headers: dict, **extra) -> dict:
    response = await client.post(
        "/api/v1/conversations",
        json={"model": "test-model", **extra},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _pending_create_project(app, owner: dict, conversation_id: uuid.UUID) -> uuid.UUID:
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        allowed = {skill.key: skill for skill in _resolve_skills(conversation, app.state.settings)}
        outcome = await _execute_tool_call(
            session,
            user,
            conversation,
            allowed,
            ToolCall(id="c1", name="create_project", arguments=json.dumps({"name": "Pending"})),
            settings=app.state.settings,
        )
        assert outcome.status == "pending", outcome.content
        assert outcome.pending_tool_id is not None
        await session.commit()
        return uuid.UUID(str(outcome.pending_tool_id))


async def _count_rows(app, model) -> int:
    async with app.state.db.session_factory() as session:
        return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def test_evaluate_conversation_rules_priority_expiry_and_revoke(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Conversation rules")
        session.add(project)
        await session.flush()
        plain = Conversation(user_id=user.id, model="test-model", project_id=None)
        project_chat = Conversation(user_id=user.id, model="test-model", project_id=project.id)
        session.add_all([plain, project_chat])
        await session.commit()

        confirm_skill = _skill("create_project", "confirm")
        safe_skill = _skill("list_projects", "safe")
        critical_skill = _skill("dangerous_tool", "critical")

        base = await evaluate(session, plain, confirm_skill, {}, None)
        assert (base.decision, base.source) == ("ask", "catalog")
        # Routine confirm tools are auto-approved by default settings; guarded
        # ones (e.g. create_project here) still ask. Explicit rules override.
        routine = await evaluate(session, plain, _skill("doc_edit", "confirm"), {}, None)
        assert (routine.decision, routine.source) == ("ask", "catalog")
        if app.state.settings.auto_approve_skills:
            routine = await evaluate(
                session, plain, _skill("doc_edit", "confirm"), {}, app.state.settings
            )
            assert (routine.decision, routine.source) == ("allow", "auto_approve")

        await set_conversation_permission(
            session,
            user,
            plain.id,
            skill_key="create_project",
            resource_pattern="",
            decision="allow",
        )
        allowed = await evaluate(session, plain, confirm_skill, {}, None)
        assert (allowed.decision, allowed.source) == ("allow", "conversation")

        await set_conversation_permission(
            session,
            user,
            plain.id,
            skill_key="list_projects",
            resource_pattern="",
            decision="ask",
        )
        asked = await evaluate(session, plain, safe_skill, {}, None)
        assert (asked.decision, asked.source) == ("ask", "conversation")

        await set_conversation_permission(
            session,
            user,
            plain.id,
            skill_key="list_projects",
            resource_pattern="",
            decision="deny",
        )
        denied = await evaluate(session, plain, safe_skill, {}, None)
        assert (denied.decision, denied.source) == ("deny", "conversation")

        # Project rule has priority over a conversation rule for non-deny cases.
        await set_conversation_permission(
            session,
            user,
            project_chat.id,
            skill_key="create_project",
            resource_pattern="",
            decision="ask",
        )
        await set_permission(
            session,
            user,
            project.id,
            skill_key="create_project",
            resource_pattern="",
            decision="allow",
        )
        project_wins = await evaluate(session, project_chat, confirm_skill, {}, None)
        assert (project_wins.decision, project_wins.source) == ("allow", "project")

        # Deny from either level wins.
        await set_conversation_permission(
            session,
            user,
            project_chat.id,
            skill_key="create_project",
            resource_pattern="",
            decision="deny",
        )
        deny_wins = await evaluate(session, project_chat, confirm_skill, {}, None)
        assert (deny_wins.decision, deny_wins.source) == ("deny", "conversation")

        # Critical tools stay denied even with an allow rule.
        await set_conversation_permission(
            session,
            user,
            plain.id,
            skill_key="dangerous_tool",
            resource_pattern="",
            decision="allow",
        )
        critical = await evaluate(session, plain, critical_skill, {}, None)
        assert (critical.decision, critical.source) == ("deny", "critical")

        # Expired and revoked rules are ignored and not listed as active.
        expiry_chat = Conversation(user_id=user.id, model="test-model", project_id=None)
        session.add(expiry_chat)
        await session.flush()
        expired = await set_conversation_permission(
            session,
            user,
            expiry_chat.id,
            skill_key="create_project",
            resource_pattern="",
            decision="allow",
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        assert expired.expires_at is not None
        assert await conversation_decision(session, expiry_chat.id, "create_project", "") is None
        expired_decision = await evaluate(session, expiry_chat, confirm_skill, {}, None)
        assert (expired_decision.decision, expired_decision.source) == ("ask", "catalog")
        assert await list_conversation_permissions(session, expiry_chat.id) == []

        await set_conversation_permission(
            session,
            user,
            expiry_chat.id,
            skill_key="create_project",
            resource_pattern="",
            decision="allow",
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        future_decision = await evaluate(session, expiry_chat, confirm_skill, {}, None)
        assert (future_decision.decision, future_decision.source) == ("allow", "conversation")
        assert len(await list_conversation_permissions(session, expiry_chat.id)) == 1

        assert await revoke_conversation_permission(
            session, expiry_chat.id, skill_key="create_project"
        )
        assert not await revoke_conversation_permission(
            session, expiry_chat.id, skill_key="create_project"
        )
        revoked_decision = await evaluate(session, expiry_chat, confirm_skill, {}, None)
        assert (revoked_decision.decision, revoked_decision.source) == ("ask", "catalog")


async def test_conversation_permissions_api_owner_validation_upsert_revoke(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await _create_conversation(client, owner["headers"])
    chat_id = conversation["id"]
    base = f"/api/v1/conversations/{chat_id}/permissions"
    expires = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()

    anonymous = await client.get(base)
    assert anonymous.status_code == 401

    created = await client.put(
        base,
        json={
            "skill_key": "create_project",
            "resource_pattern": "",
            "decision": "allow",
            "expires_at": expires,
        },
        headers=owner["headers"],
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["skill_key"] == "create_project"
    assert body["decision"] == "allow"
    assert body["expires_at"] is not None

    listed = await client.get(base, headers=owner["headers"])
    assert listed.status_code == 200, listed.text
    assert [row["skill_key"] for row in listed.json()] == ["create_project"]
    assert listed.json()[0]["decision"] == "allow"

    updated = await client.put(
        base,
        json={
            "skill_key": "create_project",
            "resource_pattern": "",
            "decision": "deny",
        },
        headers=owner["headers"],
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["decision"] == "deny"
    assert updated.json()["expires_at"] is None
    again = await client.get(base, headers=owner["headers"])
    assert len(again.json()) == 1

    invalid_skill = await client.put(
        base,
        json={"skill_key": "no_such_skill", "decision": "allow"},
        headers=owner["headers"],
    )
    assert invalid_skill.status_code == 422, invalid_skill.text

    invalid_decision = await client.put(
        base,
        json={"skill_key": "create_project", "decision": "maybe"},
        headers=owner["headers"],
    )
    assert invalid_decision.status_code == 422, invalid_decision.text

    removed = await client.delete(f"{base}?skill_key=create_project", headers=owner["headers"])
    assert removed.status_code == 204
    removed_again = await client.delete(
        f"{base}?skill_key=create_project", headers=owner["headers"]
    )
    assert removed_again.status_code == 204
    assert (await client.get(base, headers=owner["headers"])).json() == []

    second = await register_second_user(client)
    for method in ("get", "put", "delete"):
        if method == "get":
            response = await client.get(base, headers=second["headers"])
        elif method == "put":
            response = await client.put(
                base,
                json={"skill_key": "create_project", "decision": "allow"},
                headers=second["headers"],
            )
        else:
            response = await client.delete(
                f"{base}?skill_key=create_project", headers=second["headers"]
            )
        assert response.status_code == 404, (method, response.text)


async def test_resolve_remember_conversation_allows_next_call_and_does_not_duplicate(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    conversation = await _create_conversation(client, owner["headers"])
    chat_id = uuid.UUID(conversation["id"])
    pending_id = await _pending_create_project(app, owner, chat_id)
    calls: list[str] = []

    async def handler(context, arguments):
        calls.append("run")
        return SkillResult(summary="remembered", payload={})

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    url = f"/api/v1/conversations/{chat_id}/pending-tools/{pending_id}/resolve"

    first = await client.post(
        url,
        json={"approve": True, "remember": "conversation"},
        headers=owner["headers"],
    )
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "approved"
    assert calls == ["run"]
    assert await _count_rows(app, ConversationToolPermission) == 1

    repeated = await client.post(
        url,
        json={"approve": True, "remember": "conversation"},
        headers=owner["headers"],
    )
    assert repeated.status_code == 200
    assert repeated.json()["already_resolved"] is True
    assert calls == ["run"]
    assert await _count_rows(app, ConversationToolPermission) == 1

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, chat_id)
        assert conv is not None
        row = await session.scalar(
            select(ConversationToolPermission).where(
                ConversationToolPermission.conversation_id == chat_id
            )
        )
        assert row is not None
        assert (row.skill_key, row.resource_pattern, row.decision) == (
            "create_project",
            "",
            "allow",
        )
        assert row.revoked_at is None and row.expires_at is None
        skill = get_skill("create_project")
        assert skill is not None
        decision = await evaluate(session, conv, skill, {}, app.state.settings)
        assert (decision.decision, decision.source) == ("allow", "conversation")


async def test_resolve_remember_turn_sets_ttl_and_expires(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    conversation = await _create_conversation(client, owner["headers"])
    chat_id = uuid.UUID(conversation["id"])
    pending_id = await _pending_create_project(app, owner, chat_id)

    async def handler(context, arguments):
        return SkillResult(summary="turn allowed", payload={})

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    url = f"/api/v1/conversations/{chat_id}/pending-tools/{pending_id}/resolve"
    minutes = app.state.settings.confirm_temp_allow_minutes
    before = datetime.now(UTC)
    response = await client.post(
        url,
        json={"approve": True, "remember": "turn"},
        headers=owner["headers"],
    )
    after = datetime.now(UTC)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    assert await _count_rows(app, ConversationToolPermission) == 1

    async with app.state.db.session_factory() as session:
        row = await session.scalar(
            select(ConversationToolPermission).where(
                ConversationToolPermission.conversation_id == chat_id
            )
        )
        assert row is not None
        assert (row.skill_key, row.resource_pattern, row.decision) == (
            "create_project",
            "",
            "allow",
        )
        assert row.expires_at is not None
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        assert before + timedelta(minutes=minutes) - timedelta(seconds=5) <= expires
        assert expires <= after + timedelta(minutes=minutes) + timedelta(seconds=5)

        conv = await session.get(Conversation, chat_id)
        assert conv is not None
        skill = get_skill("create_project")
        assert skill is not None
        active = await evaluate(session, conv, skill, {}, app.state.settings)
        assert (active.decision, active.source) == ("allow", "conversation")
        assert len(await list_conversation_permissions(session, chat_id)) == 1

        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
        expired = await evaluate(session, conv, skill, {}, app.state.settings)
        assert (expired.decision, expired.source) == ("ask", "catalog")
        assert await list_conversation_permissions(session, chat_id) == []

    repeated = await client.post(
        url,
        json={"approve": True, "remember": "turn"},
        headers=owner["headers"],
    )
    assert repeated.status_code == 200
    assert repeated.json()["already_resolved"] is True
    assert await _count_rows(app, ConversationToolPermission) == 1

    # A rejected confirmation never creates a temporary rule.
    plain = await _create_conversation(client, owner["headers"])
    plain_id = uuid.UUID(plain["id"])
    plain_pending = await _pending_create_project(app, owner, plain_id)
    rejected = await client.post(
        f"/api/v1/conversations/{plain_id}/pending-tools/{plain_pending}/resolve",
        json={"approve": False, "remember": "turn"},
        headers=owner["headers"],
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert await _count_rows(app, ConversationToolPermission) == 1


async def test_generate_image_is_confirm_and_rules_apply(app, owner) -> None:
    skill = get_skill("generate_image")
    assert skill is not None
    assert skill.danger == "confirm"
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, model="test-model", project_id=None)
        session.add(conversation)
        await session.commit()

        asked = await evaluate(session, conversation, skill, {"prompt": "cat"}, None)
        assert (asked.decision, asked.source) == ("ask", "catalog")

        await set_conversation_permission(
            session,
            user,
            conversation.id,
            skill_key="generate_image",
            resource_pattern="",
            decision="allow",
        )
        allowed = await evaluate(session, conversation, skill, {"prompt": "cat"}, None)
        assert (allowed.decision, allowed.source) == ("allow", "conversation")

        await set_conversation_permission(
            session,
            user,
            conversation.id,
            skill_key="dangerous_tool",
            resource_pattern="",
            decision="allow",
        )
        critical = await evaluate(
            session, conversation, _skill("dangerous_tool", "critical"), {}, None
        )
        assert (critical.decision, critical.source) == ("deny", "critical")


async def test_resolve_remember_project_and_validation(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await client.post(
        "/api/v1/projects", json={"name": "Remember project"}, headers=owner["headers"]
    )
    assert project.status_code == 201, project.text
    project_id = uuid.UUID(project.json()["id"])
    project_chat = await _create_conversation(client, owner["headers"], project_id=str(project_id))
    chat_id = uuid.UUID(project_chat["id"])
    pending_id = await _pending_create_project(app, owner, chat_id)
    calls: list[str] = []

    async def handler(context, arguments):
        calls.append("run")
        return SkillResult(summary="project remembered", payload={})

    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)
    url = f"/api/v1/conversations/{chat_id}/pending-tools/{pending_id}/resolve"

    response = await client.post(
        url,
        json={"approve": True, "remember": "project"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    assert calls == ["run"]
    assert await _count_rows(app, ProjectToolPermission) == 1
    assert await _count_rows(app, ConversationToolPermission) == 0

    repeated = await client.post(
        url,
        json={"approve": True, "remember": "project"},
        headers=owner["headers"],
    )
    assert repeated.status_code == 200
    assert repeated.json()["already_resolved"] is True
    assert await _count_rows(app, ProjectToolPermission) == 1

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, chat_id)
        assert conv is not None
        skill = get_skill("create_project")
        assert skill is not None
        decision = await evaluate(session, conv, skill, {}, app.state.settings)
        assert (decision.decision, decision.source) == ("allow", "project")

    # A chat without a project cannot remember for a project.
    plain = await _create_conversation(client, owner["headers"])
    plain_id = uuid.UUID(plain["id"])
    plain_pending = await _pending_create_project(app, owner, plain_id)
    plain_url = f"/api/v1/conversations/{plain_id}/pending-tools/{plain_pending}/resolve"
    before = len(calls)
    invalid = await client.post(
        plain_url,
        json={"approve": True, "remember": "project"},
        headers=owner["headers"],
    )
    assert invalid.status_code == 422, invalid.text
    assert len(calls) == before
    assert await _count_rows(app, ProjectToolPermission) == 1
    pending_state = await client.get(
        f"/api/v1/conversations/{plain_id}/pending-tools/{plain_pending}",
        headers=owner["headers"],
    )
    assert pending_state.json()["status"] == "pending"

    # Rejecting never remembers a rule.
    rejected = await client.post(
        plain_url,
        json={"approve": False, "remember": "conversation"},
        headers=owner["headers"],
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert await _count_rows(app, ConversationToolPermission) == 0
