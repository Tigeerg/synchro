"""BUG-023: implicit folders via list_files/create_folder/move_file and `folder`."""

from __future__ import annotations

import uuid

import pytest

from app.models.chat import Conversation
from app.models.project import Project
from app.models.user import User
from app.services.attachments import attach_file
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file
from app.skills.handlers import HANDLERS, SkillContext, SkillError


async def _ctx(app, owner: dict, with_file: bool = True):

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = Project(user_id=user.id, name="Folders")
        session.add(project)
        await session.flush()
        conversation = Conversation(user_id=user.id, model="test-model", project_id=project.id)
        session.add(conversation)
        await session.flush()
        if with_file:
            row = await create_file(
                session,
                user,
                project,
                app.state.settings,
                _BytesStream(b"data"),
                "a.txt",
                "text/plain",
                None,
            )
            await attach_file(session, user, conversation, row.id, app.state.settings)
        await session.commit()
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        return context, project, session


async def test_list_create_move_folder(app, owner: dict) -> None:
    context, project, session = await _ctx(app, owner)
    listed = await HANDLERS["list_files"](context, {})
    assert listed.payload is not None
    assert any(item["path"] == "a.txt" for item in listed.payload["items"])

    created = await HANDLERS["create_folder"](context, {"folder": "графики"})
    assert "подготовлена" in created.summary

    moved = await HANDLERS["move_file"](context, {"name": "a.txt", "folder": "графики"})
    assert moved.payload is not None and moved.payload["path"] == "графики/a.txt"

    after = await HANDLERS["list_files"](context, {})
    assert "графики" in after.payload["folders"]

    await session.close()


async def test_move_file_rejects_escape(app, owner: dict) -> None:
    context, project, session = await _ctx(app, owner)
    with pytest.raises(SkillError, match="папка"):
        await HANDLERS["move_file"](context, {"name": "a.txt", "folder": "../evil"})
    await session.close()


async def test_generator_honours_folder(app, owner: dict) -> None:
    context, project, session = await _ctx(app, owner, with_file=False)
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>'
    from dataclasses import replace

    ctx = replace(context, arguments={"svg": svg, "title": "Схема", "folder": "схемы"})
    result = await HANDLERS["render_svg"](ctx, {"svg": svg, "title": "Схема", "folder": "схемы"})
    assert result.payload is not None

    from sqlalchemy import select

    from app.models.workspace import WorkspaceFile

    row = await session.scalar(select(WorkspaceFile).where(WorkspaceFile.project_id == project.id))
    assert row is not None and row.path.startswith("схемы/")
    await session.close()


async def test_projectless_chat_is_isolated(app, owner: dict) -> None:
    """A projectless chat sees/moves only its own files, never another chat's."""
    from sqlalchemy import select

    from app.models.workspace import WorkspaceFile
    from app.services.attachments import attach_file, get_or_create_attachments_project

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await get_or_create_attachments_project(session, app.state.settings, user)
        conv_a = Conversation(user_id=user.id, model="test-model", project_id=None)
        conv_b = Conversation(user_id=user.id, model="test-model", project_id=None)
        session.add_all([conv_a, conv_b])
        await session.flush()
        row_a = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(b"a"),
            "a.txt",
            "text/plain",
            f"chat-{conv_a.id}",
        )
        await attach_file(session, user, conv_a, row_a.id, app.state.settings)
        row_b = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(b"b"),
            "b.txt",
            "text/plain",
            f"chat-{conv_b.id}",
        )
        await attach_file(session, user, conv_b, row_b.id, app.state.settings)
        await session.commit()
        context = SkillContext(
            session=session,
            user=user,
            conversation=conv_a,
            settings=app.state.settings,
        )

    listed = await HANDLERS["list_files"](context, {})
    names = {item["name"] for item in listed.payload["items"]}
    assert names == {"a.txt"}  # b.txt belongs to the other chat

    with pytest.raises(SkillError, match="не найден"):
        await HANDLERS["move_file"](context, {"name": "b.txt", "folder": "x"})
    with pytest.raises(SkillError, match="не найден"):
        await HANDLERS["delete_file"](context, {"name": "b.txt"})

    # Moving an own file keeps the internal chat namespace, shows a clean path.
    moved = await HANDLERS["move_file"](context, {"name": "a.txt", "folder": "Изображения"})
    assert moved.payload["path"] == "Изображения/a.txt"
    stored = await context.session.scalar(select(WorkspaceFile).where(WorkspaceFile.id == row_a.id))
    await context.session.refresh(stored)
    assert stored.path == f"chat-{context.conversation.id}/Изображения/a.txt"
    await context.session.close()


async def test_move_file_renames_with_new_name(app, owner: dict) -> None:
    context, project, session = await _ctx(app, owner)
    renamed = await HANDLERS["move_file"](context, {"name": "a.txt", "new_name": "b.txt"})
    assert renamed.payload is not None and renamed.payload["path"] == "b.txt"
    moved = await HANDLERS["move_file"](
        context, {"name": "b.txt", "folder": "графики", "new_name": "c.txt"}
    )
    assert moved.payload is not None and moved.payload["path"] == "графики/c.txt"
    await session.close()


async def test_read_chat_file_returns_anonymized_text(app, owner: dict) -> None:
    from sqlalchemy import select

    from app.models.workspace import WorkspaceFile

    context, project, session = await _ctx(app, owner)
    row = await session.scalar(select(WorkspaceFile).where(WorkspaceFile.project_id == project.id))
    assert row is not None
    row.extract_status = "ready"
    row.extracted_text = "Иван Иванов, телефон +7 900 000-00-00"
    row.anonymized_text = "Пользователь, телефон [номер]"
    await session.commit()

    result = await HANDLERS["read_chat_file"](context, {"name": "a.txt"})
    assert result.payload is not None
    assert result.payload["content"] == "Пользователь, телефон [номер]"
    assert result.payload["source"] == "anonymized_text"
    assert result.payload["truncated"] is False
    await session.close()


async def test_delete_file_removes_row_and_storage(app, owner: dict) -> None:
    from pathlib import Path

    from sqlalchemy import select

    from app.models.workspace import WorkspaceFile

    context, project, session = await _ctx(app, owner)
    row = await session.scalar(select(WorkspaceFile).where(WorkspaceFile.project_id == project.id))
    assert row is not None
    storage = Path(context.settings.workspace_dir) / str(row.user_id) / str(row.project_id)
    assert (storage / str(row.id)).exists() or (storage / f"{row.id}.bin").exists()

    result = await HANDLERS["delete_file"](context, {"name": "a.txt"})
    assert result.payload is not None and result.payload["path"] == "a.txt"

    remaining = (
        await session.scalars(select(WorkspaceFile).where(WorkspaceFile.project_id == project.id))
    ).all()
    assert remaining == []
    await session.close()


async def test_move_chat_to_project_migrates_files(app, owner: dict, client) -> None:
    """Attaching a projectless chat to a project moves its files into the
    project's shared store (chat-<id>/ prefix stripped, disk relocated)."""

    from app.models.workspace import WorkspaceFile
    from app.services.attachments import attach_file, get_or_create_attachments_project
    from app.services.workspace import resolve_file_path

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        hidden = await get_or_create_attachments_project(session, app.state.settings, user)
        conversation = Conversation(user_id=user.id, model="test-model", project_id=None)
        session.add(conversation)
        await session.flush()
        row = await create_file(
            session,
            user,
            hidden,
            app.state.settings,
            _BytesStream(b"data"),
            "img.png",
            "image/png",
            f"chat-{conversation.id}",
        )
        await attach_file(session, user, conversation, row.id, app.state.settings)
        project = Project(user_id=user.id, name="Target")
        session.add(project)
        await session.commit()
        conv_id = conversation.id
        row_id = row.id
        project_id = project.id
        old_disk = resolve_file_path(app.state.settings, row)
        assert old_disk.exists()

    response = await client.patch(
        f"/api/v1/conversations/{conv_id}",
        json={"project_id": str(project_id)},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text

    async with app.state.db.session_factory() as session:
        moved = await session.get(WorkspaceFile, row_id)
        assert moved is not None
        assert moved.project_id == project_id
        assert moved.path == "img.png"  # chat-<id>/ stripped
        new_disk = resolve_file_path(app.state.settings, moved)
        assert new_disk.exists() and not old_disk.exists()
