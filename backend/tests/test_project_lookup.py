"""Project discovery and safe chat move (Stage A).

The agent must find real projects by a tolerant name, never guess between
candidates, never see another user's project, and never create a project as a
side effect of a failed lookup.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.models.chat import Conversation
from app.models.project import Project
from app.models.user import User
from app.schemas.projects import ProjectCreate
from app.services.ai.base import ToolCall
from app.services.chat import _execute_tool_call, _resolve_skills
from app.services.projects import create_project as create_project_service
from app.skills.handlers import (
    SkillContext,
    SkillError,
    list_projects,
    move_chat_to_project,
)
from tests.conftest import register_second_user


@pytest.fixture
async def ctx(app, owner):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conversation = Conversation(user_id=user.id, title="Docs", model="test-model")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        yield SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )


async def _project(context: SkillContext, name: str) -> Project:
    detail = await create_project_service(
        context.session,
        context.user,
        ProjectCreate(name=name),
        context.settings,
    )
    project = await context.session.get(Project, detail.id)
    assert project is not None
    return project


async def test_list_projects_finds_alias_and_returns_own_projects(ctx) -> None:
    synchro = await _project(ctx, "Synchro")
    await _project(ctx, "Synchro Docs")

    result = await list_projects(ctx, {"query": "  СИНХРО  "})
    items = result.payload["items"]
    names = [item["name"] for item in items]
    assert "Synchro" in names
    assert "Synchro Docs" in names
    assert str(synchro.id) in [item["id"] for item in items]
    assert all("description" in item for item in items)


async def test_move_by_alias_uses_exact_candidate_and_is_idempotent(ctx) -> None:
    synchro = await _project(ctx, "Synchro")
    await _project(ctx, "Synchro Docs")

    first = await move_chat_to_project(ctx, {"project_name": "Синхро"})
    assert first.payload["project_id"] == str(synchro.id)
    await ctx.session.refresh(ctx.conversation)
    assert ctx.conversation.project_id == synchro.id

    second = await move_chat_to_project(ctx, {"project_id": str(synchro.id)})
    assert second.payload["already"] is True
    assert second.payload["project_id"] == str(synchro.id)


async def test_ambiguous_exact_names_refuse_to_guess(ctx) -> None:
    await _project(ctx, "Synchro")
    await _project(ctx, "Синхро")

    with pytest.raises(SkillError) as caught:
        await move_chat_to_project(ctx, {"project_name": "синхро"})

    assert "несколько проектов" in str(caught.value)


async def test_partial_match_is_a_candidate_not_a_move(ctx) -> None:
    await _project(ctx, "Synchro Documentation")

    with pytest.raises(SkillError) as caught:
        await move_chat_to_project(ctx, {"project_name": "Synchro"})

    assert "Похожие проекты" in str(caught.value)
    await ctx.session.refresh(ctx.conversation)
    assert ctx.conversation.project_id is None


async def test_missing_name_does_not_create_a_project(ctx) -> None:
    before = await ctx.session.scalar(
        select(func.count(Project.id)).where(Project.user_id == ctx.user.id)
    )

    with pytest.raises(SkillError):
        await move_chat_to_project(ctx, {"project_name": "Нет такого проекта"})

    after = await ctx.session.scalar(
        select(func.count(Project.id)).where(Project.user_id == ctx.user.id)
    )
    assert after == before


async def test_foreign_project_is_not_listed_or_movable(ctx, client) -> None:
    second = await register_second_user(client)
    second_user = await ctx.session.get(User, uuid.UUID(second["user"]["id"]))
    assert second_user is not None
    foreign = await create_project_service(
        ctx.session,
        second_user,
        ProjectCreate(name="Foreign"),
        ctx.settings,
    )

    listed = await list_projects(ctx, {"query": "Foreign"})
    assert listed.payload["items"] == []

    with pytest.raises(SkillError):
        await move_chat_to_project(ctx, {"project_id": str(foreign.id)})


async def test_move_is_available_in_plain_chat_and_runs_without_approval(ctx) -> None:
    project = await _project(ctx, "Synchro")
    allowed = {skill.key: skill for skill in _resolve_skills(ctx.conversation, ctx.settings)}
    assert "list_projects" in allowed
    assert "move_chat_to_project" in allowed

    outcome = await _execute_tool_call(
        ctx.session,
        ctx.user,
        ctx.conversation,
        allowed,
        ToolCall(
            id="move-1",
            name="move_chat_to_project",
            arguments='{"project_name": "Синхро"}',
        ),
        settings=ctx.settings,
    )

    assert outcome.status == "ok", outcome.content
    assert "Synchro" in outcome.summary
    assert outcome.pending_tool_id is None
    await ctx.session.refresh(ctx.conversation)
    assert ctx.conversation.project_id == project.id
