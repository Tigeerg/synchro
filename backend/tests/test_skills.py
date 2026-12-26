from __future__ import annotations

import subprocess
import sys
import uuid
from datetime import datetime

import httpx
import pytest

from app.catalog.loader import AgentProfile, load_agents
from app.models.chat import Conversation, Message, MessageRole
from app.models.project import Project
from app.models.user import User
from app.skills.handlers import (
    SkillContext,
    SkillError,
    get_current_time,
    list_project_chats,
    search_history,
)
from app.skills.registry import (
    Skill,
    filter_skills_by_tier,
    get_skill,
    load_skills,
    skills_for_agent,
)
from tests.conftest import TEST_SECRET, register_second_user


def test_filter_skills_by_tier_drops_pro_for_base_editions() -> None:
    base = Skill(key="a", name="A", description="d", danger="safe", input_schema={"type": "object"})
    pro = Skill(
        key="b",
        name="B",
        description="d",
        danger="safe",
        input_schema={"type": "object"},
        tier="pro",
    )
    assert filter_skills_by_tier((base, pro), frozenset({"base"})) == (base,)
    assert filter_skills_by_tier((base, pro), frozenset({"base", "pro"})) == (base, pro)


def test_edition_feature_seam_properties() -> None:
    from app.core.config import Settings

    business = Settings(environment="test", jwt_secret=TEST_SECRET, edition="business")
    community = Settings(environment="test", jwt_secret=TEST_SECRET, edition="community")
    starter = Settings(environment="test", jwt_secret=TEST_SECRET, edition="starter")

    assert business.allowed_skill_tiers == frozenset({"base", "pro"})
    assert business.enforce_quota and business.allow_server_provider

    for diy in (community, starter):
        assert diy.allowed_skill_tiers == frozenset({"base"})
        assert not diy.enforce_quota
        assert not diy.allow_server_provider


def test_catalog_loads_valid_skills() -> None:
    skills = load_skills()
    assert len(skills) == 105
    assert len({skill.key for skill in skills}) == 105
    assert {skill.key for skill in skills} == {
        "search_history",
        "list_project_chats",
        "get_current_time",
        "web_search",
        "research",
        "get_chat_settings",
        "rename_chat",
        "set_chat_preset",
        "set_chat_model",
        "set_chat_pinned",
        "set_chat_archived",
        "list_presets",
        "list_skills",
        "list_models",
        "create_diagram",
        "doc_generate",
        "generate_image",
        "create_drawio",
        "webapp_generate",
        "server_setup",
        "ssh_list",
        "ssh_run",
        "ssh_write_file",
        "ssh_daemon",
        "send_file",
        "list_user_presets",
        "get_user_preset",
        "create_user_preset",
        "update_user_preset",
        "add_user_role",
        "set_role_skills",
        "set_preset_overrides",
        "apply_preset_to_chat",
        "run_role_chain",
        "schedule_prompt",
        "list_automations",
        "cancel_automation",
        "create_project",
        "list_projects",
        "move_chat_to_project",
        "run_python",
        "render_svg",
        "write_file",
        "read_file",
        "sandbox_import",
        "sandbox_export",
        "create_task",
        "list_tasks",
        "get_task",
        "update_task",
        "complete_task",
        "delete_task",
        "create_goal",
        "list_goals",
        "create_event",
        "list_events",
        "update_event",
        "delete_event",
        "create_note",
        "search_notes",
        "update_note",
        "delete_note",
        "daily_digest",
        "create_task_list",
        "list_task_lists",
        "list_news",
        "news_digest",
        "add_news_source",
        "remove_news_source",
        "extract_promises",
        "create_chart",
        "browser_read",
        "fetch_url",
        "update_plan",
        "run_subagent",
        "read_skill_resource",
        "ui_interaction_design",
        "apply_diff",
        "create_checkpoint",
        "list_checkpoints",
        "restore_checkpoint",
        "git_status",
        "git_commit",
        "run_project_tests",
        "run_project_build",
        "code_diagnostics",
        "list_files",
        "find_files",
        "search_files",
        "search_documents",
        "read_lines",
        "edit_file",
        "spreadsheet_read",
        "spreadsheet_edit",
        "doc_read",
        "doc_edit",
        "create_folder",
        "move_file",
        "read_chat_file",
        "delete_file",
        "unit_economics",
        "reconcile_lists",
        "doc_diff",
        "positioning_statement",
        "competency_matrix",
    }
    for skill in skills:
        assert skill.input_schema["type"] == "object"
        assert skill.name and skill.description
        assert skill.tier == "base"
    # Step 2.3.1: read-only presets are safe, every mutation requires confirm.
    assert {skill.key for skill in skills if skill.danger == "confirm"} == {
        "create_user_preset",
        "update_user_preset",
        "add_user_role",
        "set_role_skills",
        "set_preset_overrides",
        "apply_preset_to_chat",
        "generate_image",
        "run_role_chain",
        "schedule_prompt",
        "cancel_automation",
        "create_project",
        "run_python",
        "write_file",
        "ssh_run",
        "ssh_write_file",
        "ssh_daemon",
        "update_task",
        "complete_task",
        "delete_task",
        "update_event",
        "delete_event",
        "update_note",
        "delete_note",
        "remove_news_source",
        "restore_checkpoint",
        "git_commit",
        "apply_diff",
        "delete_file",
        "edit_file",
        "spreadsheet_edit",
        "doc_edit",
        "sandbox_import",
        "sandbox_export",
    }
    assert all(skill.danger == "safe" for skill in skills if skill.danger != "confirm")

    search = get_skill("search_history")
    assert search is not None
    properties = search.input_schema["properties"]
    assert properties["query"]["type"] == "string"
    assert properties["limit"]["minimum"] == 1
    assert properties["limit"]["maximum"] == 20
    assert properties["limit"]["default"] == 5
    assert search.input_schema["required"] == ["query"]
    assert get_skill("does_not_exist") is None


def test_skills_package_imports_in_a_fresh_process() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app.skills.registry import load_skills; print(len(load_skills()))",
        ],
        cwd=".",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "105"


def test_agent_skill_references_resolve() -> None:
    for agent in load_agents():
        resolved = skills_for_agent(agent.key)
        assert {skill.key for skill in resolved} == set(agent.skills)

    assert [skill.key for skill in skills_for_agent("curator")] == [
        "search_history",
        "list_project_chats",
        "get_current_time",
        "fetch_url",
        "create_chart",
        "update_plan",
        "list_files",
        "create_folder",
        "move_file",
        "read_chat_file",
        "delete_file",
    ]
    for agent_key in ("documentalist",):
        assert [skill.key for skill in skills_for_agent(agent_key)] == [
            "search_history",
            "create_diagram",
            "render_svg",
            "create_chart",
            "fetch_url",
            "update_plan",
            "list_files",
            "create_folder",
            "move_file",
            "read_chat_file",
            "delete_file",
            "doc_diff",
            "competency_matrix",
        ]
    for agent_key in ("reviewer",):
        assert [skill.key for skill in skills_for_agent(agent_key)] == [
            "search_history",
            "update_plan",
        ]
    secretary = skills_for_agent("secretary")
    assert secretary[0].key == "get_current_time"
    assert {skill.key for skill in secretary} >= {
        "create_task",
        "list_tasks",
        "create_event",
        "daily_digest",
        "create_task_list",
        "list_task_lists",
        "list_news",
        "news_digest",
        "add_news_source",
        "remove_news_source",
        "extract_promises",
        "create_chart",
        "fetch_url",
        "update_plan",
    }
    assert skills_for_agent(None) == ()
    assert skills_for_agent("unknown_agent") == ()


def test_agent_with_missing_skill_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = AgentProfile(
        key="broken",
        name="Broken",
        description="Broken role",
        system_prompt="Be broken.",
        model_tier="fast",
        skills=("ghost_skill",),
    )
    monkeypatch.setattr("app.skills.registry.get_agent", lambda key: agent)

    with pytest.raises(RuntimeError, match="unknown skill"):
        skills_for_agent("broken")


async def test_skills_endpoint_requires_auth_and_returns_catalog(
    client: httpx.AsyncClient, owner: dict
) -> None:
    assert (await client.get("/api/v1/skills")).status_code == 401

    response = await client.get("/api/v1/skills", headers=owner["headers"])
    assert response.status_code == 200
    items = response.json()["items"]
    assert {item["key"] for item in items} == {
        "search_history",
        "list_project_chats",
        "get_current_time",
        "web_search",
        "research",
        "get_chat_settings",
        "rename_chat",
        "set_chat_preset",
        "set_chat_model",
        "set_chat_pinned",
        "set_chat_archived",
        "list_presets",
        "list_skills",
        "list_models",
        "create_diagram",
        "doc_generate",
        "generate_image",
        "create_drawio",
        "webapp_generate",
        "server_setup",
        "ssh_list",
        "ssh_run",
        "ssh_write_file",
        "ssh_daemon",
        "send_file",
        "list_user_presets",
        "get_user_preset",
        "create_user_preset",
        "update_user_preset",
        "add_user_role",
        "set_role_skills",
        "set_preset_overrides",
        "apply_preset_to_chat",
        "run_role_chain",
        "schedule_prompt",
        "list_automations",
        "cancel_automation",
        "create_project",
        "list_projects",
        "move_chat_to_project",
        "run_python",
        "render_svg",
        "write_file",
        "read_file",
        "sandbox_import",
        "sandbox_export",
        "create_task",
        "list_tasks",
        "get_task",
        "update_task",
        "complete_task",
        "delete_task",
        "create_goal",
        "list_goals",
        "create_event",
        "list_events",
        "update_event",
        "delete_event",
        "create_note",
        "search_notes",
        "update_note",
        "delete_note",
        "daily_digest",
        "create_task_list",
        "list_task_lists",
        "list_news",
        "news_digest",
        "add_news_source",
        "remove_news_source",
        "extract_promises",
        "create_chart",
        "browser_read",
        "fetch_url",
        "update_plan",
        "run_subagent",
        "read_skill_resource",
        "ui_interaction_design",
        "apply_diff",
        "create_checkpoint",
        "list_checkpoints",
        "restore_checkpoint",
        "git_status",
        "git_commit",
        "run_project_tests",
        "run_project_build",
        "code_diagnostics",
        "list_files",
        "find_files",
        "search_files",
        "search_documents",
        "read_lines",
        "edit_file",
        "spreadsheet_read",
        "spreadsheet_edit",
        "doc_read",
        "doc_edit",
        "create_folder",
        "move_file",
        "read_chat_file",
        "delete_file",
        "unit_economics",
        "reconcile_lists",
        "doc_diff",
        "positioning_statement",
        "competency_matrix",
    }
    assert all(item["danger"] in ("safe", "confirm") for item in items)
    assert all(item["input_schema"]["type"] == "object" for item in items)


async def test_search_history_respects_owner_isolation_and_limit(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    other = await register_second_user(client)
    async with app.state.db.session_factory() as session:
        owner_user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        other_user = await session.get(User, uuid.UUID(other["user"]["id"]))
        assert owner_user is not None and other_user is not None

        own = Conversation(user_id=owner_user.id, title="Own", model="test-model")
        foreign = Conversation(user_id=other_user.id, title="Foreign", model="test-model")
        session.add_all([own, foreign])
        await session.flush()
        for index in range(7):
            session.add(
                Message(
                    conversation_id=own.id,
                    sequence=index + 1,
                    role=MessageRole.user,
                    content=f"needle number {index}",
                )
            )
        session.add(
            Message(
                conversation_id=foreign.id,
                sequence=1,
                role=MessageRole.user,
                content="needle from another user",
            )
        )
        await session.commit()

        limited = await search_history(
            SkillContext(session=session, user=owner_user, conversation=own),
            {"query": "needle", "limit": 3},
        )
        assert limited.summary == "найдено 3"
        assert len(limited.payload["items"]) == 3
        assert all(item["conversation_id"] == str(own.id) for item in limited.payload["items"])

        default_limit = await search_history(
            SkillContext(session=session, user=owner_user, conversation=own),
            {"query": "needle"},
        )
        assert default_limit.summary == "найдено 5"


async def test_search_history_validates_arguments(app, owner: dict) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conversation)
        await session.commit()
        context = SkillContext(session=session, user=user, conversation=conversation)

        with pytest.raises(SkillError):
            await search_history(context, {})
        with pytest.raises(SkillError):
            await search_history(context, {"query": 42})
        with pytest.raises(SkillError):
            await search_history(context, {"query": "x", "limit": 0})
        with pytest.raises(SkillError):
            await search_history(context, {"query": "x", "limit": True})
        with pytest.raises(SkillError):
            await search_history(context, {"query": "   "})


async def test_list_project_chats_requires_project_and_lists_only_active(app, owner: dict) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        standalone = Conversation(user_id=user.id, title="Loose", model="test-model")
        project = Project(
            user_id=user.id,
            name="Project",
            preset_key="personal_assistant",
            default_agent_key="curator",
            agent_keys=["curator"],
        )
        session.add_all([standalone, project])
        await session.flush()

        first = Conversation(
            user_id=user.id, project_id=project.id, title="First", model="test-model"
        )
        second = Conversation(
            user_id=user.id, project_id=project.id, title="Second", model="test-model"
        )
        archived = Conversation(
            user_id=user.id,
            project_id=project.id,
            title="Archived",
            model="test-model",
            archived=True,
        )
        session.add_all([first, second, archived])
        await session.commit()

        with pytest.raises(SkillError):
            await list_project_chats(
                SkillContext(session=session, user=user, conversation=standalone),
                {},
            )

        result = await list_project_chats(
            SkillContext(session=session, user=user, conversation=first),
            {"limit": 1},
        )
        assert result.summary == "найдено 1"
        assert len(result.payload["items"]) == 1
        assert result.payload["items"][0]["title"] in {"First", "Second"}

        with pytest.raises(SkillError):
            await list_project_chats(
                SkillContext(session=session, user=user, conversation=first),
                {"limit": 50},
            )


async def test_get_current_time_returns_utc(app, owner: dict) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conversation)
        await session.commit()

        result = await get_current_time(
            SkillContext(session=session, user=user, conversation=conversation),
            {},
        )
        assert result.payload is not None
        assert result.payload["timezone"] == "UTC"
        timestamp = result.payload["timestamp"]
        parsed = datetime.fromisoformat(timestamp)
        assert parsed.tzinfo is not None
        assert "UTC" in result.summary

        with pytest.raises(SkillError):
            await get_current_time(
                SkillContext(session=session, user=user, conversation=conversation),
                "not-an-object",
            )


def test_skill_danger_levels_are_validated() -> None:
    skill = Skill(
        key="dangerous",
        name="Dangerous",
        description="Test",
        danger="confirm",
        input_schema={"type": "object"},
    )
    assert skill.danger == "confirm"
