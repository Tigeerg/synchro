"""RAG step 5.1: document chunk splitting, indexing hooks, deletion and migration."""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import select

from alembic import command
from app.core.config import get_settings
from app.models.chat import Conversation
from app.models.doc_chunk import DocChunk
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.attachments import get_or_create_attachments_project
from app.services.doc_chunks import (
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    MAX_CHUNKS_PER_FILE,
    delete_file_chunks,
    reindex_file_chunks,
    split_into_chunks,
)
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file, delete_file
from app.services.workspace_extract import (
    ExtractResult,
    _apply_result,
    _process_extraction,
    auto_extract,
)
from app.skills.handlers import SkillContext, edit_file
from tests.test_projects import create_project

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_split_empty_and_whitespace_text() -> None:
    assert split_into_chunks("") == []
    assert split_into_chunks("   \n\t \n ") == []
    assert split_into_chunks("x", max_chunks=0) == []


def test_split_long_line_hard_cut_with_exact_overlap() -> None:
    text = "".join(chr(ord("a") + (index % 26)) for index in range(4000))
    chunks = split_into_chunks(text)
    assert [len(chunk.text) for chunk in chunks] == [CHUNK_SIZE, CHUNK_SIZE, 1400]
    assert all(chunk.start_line == 1 and chunk.end_line == 1 for chunk in chunks)
    assert chunks[0].text[-CHUNK_OVERLAP:] == chunks[1].text[:CHUNK_OVERLAP]
    assert chunks[1].text[-CHUNK_OVERLAP:] == chunks[2].text[:CHUNK_OVERLAP]
    assert chunks == split_into_chunks(text)  # deterministic


def test_split_lines_word_boundaries_and_line_numbers() -> None:
    lines = [f"Строка {index:02d}: " + "слово " * 8 for index in range(1, 21)]
    text = "\n".join(lines)
    chunks = split_into_chunks(text, chunk_size=220, overlap=40)
    assert len(chunks) > 3
    assert all(0 < len(chunk.text) <= 220 for chunk in chunks)
    assert [chunk.start_line for chunk in chunks] == sorted(chunk.start_line for chunk in chunks)
    assert chunks[0].start_line == 1
    assert chunks[-1].end_line == 20
    # Every source line is covered by at least one chunk range.
    covered = set()
    for chunk in chunks:
        assert 1 <= chunk.start_line <= chunk.end_line <= 20
        covered.update(range(chunk.start_line, chunk.end_line + 1))
    assert covered == set(range(1, 21))
    # Chunks never split in the middle of a word: each chunk ends at a whole word.
    for chunk in chunks:
        assert chunk.text == chunk.text.strip()
        assert not chunk.text.endswith("сло")
    # Overlap: the tail of one chunk appears at the start of the next.
    for previous, following in zip(chunks, chunks[1:], strict=False):
        overlap_candidate = previous.text[-30:]
        assert overlap_candidate in following.text or previous.end_line == 20


def test_split_respects_max_chunks_limit() -> None:
    chunks = split_into_chunks("a" * 1_000_000, chunk_size=500, overlap=50)
    assert len(chunks) == MAX_CHUNKS_PER_FILE
    chunks = split_into_chunks("a" * 5_000, chunk_size=100, overlap=20, max_chunks=3)
    assert len(chunks) == 3


async def _create_project_file(
    app,
    client,
    owner: dict,
    name: str = "note.txt",
    data: bytes = b"data",
    *,
    extracted: str | None = None,
    anonymized: str | None = None,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    project = await create_project(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project_row = await session.get(Project, uuid.UUID(project["id"]))
        assert user is not None and project_row is not None
        row = await create_file(
            session,
            user,
            project_row,
            app.state.settings,
            _BytesStream(data),
            name,
            "text/plain",
            None,
        )
        row.extracted_text = extracted
        row.anonymized_text = anonymized
        row.extract_status = "ready" if extracted is not None else "pending"
        await session.commit()
        return user.id, project_row.id, row.id


async def test_reindex_replaces_chunks_uses_anonymized_text_and_clears_empty(
    app, client, owner
) -> None:
    raw = "СЫРОЙ " * 300
    anonymized = "обезличенный " * 500
    user_id, _project_id, file_id = await _create_project_file(
        app, client, owner, extracted=raw, anonymized=anonymized
    )

    first = await reindex_file_chunks(app.state.db, user_id, file_id)
    assert first > 1
    async with app.state.db.session_factory() as session:
        rows = list(
            await session.scalars(
                select(DocChunk).where(DocChunk.file_id == file_id).order_by(DocChunk.chunk_no)
            )
        )
    assert [row.chunk_no for row in rows] == list(range(first))
    assert all(row.user_id == user_id for row in rows)
    assert "обезличенный" in rows[0].text
    assert "СЫРОЙ" not in rows[0].text
    assert all(1 <= row.start_line <= row.end_line for row in rows)

    # Change the text and re-index: old chunks are replaced, no duplicates.
    new_text = "новый текст " * 30
    async with app.state.db.session_factory() as session:
        file_row = await session.get(WorkspaceFile, file_id)
        assert file_row is not None
        file_row.anonymized_text = new_text
        file_row.extracted_text = "старый сырой"
        await session.commit()
    second = await reindex_file_chunks(app.state.db, user_id, file_id)
    assert second >= 1 and second != first
    async with app.state.db.session_factory() as session:
        rows = list(await session.scalars(select(DocChunk).where(DocChunk.file_id == file_id)))
    assert len(rows) == second
    assert all("новый текст" in row.text for row in rows)
    assert sorted(row.chunk_no for row in rows) == list(range(second))

    # No text at all -> old chunks are removed (0 chunks).
    async with app.state.db.session_factory() as session:
        file_row = await session.get(WorkspaceFile, file_id)
        assert file_row is not None
        file_row.anonymized_text = None
        file_row.extracted_text = None
        await session.commit()
    assert await reindex_file_chunks(app.state.db, user_id, file_id) == 0
    async with app.state.db.session_factory() as session:
        remaining = list(await session.scalars(select(DocChunk).where(DocChunk.file_id == file_id)))
    assert remaining == []


async def test_reindex_falls_back_to_raw_extracted_text(app, client, owner) -> None:
    user_id, _project_id, file_id = await _create_project_file(
        app, client, owner, extracted="сырой извлечённый текст", anonymized=None
    )
    count = await reindex_file_chunks(app.state.db, user_id, file_id)
    assert count == 1
    async with app.state.db.session_factory() as session:
        row = await session.scalar(select(DocChunk).where(DocChunk.file_id == file_id))
    assert row is not None and row.text == "сырой извлечённый текст"


async def test_reindex_error_is_logged_and_does_not_raise(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, _project_id, file_id = await _create_project_file(
        app, client, owner, extracted="текст"
    )
    assert await reindex_file_chunks(app.state.db, user_id, file_id) == 1

    def broken_split(*args, **kwargs):
        raise RuntimeError("split failed")

    monkeypatch.setattr("app.services.doc_chunks.split_into_chunks", broken_split)
    result = await reindex_file_chunks(app.state.db, user_id, file_id)
    assert result == 0
    # The old chunks remain intact because the failed index did not commit a delete.
    async with app.state.db.session_factory() as session:
        rows = list(await session.scalars(select(DocChunk).where(DocChunk.file_id == file_id)))
    assert len(rows) == 1


async def test_auto_extract_creates_chunks_with_anonymized_text(app, client, owner) -> None:
    user_id, project_id, file_id = await _create_project_file(
        app,
        client,
        owner,
        name="contact.txt",
        data=b"contact alice@example.com phone 8 916 123 45 67\nsecond line",
    )
    await auto_extract(app.state.db, app.state.settings, user_id, project_id, file_id)

    async with app.state.db.session_factory() as session:
        file_row = await session.get(WorkspaceFile, file_id)
        assert file_row is not None
        assert file_row.extract_status == "ready"
        assert file_row.anonymized_text and "[EMAIL_1]" in file_row.anonymized_text
        rows = list(
            await session.scalars(
                select(DocChunk).where(DocChunk.file_id == file_id).order_by(DocChunk.chunk_no)
            )
        )
    assert rows
    combined = "\n".join(row.text for row in rows)
    assert "[EMAIL_1]" in combined and "[PHONE_1]" in combined
    assert "alice@example.com" not in combined


async def test_failed_extraction_clears_stale_chunks(app, client, owner, monkeypatch) -> None:
    user_id, project_id, file_id = await _create_project_file(
        app, client, owner, extracted="старый текст", anonymized="старый обезличенный"
    )
    assert await reindex_file_chunks(app.state.db, user_id, file_id) == 1
    async with app.state.db.session_factory() as session:
        file_row = await session.get(WorkspaceFile, file_id)
        assert file_row is not None
        file_row.extract_status = "pending"
        await session.commit()

    def fake_run_and_store(row, settings) -> None:
        _apply_result(
            row,
            ExtractResult(status="failed", error="boom", text=None, meta={}),
        )

    monkeypatch.setattr("app.services.workspace_extract._run_and_store", fake_run_and_store)
    status = await _process_extraction(
        app.state.db, app.state.settings, user_id, project_id, file_id
    )
    assert status == "failed"
    async with app.state.db.session_factory() as session:
        rows = list(await session.scalars(select(DocChunk).where(DocChunk.file_id == file_id)))
    assert rows == []


async def _skill_context_with_file(app, owner, content: bytes):
    session = app.state.db.session_factory()
    context_session = await session.__aenter__()
    try:
        user = await context_session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Docs", model="test-model")
        context_session.add(conversation)
        await context_session.flush()
        hidden = await get_or_create_attachments_project(context_session, app.state.settings, user)
        row = await create_file(
            context_session,
            user,
            hidden,
            app.state.settings,
            _BytesStream(content),
            "a.txt",
            "text/plain",
            f"chat-{conversation.id}",
        )
        row.extracted_text = content.decode("utf-8")
        row.anonymized_text = content.decode("utf-8")
        row.extract_status = "ready"
        await context_session.commit()
        context = SkillContext(
            session=context_session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        return context, row.id, user.id
    except Exception:
        await session.__aexit__(None, None, None)
        raise


async def test_edit_file_reindexes_chunks(app, owner) -> None:
    context, file_id, user_id = await _skill_context_with_file(app, owner, b"hello world\n")
    try:
        assert await reindex_file_chunks(app.state.db, user_id, file_id) == 1
        await edit_file(context, {"path": "a.txt", "find": "world", "replace": "there"})
        async with app.state.db.session_factory() as session:
            rows = list(
                await session.scalars(
                    select(DocChunk).where(DocChunk.file_id == file_id).order_by(DocChunk.chunk_no)
                )
            )
        assert len(rows) == 1
        assert "hello there" in rows[0].text
        assert "hello world" not in rows[0].text
    finally:
        await context.session.close()


async def test_delete_file_removes_chunks(app, client, owner) -> None:
    user_id, project_id, file_id = await _create_project_file(
        app, client, owner, extracted="удаляемый текст"
    )
    assert await reindex_file_chunks(app.state.db, user_id, file_id) == 1
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        project = await session.get(Project, project_id)
        assert user is not None and project is not None
        await delete_file(session, user, app.state.settings, project.id, file_id)
    async with app.state.db.session_factory() as session:
        rows = list(await session.scalars(select(DocChunk).where(DocChunk.file_id == file_id)))
    assert rows == []


async def test_delete_file_chunks_helper_deletes_only_target(app, client, owner) -> None:
    user_id, _project_id, file_id = await _create_project_file(
        app, client, owner, extracted="текст для очистки"
    )
    assert await reindex_file_chunks(app.state.db, user_id, file_id) == 1
    async with app.state.db.session_factory() as session:
        await delete_file_chunks(session, file_id)
        await session.commit()
        rows = list(await session.scalars(select(DocChunk).where(DocChunk.file_id == file_id)))
    assert rows == []


def _alembic_config() -> Config:
    # No config file: env.py must not call logging.fileConfig (it would replace
    # pytest's root handler and break caplog for later tests).
    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def test_0085_doc_chunks_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    from alembic.script import ScriptDirectory

    database_path = tmp_path / "doc_chunks.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()
    try:
        heads = ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads()
        assert len(heads) == 1
        config = _alembic_config()
        command.upgrade(config, "0084_workspace_team_priority")
        with sqlite3.connect(database_path) as connection:
            tables_before = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        assert "doc_chunks" not in tables_before

        command.upgrade(config, "head")
        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(doc_chunks)")}
            indexes = {row[1] for row in connection.execute("PRAGMA index_list(doc_chunks)")}
            fks = connection.execute("PRAGMA foreign_key_list(doc_chunks)").fetchall()
        assert {
            "id",
            "user_id",
            "file_id",
            "chunk_no",
            "text",
            "start_line",
            "end_line",
            "created_at",
        } <= columns
        assert {
            "ix_doc_chunks_user_id",
            "ix_doc_chunks_file_id",
            "ux_doc_chunks_file_chunk",
        } <= indexes
        assert any(fk[2] == "workspace_files" and fk[6] == "CASCADE" for fk in fks)
        assert any(fk[2] == "users" and fk[6] == "CASCADE" for fk in fks)

        command.downgrade(config, "0084_workspace_team_priority")
        with sqlite3.connect(database_path) as connection:
            tables_after = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        assert "doc_chunks" not in tables_after
        command.upgrade(config, "head")
    finally:
        get_settings.cache_clear()
