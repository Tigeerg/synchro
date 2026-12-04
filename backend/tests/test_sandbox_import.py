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


async def test_sandbox_export_refuses_to_retype_a_document(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Docs")
        session.add(project)
        await session.flush()
        # A binary document (a real .docx is a ZIP, i.e. not valid UTF-8).
        docx_bytes = b"PK\x03\x04\xff\xfe\x00\x01document"
        row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(docx_bytes),
            "report.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            None,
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
        write_workspace_file(workspace, "draft.md", "# Revised\n")
        try:
            await sandbox_export(context, {"path": "draft.md", "target": "report.docx"})
        except Exception as exc:  # noqa: BLE001 - the message is the contract
            assert "docx" in str(exc) or "бинарн" in str(exc) or "текст" in str(exc)
        else:  # pragma: no cover - must raise
            raise AssertionError("expected sandbox_export to refuse a .docx destination")

        # The document is untouched.
        assert resolve_file_path(app.state.settings, row).read_bytes() == docx_bytes

    cleanup_workspace(workspace)


async def test_sandbox_export_refuses_plain_text_in_binary_extension(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Docs2")
        session.add(project)
        await session.flush()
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
        write_workspace_file(workspace, "out.md", "text\n")
        try:
            # A brand-new .pdf must not be created from plain text either.
            await sandbox_export(context, {"path": "out.md", "target": "new.pdf"})
        except Exception as exc:  # noqa: BLE001
            assert "pdf" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("expected sandbox_export to refuse a .pdf destination")

    cleanup_workspace(workspace)


async def test_sandbox_export_requires_overwrite_for_existing_text(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Text")
        session.add(project)
        await session.flush()
        row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"old\n"),
            "notes.txt",
            "text/plain",
            None,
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
        write_workspace_file(workspace, "notes.txt", "new\n")
        try:
            await sandbox_export(context, {"path": "notes.txt"})
        except Exception as exc:  # noqa: BLE001
            assert "overwrite" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("expected sandbox_export to require overwrite=true")
        assert resolve_file_path(app.state.settings, row).read_text(encoding="utf-8") == "old\n"

    cleanup_workspace(workspace)


async def test_sandbox_export_never_overwrites_a_binary_file(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Binary")
        session.add(project)
        await session.flush()
        # A text-looking name but binary bytes: the content, not the name, decides.
        row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"\xff\xfe\x00\x01data"),
            "blob.txt",
            "text/plain",
            None,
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
        write_workspace_file(workspace, "next.txt", "text\n")
        try:
            await sandbox_export(
                context, {"path": "next.txt", "target": "blob.txt", "overwrite": True}
            )
        except Exception as exc:  # noqa: BLE001
            assert "бинарн" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("expected sandbox_export to refuse a binary file")
        assert resolve_file_path(app.state.settings, row).read_bytes() == b"\xff\xfe\x00\x01data"

    cleanup_workspace(workspace)


async def test_sandbox_export_fails_closed_on_unknown_extensions(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Formats")
        session.add(project)
        await session.flush()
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
        write_workspace_file(workspace, "out.md", "text\n")
        # Macro-enabled OOXML and an unknown extension are both refused for a new
        # file; a known text extension is accepted.
        for bad in ("macro.xlsm", "secret.xyz", "artwork.psd"):
            try:
                await sandbox_export(context, {"path": "out.md", "target": bad})
            except Exception:  # noqa: BLE001 - refusal is the contract
                pass
            else:  # pragma: no cover
                raise AssertionError(f"expected sandbox_export to refuse {bad!r}")
        for good in (
            "notes.md",
            ".bashrc",
            ".zshrc",
            ".profile",
            ".gitconfig",
            ".env.local",
            "Makefile",
        ):
            created = await sandbox_export(context, {"path": "out.md", "target": good})
            assert created.payload is not None and created.payload["action"] == "создан"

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
        # Overwriting an existing text file requires the explicit opt-in.
        updated = await sandbox_export(context, {"path": "src/main.py", "overwrite": True})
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
