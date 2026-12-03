"""Files policy when a chat with attachments moves into a non-empty project.

Owner's rule (Stage B): if the project already has files/folders and the chat
has attachments, ask once what to do with them; never merge silently.
"""

from __future__ import annotations

import uuid

import pytest

from app.models.chat import Conversation
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.projects import ProjectCreate
from app.services.ai.base import ToolCall
from app.services.attachments import attach_file, get_or_create_attachments_project
from app.services.chat import _execute_tool_call, _resolve_skills
from app.services.file_versions import _BytesStream
from app.services.projects import create_project as create_project_service
from app.services.workspace import create_file
from app.skills.handlers import SkillContext, SkillError, move_chat_to_project
from tests.conftest import register_second_user


@pytest.fixture
async def ctx(app, owner):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conversation = Conversation(user_id=user.id, title="Docs chat", model="test-model")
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


async def _project_file(context: SkillContext, project: Project, folder: str | None = None) -> None:
    await create_file(
        context.session,
        context.user,
        project,
        context.settings,
        _BytesStream(b"project"),
        "existing.txt",
        "text/plain",
        folder,
    )
    await context.session.commit()


async def _chat_file(
    context: SkillContext,
    name: str = "doc.txt",
    *,
    subfolder: str | None = None,
) -> WorkspaceFile:
    hidden = await get_or_create_attachments_project(
        context.session, context.settings, context.user
    )
    folder = f"chat-{context.conversation.id}"
    if subfolder:
        folder = f"{folder}/{subfolder}"
    row = await create_file(
        context.session,
        context.user,
        hidden,
        context.settings,
        _BytesStream(b"chat"),
        name,
        "text/plain",
        folder,
    )
    await attach_file(context.session, context.user, context.conversation, row.id, context.settings)
    await context.session.commit()
    return row


async def _state(context: SkillContext, file_id: uuid.UUID) -> WorkspaceFile:
    await context.session.refresh(context.conversation)
    row = await context.session.get(WorkspaceFile, file_id)
    assert row is not None
    return row


async def test_nonempty_project_asks_before_touching_anything(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project, folder="Docs")
    chat_row = await _chat_file(ctx)

    with pytest.raises(SkillError) as caught:
        await move_chat_to_project(ctx, {"project_id": str(project.id)})

    message = str(caught.value)
    assert "Как поступить с файлами чата" in message
    assert "свой вариант" in message
    assert "Docs" in message
    assert "doc.txt" in message
    await ctx.session.refresh(ctx.conversation)
    assert ctx.conversation.project_id is None
    row = await _state(ctx, chat_row.id)
    assert row.project_id != project.id


async def test_root_strategy_moves_files_to_project_root(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project, folder="Docs")
    chat_row = await _chat_file(ctx)

    result = await move_chat_to_project(ctx, {"project_id": str(project.id), "files": "root"})

    assert result.payload["files"] == "root"
    await ctx.session.refresh(ctx.conversation)
    assert ctx.conversation.project_id == project.id
    row = await _state(ctx, chat_row.id)
    assert row.project_id == project.id
    assert row.path == "doc.txt"


async def test_chat_folder_strategy_keeps_files_together(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project)
    chat_row = await _chat_file(ctx)

    await move_chat_to_project(ctx, {"project_id": str(project.id), "files": "chat_folder"})

    row = await _state(ctx, chat_row.id)
    assert row.project_id == project.id
    assert row.path == "Docs chat/doc.txt"


async def test_chat_folder_strategy_avoids_name_collision(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project, folder="Docs chat")
    chat_row = await _chat_file(ctx)

    await move_chat_to_project(ctx, {"project_id": str(project.id), "files": "chat_folder"})

    row = await _state(ctx, chat_row.id)
    assert row.path == "Docs chat (2)/doc.txt"


async def test_chat_folder_strategy_avoids_root_file_collision(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await create_file(
        ctx.session,
        ctx.user,
        project,
        ctx.settings,
        _BytesStream(b"root"),
        "Docs chat",
        "text/plain",
        None,
    )
    await ctx.session.commit()
    chat_row = await _chat_file(ctx)

    await move_chat_to_project(ctx, {"project_id": str(project.id), "files": "chat_folder"})

    row = await _state(ctx, chat_row.id)
    assert row.path == "Docs chat (2)/doc.txt"


async def test_chat_folder_name_falls_back_for_unsafe_title(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project)
    chat_row = await _chat_file(ctx)
    ctx.conversation.title = ".."
    await ctx.session.commit()

    await move_chat_to_project(ctx, {"project_id": str(project.id), "files": "chat_folder"})

    row = await _state(ctx, chat_row.id)
    assert row.path.startswith("chat-")
    assert row.path.endswith("/doc.txt")


async def test_sort_strategy_places_file_into_existing_folder(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project, folder="Docs")
    chat_row = await _chat_file(ctx)

    result = await move_chat_to_project(
        ctx,
        {
            "project_id": str(project.id),
            "files": "sort",
            "mapping": {"doc.txt": "Docs"},
        },
    )

    assert result.payload["files"] == "sort"
    row = await _state(ctx, chat_row.id)
    assert row.path == "Docs/doc.txt"


async def test_sort_strategy_accepts_nested_chat_path(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project, folder="Docs")
    chat_row = await _chat_file(ctx, "report.txt", subfolder="drafts")

    await move_chat_to_project(
        ctx,
        {
            "project_id": str(project.id),
            "files": "sort",
            "mapping": {"drafts/report.txt": "Docs"},
        },
    )

    row = await _state(ctx, chat_row.id)
    assert row.path == "Docs/report.txt"


async def test_sort_strategy_rejects_unknown_folder_without_changes(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project, folder="Docs")
    chat_row = await _chat_file(ctx)

    with pytest.raises(SkillError) as caught:
        await move_chat_to_project(
            ctx,
            {
                "project_id": str(project.id),
                "files": "sort",
                "mapping": {"doc.txt": "Missing"},
            },
        )

    assert "Доступные папки" in str(caught.value)
    await ctx.session.refresh(ctx.conversation)
    assert ctx.conversation.project_id is None
    row = await _state(ctx, chat_row.id)
    assert row.project_id != project.id


async def test_sort_strategy_requires_every_file_in_mapping(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project, folder="Docs")
    await _chat_file(ctx)

    with pytest.raises(SkillError) as caught:
        await move_chat_to_project(
            ctx,
            {"project_id": str(project.id), "files": "sort", "mapping": {}},
        )

    assert "mapping" in str(caught.value)


async def test_sort_strategy_accepts_intermediate_folder(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project, folder="Docs/2026")
    chat_row = await _chat_file(ctx)

    await move_chat_to_project(
        ctx,
        {
            "project_id": str(project.id),
            "files": "sort",
            "mapping": {"doc.txt": "Docs"},
        },
    )

    row = await _state(ctx, chat_row.id)
    assert row.path == "Docs/doc.txt"


async def test_root_move_avoids_folder_with_the_same_name(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project, folder="doc.txt")
    chat_row = await _chat_file(ctx)

    await move_chat_to_project(ctx, {"project_id": str(project.id), "files": "root"})

    row = await _state(ctx, chat_row.id)
    assert row.path == "doc (2).txt"


async def test_system_project_is_rejected(ctx) -> None:
    system = await get_or_create_attachments_project(ctx.session, ctx.settings, ctx.user)
    await _chat_file(ctx)

    with pytest.raises(SkillError) as caught:
        await move_chat_to_project(ctx, {"project_id": str(system.id)})

    assert "служебный" in str(caught.value)
    await ctx.session.refresh(ctx.conversation)
    assert ctx.conversation.project_id is None


def test_dotfile_rename_keeps_dot_prefix() -> None:
    from app.services.conversations import _free_migration_path

    assert _free_migration_path(".env", {".env"}) == ".env (2)"


async def test_path_plan_error_leaves_chat_and_file_untouched(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await create_file(
        ctx.session,
        ctx.user,
        project,
        ctx.settings,
        _BytesStream(b"root"),
        "Docs",
        "text/plain",
        None,
    )
    await ctx.session.commit()
    chat_row = await _chat_file(ctx, "x.txt", subfolder="Docs")
    allowed = {skill.key: skill for skill in _resolve_skills(ctx.conversation, ctx.settings)}

    outcome = await _execute_tool_call(
        ctx.session,
        ctx.user,
        ctx.conversation,
        allowed,
        ToolCall(
            id="move-1",
            name="move_chat_to_project",
            arguments=f'{{"project_id": "{project.id}", "files": "root"}}',
        ),
        settings=ctx.settings,
    )

    assert outcome.status == "error"
    await ctx.session.refresh(ctx.conversation)
    assert ctx.conversation.project_id is None
    row = await ctx.session.get(WorkspaceFile, chat_row.id)
    assert row is not None
    assert row.project_id != project.id


async def test_api_patch_accepts_chat_files_strategy(app, owner, client) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="API chat", model="test-model")
        session.add(conversation)
        await session.flush()
        hidden = await get_or_create_attachments_project(session, app.state.settings, user)
        row = await create_file(
            session,
            user,
            hidden,
            app.state.settings,
            _BytesStream(b"chat"),
            "doc.txt",
            "text/plain",
            f"chat-{conversation.id}",
        )
        await attach_file(session, user, conversation, row.id, app.state.settings)
        project = Project(user_id=user.id, name="Target")
        session.add(project)
        await session.flush()
        await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(b"project"),
            "existing.txt",
            "text/plain",
            "Docs",
        )
        await session.commit()
        conversation_id = conversation.id
        project_id = project.id
        file_id = row.id

    response = await client.patch(
        f"/api/v1/conversations/{conversation_id}",
        json={"project_id": str(project_id), "chat_files": "chat_folder"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["project_id"] == str(project_id)

    async with app.state.db.session_factory() as session:
        moved = await session.get(WorkspaceFile, file_id)
        assert moved is not None
        assert moved.path == "API chat/doc.txt"


async def test_api_patch_rejects_unknown_chat_files_strategy(owner, client) -> None:
    chat = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert chat.status_code == 201, chat.text

    response = await client.patch(
        f"/api/v1/conversations/{chat.json()['id']}",
        json={"chat_files": "bogus"},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_api_move_preview_matches_what_the_move_would_do(app, owner, client) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Preview chat", model="test-model")
        session.add(conversation)
        await session.flush()
        hidden = await get_or_create_attachments_project(session, app.state.settings, user)
        row = await create_file(
            session,
            user,
            hidden,
            app.state.settings,
            _BytesStream(b"chat"),
            "doc.txt",
            "text/plain",
            f"chat-{conversation.id}",
        )
        await attach_file(session, user, conversation, row.id, app.state.settings)
        project = Project(user_id=user.id, name="Target")
        session.add(project)
        await session.flush()
        await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(b"project"),
            "existing.txt",
            "text/plain",
            "Docs/2026",
        )
        await session.commit()
        conversation_id = conversation.id
        project_id = project.id

    response = await client.get(
        f"/api/v1/conversations/{conversation_id}/move-preview?project_id={project_id}",
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["chat_files"] == ["doc.txt"]
    assert body["project_has_files"] is True
    assert body["project_folders"] == ["Docs", "Docs/2026"]

    moved = await client.patch(
        f"/api/v1/conversations/{conversation_id}",
        json={"project_id": str(project_id), "chat_files": "root"},
        headers=owner["headers"],
    )
    assert moved.status_code == 200, moved.text

    after = await client.get(
        f"/api/v1/conversations/{conversation_id}/move-preview?project_id={project_id}",
        headers=owner["headers"],
    )
    assert after.status_code == 200, after.text
    assert after.json()["chat_files"] == []


async def test_api_patch_validates_sort_mapping(app, owner, client) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Sort chat", model="test-model")
        session.add(conversation)
        await session.flush()
        hidden = await get_or_create_attachments_project(session, app.state.settings, user)
        for name in ("a.txt", "b.txt"):
            row = await create_file(
                session,
                user,
                hidden,
                app.state.settings,
                _BytesStream(b"chat"),
                name,
                "text/plain",
                f"chat-{conversation.id}",
            )
            await attach_file(session, user, conversation, row.id, app.state.settings)
        project = Project(user_id=user.id, name="Target")
        session.add(project)
        await session.flush()
        await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(b"project"),
            "existing.txt",
            "text/plain",
            "Docs",
        )
        await session.commit()
        conversation_id = conversation.id
        project_id = project.id

    bad_maps = [
        {"a.txt": "Docs"},  # incomplete
        {"a.txt": "Missing", "b.txt": "Missing"},  # unknown folder
        {"a.txt": "../evil", "b.txt": "Docs"},  # traversal
    ]
    for mapping in bad_maps:
        response = await client.patch(
            f"/api/v1/conversations/{conversation_id}",
            json={
                "project_id": str(project_id),
                "chat_files": "sort",
                "chat_file_map": mapping,
            },
            headers=owner["headers"],
        )
        assert response.status_code == 422, (mapping, response.text)

    async with app.state.db.session_factory() as session:
        chat = await session.get(Conversation, conversation_id)
        assert chat is not None
        assert chat.project_id is None


async def test_api_patch_rejects_the_system_project(app, owner, client) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        chat = Conversation(user_id=user.id, model="test-model")
        session.add(chat)
        await session.commit()
        chat_id = chat.id
        system = await get_or_create_attachments_project(session, app.state.settings, user)
        system_id = system.id

    response = await client.patch(
        f"/api/v1/conversations/{chat_id}",
        json={"project_id": str(system_id)},
        headers=owner["headers"],
    )
    assert response.status_code == 422, response.text

    async with app.state.db.session_factory() as session:
        row = await session.get(Conversation, chat_id)
        assert row is not None
        assert row.project_id is None


async def test_move_preview_is_owner_scoped_and_rejects_system(app, owner, client) -> None:
    second = await register_second_user(client)
    async with app.state.db.session_factory() as session:
        second_user = await session.get(User, uuid.UUID(second["user"]["id"]))
        assert second_user is not None
        foreign = await create_project_service(
            session,
            second_user,
            ProjectCreate(name="Foreign"),
            app.state.settings,
        )
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        chat = Conversation(user_id=user.id, model="test-model")
        session.add(chat)
        await session.commit()
        chat_id = chat.id
        system = await get_or_create_attachments_project(session, app.state.settings, user)
        system_id = system.id
        foreign_id = foreign.id

    foreign_response = await client.get(
        f"/api/v1/conversations/{chat_id}/move-preview?project_id={foreign_id}",
        headers=owner["headers"],
    )
    assert foreign_response.status_code == 404, foreign_response.text

    system_response = await client.get(
        f"/api/v1/conversations/{chat_id}/move-preview?project_id={system_id}",
        headers=owner["headers"],
    )
    assert system_response.status_code == 422, system_response.text


async def test_empty_project_does_not_ask(ctx) -> None:
    project = await _project(ctx, "Empty")
    chat_row = await _chat_file(ctx)

    result = await move_chat_to_project(ctx, {"project_id": str(project.id)})

    assert result.payload["files"] == "root"
    await ctx.session.refresh(ctx.conversation)
    assert ctx.conversation.project_id == project.id
    row = await _state(ctx, chat_row.id)
    assert row.path == "doc.txt"


async def test_project_with_structure_and_chat_without_files_does_not_ask(ctx) -> None:
    project = await _project(ctx, "Synchro")
    await _project_file(ctx, project, folder="Docs")

    result = await move_chat_to_project(ctx, {"project_id": str(project.id)})

    assert result.payload["files_moved"] == 0
    await ctx.session.refresh(ctx.conversation)
    assert ctx.conversation.project_id == project.id
