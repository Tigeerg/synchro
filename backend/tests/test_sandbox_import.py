"""Workspace hydration: project files into the chat sandbox (E5.1)."""

from __future__ import annotations

import uuid

from app.models.chat import Conversation
from app.models.project import Project
from app.models.user import User
from app.services.code_sandbox import cleanup_workspace, read_workspace_file
from app.services.workspace import create_file
from app.skills.handlers import SkillContext, sandbox_import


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

        read = read_workspace_file(workspace, "src/main.py")
        assert read["status"] == "ok"
        assert "print('hi')" in read["content"]

        skipped = read_workspace_file(workspace, "data.bin")
        assert skipped["status"] != "ok"
    finally:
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
