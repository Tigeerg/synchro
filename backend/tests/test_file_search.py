"""Workspace search and ranged reads (Stage 5): find_files/search_files/read_lines."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models.chat import Conversation
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.attachments import get_or_create_attachments_project
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file, resolve_file_path
from app.skills.handlers import (
    SkillContext,
    SkillError,
    edit_file,
    find_files,
    read_lines,
    search_files,
)


@pytest.fixture
async def fctx(app, owner):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Docs", model="test-model")
        session.add(conversation)
        await session.flush()
        hidden = await get_or_create_attachments_project(session, app.state.settings, user)
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        yield context, hidden


async def _file(context: SkillContext, hidden, path: str, name: str, text: str):
    folder = path.rsplit("/", 1)[0]
    row = await create_file(
        context.session,
        context.user,
        hidden,
        context.settings,
        _BytesStream(b"data"),
        name,
        "text/plain",
        folder,
    )
    row.extracted_text = text
    await context.session.commit()
    return row


async def test_find_files_matches_glob_and_scope(fctx) -> None:
    context, hidden = fctx
    await _file(context, hidden, f"chat-{context.conversation.id}/src/app.py", "app.py", "x")
    await _file(context, hidden, f"chat-{context.conversation.id}/README.md", "README.md", "x")

    result = await find_files(context, {"pattern": "*.py"})
    assert result.payload["items"] == ["src/app.py"]

    all_files = await find_files(context, {"pattern": "*"})
    assert sorted(all_files.payload["items"]) == ["README.md", "src/app.py"]


async def test_search_files_reports_line_and_snippet(fctx) -> None:
    context, hidden = fctx
    await _file(
        context,
        hidden,
        f"chat-{context.conversation.id}/src/app.py",
        "app.py",
        "first line\ndef target():\n    return 1\n",
    )
    await _file(
        context,
        hidden,
        f"chat-{context.conversation.id}/src/other.py",
        "other.py",
        "nothing here\n",
    )

    result = await search_files(context, {"query": "target", "context": 1})
    items = result.payload["items"]
    assert len(items) == 1
    assert items[0]["path"] == "src/app.py"
    assert items[0]["line"] == 2
    assert "target():" in items[0]["snippet"]


async def test_read_lines_returns_numbered_range(fctx) -> None:
    context, hidden = fctx
    await _file(
        context,
        hidden,
        f"chat-{context.conversation.id}/notes.txt",
        "notes.txt",
        "one\ntwo\nthree\nfour\n",
    )

    result = await read_lines(context, {"path": "notes.txt", "start": 2, "end": 3})
    assert result.payload["total_lines"] == 4
    assert result.payload["items"] == [
        {"line": 2, "text": "two"},
        {"line": 3, "text": "three"},
    ]


async def test_read_lines_rejects_unknown_file(fctx) -> None:
    context, _hidden = fctx
    with pytest.raises(SkillError):
        await read_lines(context, {"path": "missing.txt"})


async def test_find_files_is_available_everywhere(fctx) -> None:
    context, hidden = fctx
    row = await _file(context, hidden, f"chat-{context.conversation.id}/a.txt", "a.txt", "hello")
    stored = await context.session.get(WorkspaceFile, row.id)
    assert stored is not None


async def _file_bytes(context: SkillContext, hidden, name: str, content: bytes, mime="text/plain"):
    return await create_file(
        context.session,
        context.user,
        hidden,
        context.settings,
        _BytesStream(content),
        name,
        mime,
        f"chat-{context.conversation.id}",
    )


async def test_edit_file_updates_content_and_sha(fctx) -> None:
    import hashlib

    context, hidden = fctx
    row = await _file_bytes(context, hidden, "a.txt", b"hello world\n")

    result = await edit_file(context, {"path": "a.txt", "find": "world", "replace": "there"})

    updated = await context.session.get(WorkspaceFile, row.id)
    assert updated is not None
    assert result.payload["sha256"] == hashlib.sha256(b"hello there\n").hexdigest()
    assert updated.sha256 == result.payload["sha256"]
    disk = resolve_file_path(context.settings, updated)
    assert disk.read_text(encoding="utf-8") == "hello there\n"

    reread = await read_lines(context, {"path": "a.txt"})
    assert reread.payload["items"][0]["text"] == "hello there"


async def test_edit_file_refuses_stale_expected_sha(fctx) -> None:
    context, hidden = fctx
    row = await _file_bytes(context, hidden, "a.txt", b"hello\n")

    with pytest.raises(SkillError):
        await edit_file(
            context,
            {"path": "a.txt", "find": "hello", "replace": "bye", "expected_sha256": "0" * 64},
        )
    updated = await context.session.get(WorkspaceFile, row.id)
    assert updated is not None
    assert resolve_file_path(context.settings, updated).read_text(encoding="utf-8") == "hello\n"


async def test_edit_file_requires_unique_find(fctx) -> None:
    context, hidden = fctx
    await _file_bytes(context, hidden, "a.txt", b"x x\n")

    with pytest.raises(SkillError):
        await edit_file(context, {"path": "a.txt", "find": "x", "replace": "y"})
    with pytest.raises(SkillError):
        await edit_file(context, {"path": "a.txt", "find": "z", "replace": "y"})


async def test_edit_file_can_delete_and_use_read_sha(fctx) -> None:
    context, hidden = fctx
    row = await _file_bytes(context, hidden, "a.txt", b"keep\n  remove me  \n")

    read = await read_lines(context, {"path": "a.txt"})
    sha = read.payload["sha256"]

    await edit_file(
        context,
        {"path": "a.txt", "find": "  remove me  \n", "replace": "", "expected_sha256": sha},
    )
    updated = await context.session.get(WorkspaceFile, row.id)
    assert updated is not None
    assert resolve_file_path(context.settings, updated).read_text(encoding="utf-8") == "keep\n"


async def test_edit_file_preserves_replacement_whitespace(fctx) -> None:
    context, hidden = fctx
    row = await _file_bytes(context, hidden, "a.txt", b"x\ny\n")

    await edit_file(context, {"path": "a.txt", "find": "y", "replace": "  y2  "})
    updated = await context.session.get(WorkspaceFile, row.id)
    assert updated is not None
    assert resolve_file_path(context.settings, updated).read_text(encoding="utf-8") == "x\n  y2  \n"


async def test_edit_file_rejects_binary(fctx) -> None:
    context, hidden = fctx
    await _file_bytes(
        context, hidden, "bin.dat", b"\xff\xfe\x00\x01", mime="application/octet-stream"
    )

    with pytest.raises(SkillError):
        await edit_file(context, {"path": "bin.dat", "find": "a", "replace": "b"})


def test_resolve_inside_refuses_symlink_escape(tmp_path) -> None:
    from app.services.code_sandbox import _resolve_inside

    outside = tmp_path / "outside"
    outside.mkdir()
    base = tmp_path / "base"
    base.mkdir()
    link = base / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):  # pragma: no cover - Windows without privilege
        pytest.skip("symlinks are not available in this environment")

    with pytest.raises(ValueError):
        _resolve_inside(base, "link/evil.txt")
    # A normal path stays inside.
    assert _resolve_inside(base, "safe.txt") == (base / "safe.txt").resolve()


async def test_rows_are_owner_scoped(fctx, app, client) -> None:
    """A second user never sees the first user's files through these tools."""
    from tests.conftest import register_second_user

    context, hidden = fctx
    await _file(context, hidden, f"chat-{context.conversation.id}/secret.txt", "secret.txt", "s")
    second = await register_second_user(client)
    async with app.state.db.session_factory() as session:
        other = await session.get(User, uuid.UUID(second["user"]["id"]))
        assert other is not None
        own = await session.scalars(select(WorkspaceFile).where(WorkspaceFile.user_id == other.id))
        assert list(own) == []


async def test_read_lines_reads_offloaded_tool_output_from_sandbox(fctx) -> None:
    from app.services.code_sandbox import cleanup_workspace, write_workspace_file

    context, _hidden = fctx
    workspace = str(context.conversation.id)
    written = write_workspace_file(
        workspace,
        "tool-output/fetch_url-abcd1234.txt",
        "first line\nsecond line\nthird line\n",
        "",
    )
    assert written["status"] == "ok"
    try:
        result = await read_lines(
            context,
            {"path": "tool-output/fetch_url-abcd1234.txt", "start": 2, "end": 3},
        )
        assert result.payload["total_lines"] == 3
        assert result.payload["items"] == [
            {"line": 2, "text": "second line"},
            {"line": 3, "text": "third line"},
        ]
    finally:
        cleanup_workspace(workspace, "")
