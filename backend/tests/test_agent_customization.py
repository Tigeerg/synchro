from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.catalog.loader import get_preset
from app.models.chat import Conversation
from app.models.project import Project
from app.models.tool_run import ToolRun
from app.models.user import User
from app.schemas.user_presets import MAX_OVERRIDE_INSTRUCTIONS, USER_PRESET_PREFIX
from app.skills.handlers import (
    SkillContext,
    SkillError,
    add_user_role,
    apply_preset_to_chat,
    create_user_preset,
    get_user_preset,
    list_user_presets,
    set_preset_overrides,
    set_role_skills,
    update_user_preset,
)
from tests.conftest import register_second_user

OWNER_EMAIL = "owner@example.com"


async def _user(app, email: str) -> User:
    async with app.state.db.session_factory() as session:
        user = await session.scalar(select(User).where(User.email == email))
        assert user is not None
        return user


async def _conversation(session, user_id: uuid.UUID, *, project_id=None) -> Conversation:
    conversation = Conversation(
        user_id=user_id, title="ctx", model="test-model", project_id=project_id
    )
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return conversation


@pytest.fixture
async def ctx(app, owner: dict):
    """A SkillContext for the owner in a throwaway plain conversation."""
    user = await _user(app, OWNER_EMAIL)
    async with app.state.db.session_factory() as session:
        conversation = await _conversation(session, user.id)
        yield SkillContext(
            session=session, user=user, conversation=conversation, settings=app.state.settings
        )


async def _tool_runs(app, skill_key: str) -> list[ToolRun]:
    async with app.state.db.session_factory() as session:
        return list(
            await session.scalars(
                select(ToolRun).where(ToolRun.skill_key == skill_key).order_by(ToolRun.created_at)
            )
        )


async def _preset_count(app, user_id: uuid.UUID) -> int:
    from app.models.user_preset import UserPreset

    async with app.state.db.session_factory() as session:
        return len(
            list(await session.scalars(select(UserPreset).where(UserPreset.user_id == user_id)))
        )


# --- create (from base and from scratch) ------------------------------------


async def test_create_from_base_via_skill(app, ctx: SkillContext) -> None:
    base = get_preset("personal_assistant")
    assert base is not None
    result = await create_user_preset(
        ctx, {"confirm": True, "base_preset_key": "personal_assistant"}
    )
    payload = result.payload or {}
    assert payload["name"] == base.name
    assert payload["base_preset_key"] == "personal_assistant"
    keys = [role["role_key"] for role in payload["roles"]]
    assert keys == list(base.default_agent_keys)
    # Base prompts never leak through the skill result.
    assert "instructions" not in payload
    assert base.instructions not in str(payload)
    assert all("system_prompt" not in role for role in payload["roles"])

    runs = await _tool_runs(app, "create_user_preset")
    assert len(runs) == 1
    assert runs[0].status == "ok"


async def test_create_from_scratch_via_skill(app, ctx: SkillContext) -> None:
    result = await create_user_preset(
        ctx,
        {"confirm": True, "name": "Scratch", "roles": [{"role_key": "curator"}]},
    )
    payload = result.payload or {}
    assert payload["name"] == "Scratch"
    assert payload["base_preset_key"] is None
    assert payload["roles"][0]["role_key"] == "curator"


async def test_create_invalid_role_422(app, ctx: SkillContext) -> None:
    with pytest.raises(SkillError, match="unknown role"):
        await create_user_preset(
            ctx, {"confirm": True, "name": "Bad", "roles": [{"role_key": "ghost_role"}]}
        )


async def test_create_no_confirm_not_applied_and_recorded(app, ctx: SkillContext) -> None:
    with pytest.raises(SkillError, match="подтвержден"):
        await create_user_preset(
            ctx, {"confirm": False, "name": "Never", "roles": [{"role_key": "curator"}]}
        )
    assert await _preset_count(app, ctx.user.id) == 0
    runs = await _tool_runs(app, "create_user_preset")
    assert len(runs) == 1
    assert runs[0].status == "error"
    assert "подтвержден" in runs[0].error


# --- update ----------------------------------------------------------------


async def test_update_user_preset(app, ctx: SkillContext) -> None:
    created = await create_user_preset(
        ctx, {"confirm": True, "name": "Orig", "roles": [{"role_key": "curator"}]}
    )
    preset_id = uuid.UUID((created.payload or {})["id"])
    updated = await update_user_preset(
        ctx,
        {
            "confirm": True,
            "preset_id": str(preset_id),
            "name": "Renamed",
            "override_instructions": "Keep it brief.",
        },
    )
    payload = updated.payload or {}
    assert payload["name"] == "Renamed"
    assert payload["override_instructions"] == "Keep it brief."


async def test_update_foreign_preset_404(app, ctx: SkillContext, client) -> None:
    await register_second_user(client)
    other_user = await _user(app, "second@example.com")
    async with app.state.db.session_factory() as session:
        conversation = await _conversation(session, other_user.id)
        other_ctx = SkillContext(
            session=session, user=other_user, conversation=conversation, settings=ctx.settings
        )
        created = await create_user_preset(
            other_ctx, {"confirm": True, "name": "Theirs", "roles": [{"role_key": "curator"}]}
        )
        preset_id = uuid.UUID((created.payload or {})["id"])

    with pytest.raises(SkillError, match="пресет не найден"):
        await get_user_preset(ctx, {"preset_id": str(preset_id)})
    with pytest.raises(SkillError, match="пресет не найден"):
        await update_user_preset(ctx, {"confirm": True, "preset_id": str(preset_id), "name": "x"})


# --- add role / set skills / set overrides --------------------------------


async def test_add_user_role(app, ctx: SkillContext) -> None:
    created = await create_user_preset(
        ctx, {"confirm": True, "name": "P", "roles": [{"role_key": "curator"}]}
    )
    preset_id = uuid.UUID((created.payload or {})["id"])
    result = await add_user_role(
        ctx,
        {
            "confirm": True,
            "preset_id": str(preset_id),
            "role_key": "reviewer",
            "extra_skills": ["search_history"],
        },
    )
    keys = [role["role_key"] for role in (result.payload or {})["roles"]]
    assert "reviewer" in keys
    reviewer = next(r for r in (result.payload or {})["roles"] if r["role_key"] == "reviewer")
    assert reviewer["extra_skills"] == ["search_history"]


async def test_add_user_role_foreign_404(app, ctx: SkillContext, client) -> None:
    other = await register_second_user(client)
    other_user = await _user(app, "second@example.com")
    async with app.state.db.session_factory() as session:
        conversation = await _conversation(session, other_user.id)
        other_ctx = SkillContext(
            session=session, user=other_user, conversation=conversation, settings=ctx.settings
        )
        created = await create_user_preset(
            other_ctx, {"confirm": True, "name": "Theirs", "roles": [{"role_key": "curator"}]}
        )
        preset_id = uuid.UUID((created.payload or {})["id"])
    with pytest.raises(SkillError, match="пресет не найден"):
        await add_user_role(ctx, {"confirm": True, "preset_id": str(preset_id), "role_key": "x"})
    assert other["user"]["id"]


async def test_set_role_skills_and_validation(app, ctx: SkillContext) -> None:
    created = await create_user_preset(
        ctx, {"confirm": True, "name": "P", "roles": [{"role_key": "curator"}]}
    )
    preset_id = uuid.UUID((created.payload or {})["id"])
    result = await set_role_skills(
        ctx,
        {
            "confirm": True,
            "preset_id": str(preset_id),
            "role_key": "curator",
            "extra_skills": ["search_history", "get_current_time"],
        },
    )
    roles = (result.payload or {})["roles"]
    curator = next(r for r in roles if r["role_key"] == "curator")
    assert set(curator["extra_skills"]) == {"search_history", "get_current_time"}

    with pytest.raises(SkillError, match="unknown skill"):
        await set_role_skills(
            ctx,
            {
                "confirm": True,
                "preset_id": str(preset_id),
                "role_key": "curator",
                "extra_skills": ["ghost_skill"],
            },
        )


async def test_set_role_skills_tolerates_redundant_identifiers(app, ctx: SkillContext) -> None:
    # Models often pass role_key AND position together; this must apply (not fail
    # with "exactly one identifier"), otherwise a confirmed change is silently lost.
    created = await create_user_preset(
        ctx,
        {
            "confirm": True,
            "name": "P2",
            "roles": [{"role_key": "curator"}, {"role_key": "architect"}],
        },
    )
    preset_id = uuid.UUID((created.payload or {})["id"])
    result = await set_role_skills(
        ctx,
        {
            "confirm": True,
            "preset_id": str(preset_id),
            "role_key": "architect",
            "position": 0,  # conflicting/stray; role_key must win
            "extra_skills": ["web_search"],
        },
    )
    roles = (result.payload or {})["roles"]
    architect = next(r for r in roles if r["role_key"] == "architect")
    curator = next(r for r in roles if r["role_key"] == "curator")
    assert architect["extra_skills"] == ["web_search"]
    assert curator["extra_skills"] == []


async def test_set_role_skills_all_roles_in_one_call(app, ctx: SkillContext) -> None:
    created = await create_user_preset(
        ctx,
        {
            "confirm": True,
            "name": "P3",
            "roles": [
                {"role_key": "curator"},
                {"role_key": "architect"},
                {"role_key": "developer"},
            ],
        },
    )
    preset_id = uuid.UUID((created.payload or {})["id"])
    result = await set_role_skills(
        ctx,
        {
            "confirm": True,
            "preset_id": str(preset_id),
            "all_roles": True,
            "extra_skills": ["web_search"],
        },
    )
    roles = (result.payload or {})["roles"]
    assert all(r["extra_skills"] == ["web_search"] for r in roles)
    assert (result.summary or "").startswith("скилы заданы всем ролям")


async def test_set_preset_overrides(app, ctx: SkillContext) -> None:
    created = await create_user_preset(
        ctx, {"confirm": True, "name": "P", "roles": [{"role_key": "curator"}]}
    )
    preset_id = uuid.UUID((created.payload or {})["id"])
    result = await set_preset_overrides(
        ctx,
        {
            "confirm": True,
            "preset_id": str(preset_id),
            "override_instructions": "Факты: очень важно.",
            "replace_instructions": True,
        },
    )
    payload = result.payload or {}
    assert payload["override_instructions"] == "Факты: очень важно."
    assert payload["replace_instructions"] is True


async def test_set_preset_overrides_too_long(app, ctx: SkillContext) -> None:
    created = await create_user_preset(
        ctx, {"confirm": True, "name": "P", "roles": [{"role_key": "curator"}]}
    )
    preset_id = uuid.UUID((created.payload or {})["id"])
    with pytest.raises(SkillError, match="не больше"):
        await set_preset_overrides(
            ctx,
            {
                "confirm": True,
                "preset_id": str(preset_id),
                "override_instructions": "x" * (MAX_OVERRIDE_INSTRUCTIONS + 1),
            },
        )


async def test_add_user_role_role_count_limit(app, ctx: SkillContext) -> None:
    roles = [{"role_key": "curator"} for _ in range(30)]
    created = await create_user_preset(ctx, {"confirm": True, "name": "P", "roles": roles})
    preset_id = uuid.UUID((created.payload or {})["id"])
    with pytest.raises(SkillError, match="максимальное число ролей"):
        await add_user_role(ctx, {"confirm": True, "preset_id": str(preset_id), "role_key": "x"})


# --- apply preset to chat --------------------------------------------------


async def test_apply_preset_to_chat(app, ctx: SkillContext) -> None:
    created = await create_user_preset(
        ctx,
        {
            "confirm": True,
            "name": "App",
            "override_instructions": "МАРКЕР ПРИМЕНЁН",
            "replace_instructions": True,
            "roles": [{"role_key": "curator"}],
        },
    )
    preset_id = uuid.UUID((created.payload or {})["id"])
    result = await apply_preset_to_chat(ctx, {"confirm": True, "preset_id": str(preset_id)})
    assert (result.payload or {})["preset_key"] == f"{USER_PRESET_PREFIX}{preset_id}"

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, ctx.conversation.id)
        assert conv is not None
        assert conv.preset_key == f"{USER_PRESET_PREFIX}{preset_id}"
        assert conv.system_prompt

    runs = await _tool_runs(app, "apply_preset_to_chat")
    assert len(runs) == 1
    assert runs[0].status == "ok"


async def test_apply_preset_project_chat_error(app, ctx: SkillContext) -> None:
    created = await create_user_preset(
        ctx, {"confirm": True, "name": "App", "roles": [{"role_key": "curator"}]}
    )
    preset_id = uuid.UUID((created.payload or {})["id"])

    async with app.state.db.session_factory() as session:
        project = Project(user_id=ctx.user.id, name="Proj")
        session.add(project)
        await session.commit()
        await session.refresh(project)
        conversation = await _conversation(session, ctx.user.id, project_id=project.id)
        project_ctx = SkillContext(
            session=session, user=ctx.user, conversation=conversation, settings=ctx.settings
        )
        with pytest.raises(SkillError, match="проектный чат"):
            await apply_preset_to_chat(project_ctx, {"confirm": True, "preset_id": str(preset_id)})


async def test_apply_preset_foreign_inaccessible(app, ctx: SkillContext, client) -> None:
    other = await register_second_user(client)
    other_user = await _user(app, "second@example.com")
    async with app.state.db.session_factory() as session:
        conversation = await _conversation(session, other_user.id)
        other_ctx = SkillContext(
            session=session, user=other_user, conversation=conversation, settings=ctx.settings
        )
        created = await create_user_preset(
            other_ctx, {"confirm": True, "name": "Theirs", "roles": [{"role_key": "curator"}]}
        )
        preset_id = uuid.UUID((created.payload or {})["id"])

    with pytest.raises(SkillError, match="пресет не найден"):
        await apply_preset_to_chat(ctx, {"confirm": True, "preset_id": str(preset_id)})
    assert other["user"]["id"]


# --- safe reads ------------------------------------------------------------


async def test_list_and_get_do_not_leak_base_prompts(app, ctx: SkillContext) -> None:
    base = get_preset("personal_assistant")
    assert base is not None
    created = await create_user_preset(
        ctx, {"confirm": True, "base_preset_key": "personal_assistant"}
    )
    preset_id = uuid.UUID((created.payload or {})["id"])

    listed = await list_user_presets(ctx, {})
    assert listed.payload and len(listed.payload["items"]) == 1
    assert base.instructions not in str(listed.payload)
    assert "instructions" not in listed.payload["items"][0]

    single = await get_user_preset(ctx, {"preset_id": str(preset_id)})
    assert single.payload is not None
    assert base.instructions not in str(single.payload)
    assert "instructions" not in single.payload
    assert all("system_prompt" not in role for role in single.payload["roles"])


async def test_get_user_preset_missing_404(app, ctx: SkillContext) -> None:
    with pytest.raises(SkillError, match="пресет не найден"):
        await get_user_preset(ctx, {"preset_id": str(uuid.uuid4())})
