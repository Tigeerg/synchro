from __future__ import annotations

import uuid

import pytest

from app.core.config import Settings
from app.models.chat import Conversation
from app.models.user import User
from app.services.chat import _resolve_skills
from app.skills.handlers import (
    SkillContext,
    SkillError,
    get_chat_settings,
    list_models,
    list_presets,
    rename_chat,
    server_setup,
    set_chat_archived,
    set_chat_model,
    set_chat_pinned,
    set_chat_preset,
)

CHAT_MANAGEMENT_KEYS = (
    "get_chat_settings",
    "rename_chat",
    "set_chat_preset",
    "set_chat_model",
    "set_chat_pinned",
    "set_chat_archived",
    "list_presets",
    "list_models",
    # File/folder management is always available (own chat scope).
    "list_files",
    "create_folder",
    "move_file",
    "read_chat_file",
    "delete_file",
    # Project discovery / move are always available (list is safe, move is
    # reversible); creating a project stays confirm-gated.
    "list_projects",
    "move_chat_to_project",
    "create_project",
)


async def _conversation_context(
    app, owner: dict, *, agent_key: str | None = None, model: str = "test-model"
) -> SkillContext:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Chat", model=model, agent_key=agent_key)
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )


async def test_plain_chat_without_agent_gets_management_tools(app, owner: dict) -> None:
    context = await _conversation_context(app, owner, agent_key=None)
    keys = {skill.key for skill in _resolve_skills(context.conversation)}
    assert set(CHAT_MANAGEMENT_KEYS) <= keys
    # Charts and sandbox/tool-output reads work in a plain chat without a role.
    assert {"create_chart", "read_file"} <= keys
    # No role-specific tool without an agent role.
    assert "search_history" not in keys
    assert "get_current_time" not in keys


async def test_management_tools_added_to_role_tools(app, owner: dict) -> None:
    context = await _conversation_context(app, owner, agent_key="curator")
    keys = {skill.key for skill in _resolve_skills(context.conversation)}
    assert set(CHAT_MANAGEMENT_KEYS) <= keys
    # Curator role tools are still present alongside the chat-management ones.
    assert {"search_history", "list_project_chats", "get_current_time"} <= keys


async def test_resolved_skills_have_no_duplicate_keys(app, owner: dict) -> None:
    context = await _conversation_context(app, owner, agent_key="curator")
    keys = [skill.key for skill in _resolve_skills(context.conversation)]
    assert len(keys) == len(set(keys))


def test_web_search_tool_offered_when_provider_ready() -> None:
    from tests.conftest import TEST_SECRET

    settings = Settings(
        environment="test",
        jwt_secret=TEST_SECRET,
        web_search_provider="searxng",
        searxng_url="http://searxng:8080",
    )
    flow = Conversation(
        user_id=uuid.uuid4(), title="Флоу", model="test-model", agent_key=None, mode="flow"
    )
    keys = {skill.key for skill in _resolve_skills(flow, settings)}
    assert "web_search" in keys

    # Disabled provider => tool hidden.
    off = Settings(environment="test", jwt_secret=TEST_SECRET, web_search_provider="none")
    assert "web_search" not in {skill.key for skill in _resolve_skills(flow, off)}


async def test_rename_chat_updates_title_and_validates(app, owner: dict) -> None:
    context = await _conversation_context(app, owner)
    result = await rename_chat(context, {"title": "  Новое имя  "})
    assert result.payload["title"] == "Новое имя"
    assert context.conversation.title == "Новое имя"

    with pytest.raises(SkillError):
        await rename_chat(context, {"title": ""})
    with pytest.raises(SkillError):
        await rename_chat(context, {"title": "x" * 201})
    with pytest.raises(SkillError):
        await rename_chat(context, {"title": 42})
    # A rejected rename must not mutate the saved title.
    assert context.conversation.title == "Новое имя"


async def test_set_chat_preset_valid_and_invalid(app, owner: dict) -> None:
    context = await _conversation_context(app, owner)
    result = await set_chat_preset(context, {"preset_key": "legal"})
    assert result.payload["preset_key"] == "legal"
    assert context.conversation.preset_key == "legal"

    with pytest.raises(SkillError, match="unknown preset"):
        await set_chat_preset(context, {"preset_key": "no_such_preset"})


async def test_set_chat_model_valid_and_invalid(app, owner: dict) -> None:
    context = await _conversation_context(app, owner, model="test-model")
    result = await set_chat_model(context, {"model": "test-model-2"})
    assert result.payload["model"] == "test-model-2"
    assert context.conversation.model == "test-model-2"

    with pytest.raises(SkillError, match="not available"):
        await set_chat_model(context, {"model": "ghost-model"})
    assert context.conversation.model == "test-model-2"


async def test_set_chat_pinned_and_archived(app, owner: dict) -> None:
    context = await _conversation_context(app, owner)
    pinned = await set_chat_pinned(context, {"pinned": True})
    assert pinned.payload["pinned"] is True
    assert context.conversation.pinned is True

    archived = await set_chat_archived(context, {"archived": True})
    assert archived.payload["archived"] is True
    assert context.conversation.archived is True

    with pytest.raises(SkillError):
        await set_chat_pinned(context, {"pinned": "yes"})
    with pytest.raises(SkillError):
        await set_chat_archived(context, {})


async def test_get_chat_settings_reads_conversation(app, owner: dict) -> None:
    context = await _conversation_context(app, owner, agent_key="curator")
    result = await get_chat_settings(context, {})
    payload = result.payload
    assert payload["title"] == "Chat"
    assert payload["model"] == "test-model"
    assert payload["agent_key"] == "curator"
    assert payload["project_id"] is None
    assert payload["mode"] == "standard"
    assert payload["pinned"] is False
    assert payload["archived"] is False


async def test_skill_error_does_not_break_chat(app, owner: dict) -> None:
    # A failing (invalid-input) call still leaves the conversation usable: a
    # subsequent valid call proceeds normally and persists.
    context = await _conversation_context(app, owner)
    with pytest.raises(SkillError):
        await set_chat_preset(context, {"preset_key": "bogus"})
    ok = await rename_chat(context, {"title": "still works"})
    assert ok.payload["title"] == "still works"
    assert context.conversation.title == "still works"


async def test_list_presets_returns_keys(app, owner: dict) -> None:
    context = await _conversation_context(app, owner)
    result = await list_presets(context, {})
    items = result.payload["items"]
    assert items
    assert all(item["key"] and item["name"] for item in items)


async def test_list_models_returns_available_models(app, owner: dict) -> None:
    context = await _conversation_context(app, owner)
    result = await list_models(context, {})
    models = result.payload["models"]
    assert models
    assert result.payload["current"] == context.conversation.model


async def test_server_setup_generates_downloadable_configs(app, owner: dict) -> None:
    context = await _conversation_context(app, owner)
    result = await server_setup(
        context,
        {
            "kind": "nginx",
            "service_name": "vpn",
            "domain": "vpn.example.com",
            "app_port": 8080,
        },
    )
    files = (result.payload or {}).get("files") or []
    names = [item["filename"] for item in files]
    assert "vpn.conf" in names
    assert any(name.endswith("-runbook.md") for name in names)
    # Every generated file is a real attachment bound to the chat.
    assert all(item.get("attachment_id") for item in files)


async def test_server_setup_rejects_unknown_kind(app, owner: dict) -> None:
    context = await _conversation_context(app, owner)
    with pytest.raises(SkillError, match="kind"):
        await server_setup(context, {"kind": "kubernetes", "service_name": "x"})


async def test_plain_chat_provider_tools_include_chart_and_read_file(app, owner: dict) -> None:
    from app.services.ai.base import ProviderMessage
    from app.services.chat import select_provider_skills

    context = await _conversation_context(app, owner, agent_key=None)
    skills = _resolve_skills(context.conversation, context.settings)
    provider = select_provider_skills(
        skills,
        context.conversation,
        [ProviderMessage(role="user", content="привет")],
        context.settings,
    )
    keys = {skill.key for skill in provider}
    assert {
        "create_chart",
        "read_file",
        "write_file",
        "apply_diff",
        "run_python",
    } <= keys
