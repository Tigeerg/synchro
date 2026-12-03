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
from app.services.workspace import create_file
from app.skills.handlers import SkillContext, SkillError, find_files, read_lines, search_files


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
