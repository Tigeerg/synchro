"""Workspace hydration: project files into the chat sandbox (E5.1)."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.chat import Conversation
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.code_sandbox import cleanup_workspace, read_workspace_file, write_workspace_file
from app.services.workspace import create_file, resolve_file_path
from app.skills.handlers import SkillContext, sandbox_export, sandbox_import


class _Stream:
    """Async-readable in-memory stream for create_file."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.offset = 0

    async def read(self, size: int = -1) -> bytes:
        if self.offset >= len(self.data):
            return b""
        if size is None or size < 0:
            size = len(self.data)
        chunk = self.data[self.offset : self.offset + size]
        self.offset += len(chunk)
        return chunk


async def test_sandbox_import_copies_text_files_and_skips_binary(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Hydration")
        session.add(project)
        await session.flush()
        await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"print('hi')\n"),
            "main.py",
            "text/plain",
            "src",
        )
        await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"\xff\xfe\x00\x01binary"),
            "data.bin",
            "application/octet-stream",
            None,
        )
        # A folder marker and an oversized file must both be skipped.
        session.add(
            WorkspaceFile(
                user_id=user.id,
                project_id=project.id,
                path="folder/.keep",
                name=".keep",
                mime="text/plain",
                size_bytes=0,
                sha256="0" * 64,
                storage_key="x",
                extract_status="ready",
            )
        )
        await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"A" * 210_000),
            "big.txt",
            "text/plain",
            None,
        )
        conversation = Conversation(
            user_id=user.id, project_id=project.id, title="Code", model="test-model"
        )
        session.add(conversation)
        await session.commit()

        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        result = await sandbox_import(context, {})
        workspace = str(conversation.id)

    try:
        assert result.payload is not None
        assert result.payload["imported"] == 1
        assert "data.bin" in result.payload["skipped"]
        assert "big.txt" in result.payload["skipped"]
        assert not any(".keep" in item for item in result.payload["skipped"])

        read = read_workspace_file(workspace, "src/main.py")
        assert read["status"] == "ok"
        assert "print('hi')" in read["content"]

        skipped = read_workspace_file(workspace, "data.bin")
        assert skipped["status"] != "ok"
    finally:
        cleanup_workspace(workspace)


async def test_sandbox_export_requires_a_project(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="No project", model="test-model")
        session.add(conversation)
        await session.commit()
        workspace = str(conversation.id)
        write_workspace_file(workspace, "x.txt", "hi")
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        try:
            await sandbox_export(context, {"path": "x.txt"})
        except Exception as exc:  # noqa: BLE001 - the message is the contract
            assert "проект" in str(exc)
        else:  # pragma: no cover - must raise
            raise AssertionError(
                "expected a SkillError when exporting into a chat without a project"
            )

        # Nothing was written anywhere (the hidden "Вложения" project is untouched).
        written = await session.scalar(
            select(WorkspaceFile).where(WorkspaceFile.user_id == user.id)
        )
        assert written is None

    cleanup_workspace(workspace)


async def test_sandbox_import_requires_a_project(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="No project", model="test-model")
        session.add(conversation)
        await session.commit()
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        try:
            await sandbox_import(context, {})
        except Exception as exc:  # noqa: BLE001 - the message is the contract
            assert "проект" in str(exc)
        else:  # pragma: no cover - must raise
            raise AssertionError("expected a SkillError for a chat without a project")


async def test_sandbox_export_updates_and_creates_project_files(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Export")
        session.add(project)
        await session.flush()
        existing = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"old content\n"),
            "main.py",
            "text/plain",
            "src",
        )
        conversation = Conversation(
            user_id=user.id, project_id=project.id, title="Code", model="test-model"
        )
        session.add(conversation)
        await session.commit()
        workspace = str(conversation.id)
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )

        write_workspace_file(workspace, "src/main.py", "new content\n")
        updated = await sandbox_export(context, {"path": "src/main.py"})
        assert updated.payload is not None
        assert updated.payload["action"] == "обновлён"
        refreshed = await session.get(WorkspaceFile, existing.id)
        assert refreshed is not None
        assert resolve_file_path(app.state.settings, refreshed).read_text(encoding="utf-8") == (
            "new content\n"
        )

        write_workspace_file(workspace, "docs/readme.md", "# hello\n")
        created = await sandbox_export(context, {"path": "docs/readme.md"})
        assert created.payload is not None
        assert created.payload["action"] == "создан"
        found = await session.scalar(
            select(WorkspaceFile).where(
                WorkspaceFile.project_id == project.id,
                WorkspaceFile.path == "docs/readme.md",
            )
        )
        assert found is not None
        assert resolve_file_path(app.state.settings, found).read_text(encoding="utf-8") == (
            "# hello\n"
        )

    cleanup_workspace(workspace)
