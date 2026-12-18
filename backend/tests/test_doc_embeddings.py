"""RAG step 5.4b: embedding storage on doc_chunks, backfill service and CLI."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import select

from alembic import command
from app.core.config import Settings, get_settings
from app.embed_documents import _run as cli_run
from app.embed_documents import embed_documents
from app.models.chat import Conversation
from app.models.doc_chunk import DocChunk
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.code_sandbox import cleanup_workspace, write_workspace_file
from app.services.doc_embeddings import (
    embed_file_chunks,
    embed_pending_chunks,
    schedule_file_embedding,
    wait_for_scheduled_embeddings,
)
from app.services.embeddings import EmbeddingError
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file
from app.services.workspace_extract import auto_extract
from app.skills.handlers import SkillContext, edit_file, sandbox_export
from tests.conftest import register_second_user
from tests.test_projects import create_project

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _embed_settings(app, **overrides) -> Settings:
    values: dict = {
        "embeddings_model": "test-embed-model",
        "embeddings_base_url": "https://embed.example.com/v1",
        "embeddings_api_key": "secret-embedding-key",
        "embeddings_dimensions": 3,
        "embeddings_batch_size": 2,
        "embeddings_max_texts": 256,
        "embeddings_timeout_seconds": 5.0,
    }
    values.update(overrides)
    return app.state.settings.model_copy(update=values)


async def _create_files(
    app,
    client,
    owner: dict,
    names: list[str],
    *,
    project_name: str = "Embeddings",
) -> tuple[uuid.UUID, uuid.UUID, dict[str, uuid.UUID]]:
    project = await create_project(client, owner["headers"], name=project_name)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project_row = await session.get(Project, uuid.UUID(project["id"]))
        assert user is not None and project_row is not None
        ids: dict[str, uuid.UUID] = {}
        for name in names:
            row = await create_file(
                session,
                user,
                project_row,
                app.state.settings,
                _BytesStream(f"bytes for {name}".encode()),
                name,
                "text/plain",
                None,
            )
            ids[name] = row.id
        return user.id, project_row.id, ids


async def _add_chunks(
    app,
    user_id: uuid.UUID,
    file_id: uuid.UUID,
    texts: list[str],
) -> list[uuid.UUID]:
    async with app.state.db.session_factory() as session:
        rows = [
            DocChunk(
                user_id=user_id,
                file_id=file_id,
                chunk_no=index,
                text=text,
                start_line=1,
                end_line=1,
            )
            for index, text in enumerate(texts)
        ]
        session.add_all(rows)
        await session.commit()
        return [row.id for row in rows]


async def _chunks_for_file(app, file_id: uuid.UUID) -> list[DocChunk]:
    async with app.state.db.session_factory() as session:
        return list(
            await session.scalars(
                select(DocChunk).where(DocChunk.file_id == file_id).order_by(DocChunk.chunk_no)
            )
        )


class _FakeEmbedder:
    def __init__(self, *, fail_on_call: int | None = None) -> None:
        self.calls: list[list[str]] = []
        self.fail_on_call = fail_on_call

    async def __call__(self, settings, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail_on_call is not None and len(self.calls) == self.fail_on_call:
            raise EmbeddingError("провайдер эмбеддингов недоступен")
        return [
            [float(len(text)), float(len(self.calls)), float(index)]
            for index, text in enumerate(texts)
        ]


def _alembic_config() -> Config:
    # No config file: env.py must not call logging.fileConfig (it would replace
    # pytest's root handler and break caplog for later tests).
    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def test_0086_doc_chunk_embeddings_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    from alembic.script import ScriptDirectory

    database_path = tmp_path / "doc_embeddings.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()
    try:
        heads = ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads()
        assert len(heads) == 1
        assert heads == ["0086_doc_chunk_embeddings"]
        config = _alembic_config()
        command.upgrade(config, "0085_doc_chunks")
        with sqlite3.connect(database_path) as connection:
            columns_before = {row[1] for row in connection.execute("PRAGMA table_info(doc_chunks)")}
        assert {"embedding", "embedding_model", "embedded_at"}.isdisjoint(columns_before)

        command.upgrade(config, "head")
        with sqlite3.connect(database_path) as connection:
            columns = {row[1]: row for row in connection.execute("PRAGMA table_info(doc_chunks)")}
        assert {"embedding", "embedding_model", "embedded_at"} <= set(columns)
        for name in ("embedding", "embedding_model", "embedded_at"):
            assert columns[name][3] == 0  # nullable

        command.downgrade(config, "0085_doc_chunks")
        with sqlite3.connect(database_path) as connection:
            columns_after = {row[1] for row in connection.execute("PRAGMA table_info(doc_chunks)")}
        assert {"embedding", "embedding_model", "embedded_at"}.isdisjoint(columns_after)
        command.upgrade(config, "head")
    finally:
        get_settings.cache_clear()


async def test_embed_pending_chunks_batches_stores_vectors_and_is_idempotent(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, _project_id, files = await _create_files(app, client, owner, ["doc.txt"])
    file_id = files["doc.txt"]
    texts = ["а", "аб", "абв", "абвг", "абвгд"]
    await _add_chunks(app, user_id, file_id, texts)
    fake = _FakeEmbedder()
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)
    settings = _embed_settings(app)

    first = await embed_pending_chunks(app.state.db, settings)
    assert first.chunks_found == 5
    assert first.embedded == 5
    assert first.failed == 0
    assert first.batches == 3
    assert first.errors == []
    assert fake.calls == [texts[:2], texts[2:4], texts[4:]]

    chunks = await _chunks_for_file(app, file_id)
    assert [chunk.embedding_model for chunk in chunks] == [settings.embeddings_model] * 5
    assert all(chunk.embedded_at is not None for chunk in chunks)
    assert all(isinstance(chunk.embedded_at, datetime) for chunk in chunks)
    assert [chunk.embedding for chunk in chunks] == [
        [1.0, 1.0, 0.0],
        [2.0, 1.0, 1.0],
        [3.0, 2.0, 0.0],
        [4.0, 2.0, 1.0],
        [5.0, 3.0, 0.0],
    ]

    # Repeated pass skips already embedded chunks.
    second = await embed_pending_chunks(app.state.db, settings)
    assert second.chunks_found == 0
    assert second.embedded == 0
    assert second.failed == 0
    assert second.batches == 0
    assert len(fake.calls) == 3

    # Changing the model recalculates every chunk with the new model name.
    new_settings = _embed_settings(app, embeddings_model="test-embed-model-v2")
    changed = await embed_pending_chunks(app.state.db, new_settings)
    assert changed.chunks_found == 5
    assert changed.embedded == 5
    assert changed.failed == 0
    assert changed.batches == 3
    chunks_after = await _chunks_for_file(app, file_id)
    assert all(chunk.embedding_model == "test-embed-model-v2" for chunk in chunks_after)
    assert all(chunk.embedding is not None for chunk in chunks_after)


async def test_embed_pending_chunks_limit_filters_and_async_session(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, _project_id, files = await _create_files(
        app, client, owner, ["limit.txt", "a.txt", "b.txt"], project_name="Filters"
    )
    file_limit = files["limit.txt"]
    file_a = files["a.txt"]
    file_b = files["b.txt"]
    await _add_chunks(app, user_id, file_limit, ["l0", "l1", "l2", "l3", "l4"])
    fake = _FakeEmbedder()
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)
    settings = _embed_settings(app)

    limited = await embed_pending_chunks(app.state.db, settings, limit=3)
    assert limited.chunks_found == 3
    assert limited.embedded == 3
    assert limited.batches == 2
    limit_chunks = await _chunks_for_file(app, file_limit)
    assert [chunk.embedding is not None for chunk in limit_chunks] == [
        True,
        True,
        True,
        False,
        False,
    ]

    await _add_chunks(app, user_id, file_a, ["a0"])
    await _add_chunks(app, user_id, file_b, ["b0", "b1"])
    by_file = await embed_pending_chunks(app.state.db, settings, file_ids=[file_b])
    assert by_file.chunks_found == 2
    assert by_file.embedded == 2
    assert all(chunk.embedding is not None for chunk in await _chunks_for_file(app, file_b))
    assert all(chunk.embedding is None for chunk in await _chunks_for_file(app, file_a))

    remaining = await embed_pending_chunks(app.state.db, settings, user_id=user_id)
    assert remaining.chunks_found == 3  # two in limit.txt + one in a.txt
    assert remaining.embedded == 3
    assert all(chunk.embedding is not None for chunk in await _chunks_for_file(app, file_limit))
    assert all(chunk.embedding is not None for chunk in await _chunks_for_file(app, file_a))

    # Empty file_ids means no chunks selected.
    empty = await embed_pending_chunks(app.state.db, settings, file_ids=[])
    assert empty.chunks_found == 0 and empty.embedded == 0

    # An AsyncSession source works directly too.
    _, _project2, files2 = await _create_files(
        app, client, owner, ["c.txt"], project_name="Session"
    )
    file_c = files2["c.txt"]
    await _add_chunks(app, user_id, file_c, ["c0", "c1"])
    async with app.state.db.session_factory() as session:
        session_result = await embed_pending_chunks(session, settings)
        assert session_result.chunks_found == 2
        assert session_result.embedded == 2
        embedded_c = await session.scalar(
            select(DocChunk.embedding).where(DocChunk.file_id == file_c).limit(1)
        )
        assert embedded_c is not None


async def test_embed_pending_chunks_other_user_filter(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner_id, _, owner_files = await _create_files(
        app, client, owner, ["owner.txt"], project_name="OwnerEmb"
    )
    await _add_chunks(app, owner_id, owner_files["owner.txt"], ["owner text"])
    other = await register_second_user(client)
    other_project = await create_project(client, other["headers"], name="OtherEmb")
    async with app.state.db.session_factory() as session:
        other_user = await session.get(User, uuid.UUID(other["user"]["id"]))
        other_project_row = await session.get(Project, uuid.UUID(other_project["id"]))
        assert other_user is not None and other_project_row is not None
        other_file = await create_file(
            session,
            other_user,
            other_project_row,
            app.state.settings,
            _BytesStream(b"other bytes"),
            "other.txt",
            "text/plain",
            None,
        )
        other_id = other_user.id
        other_file_id = other_file.id
    await _add_chunks(app, other_id, other_file_id, ["foreign text"])
    fake = _FakeEmbedder()
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)
    settings = _embed_settings(app)

    result = await embed_pending_chunks(app.state.db, settings, user_id=owner_id)
    assert result.chunks_found == 1
    assert result.embedded == 1
    owner_chunks = await _chunks_for_file(app, owner_files["owner.txt"])
    other_chunks = await _chunks_for_file(app, other_file_id)
    assert owner_chunks[0].embedding is not None
    assert other_chunks[0].embedding is None
    assert other_chunks[0].embedding_model is None

    other_result = await embed_pending_chunks(app.state.db, settings, user_id=other_id)
    assert other_result.chunks_found == 1
    assert other_result.embedded == 1
    assert (await _chunks_for_file(app, other_file_id))[0].embedding is not None


async def test_embed_pending_chunks_provider_error_on_second_batch_preserves_first(
    app, client, owner, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    user_id, _project_id, files = await _create_files(
        app, client, owner, ["secret.txt"], project_name="Partial"
    )
    file_id = files["secret.txt"]
    texts = ["СекретныйТекстОдин", "СекретныйТекстДва", "СекретныйТекстТри"]
    await _add_chunks(app, user_id, file_id, texts)
    fake = _FakeEmbedder(fail_on_call=2)
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)
    settings = _embed_settings(app)

    with caplog.at_level("WARNING"):
        result = await embed_pending_chunks(app.state.db, settings)
    assert result.chunks_found == 3
    assert result.embedded == 2
    assert result.failed == 1
    assert result.batches == 2
    assert result.errors
    assert all("СекретныйТекст" not in error for error in result.errors)
    assert all("secret-embedding-key" not in error for error in result.errors)
    assert "СекретныйТекст" not in caplog.text
    assert "secret-embedding-key" not in caplog.text
    assert len(fake.calls) == 2

    chunks = await _chunks_for_file(app, file_id)
    assert [chunk.embedding is not None for chunk in chunks] == [True, True, False]
    assert chunks[2].embedding_model is None

    # The next pass picks up only the remaining chunk.
    fake.fail_on_call = None
    retry = await embed_pending_chunks(app.state.db, settings)
    assert retry.chunks_found == 1
    assert retry.embedded == 1
    assert retry.failed == 0
    assert (await _chunks_for_file(app, file_id))[2].embedding is not None


async def test_embed_file_chunks_embeds_one_file_only(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, _project_id, files = await _create_files(
        app, client, owner, ["one.txt", "two.txt"], project_name="OneFile"
    )
    await _add_chunks(app, user_id, files["one.txt"], ["one0", "one1"])
    await _add_chunks(app, user_id, files["two.txt"], ["two0"])
    fake = _FakeEmbedder()
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)
    settings = _embed_settings(app)

    count = await embed_file_chunks(app.state.db, settings, files["one.txt"])
    assert count == 2
    assert all(
        chunk.embedding is not None for chunk in await _chunks_for_file(app, files["one.txt"])
    )
    assert all(chunk.embedding is None for chunk in await _chunks_for_file(app, files["two.txt"]))
    assert await embed_file_chunks(app.state.db, settings, files["one.txt"]) == 0


async def test_embed_documents_not_configured_and_configured(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    not_configured = _embed_settings(app, embeddings_model="")
    with pytest.raises(EmbeddingError, match="эмбеддинги не настроены"):
        await embed_pending_chunks(app.state.db, not_configured)

    result = await embed_documents(app.state.db, not_configured)
    assert result.chunks_found == 0
    assert result.embedded == 0
    assert result.failed == 0
    assert result.errors and "эмбеддинги не настроены" in result.errors[0]

    user_id, _project_id, files = await _create_files(
        app, client, owner, ["cli.txt"], project_name="CliEmb"
    )
    await _add_chunks(app, user_id, files["cli.txt"], ["cli0", "cli1", "cli2"])
    fake = _FakeEmbedder()
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)
    settings = _embed_settings(app)
    configured = await embed_documents(app.state.db, settings, limit=2)
    assert configured.chunks_found == 2
    assert configured.embedded == 2
    assert configured.batches == 1
    again = await embed_documents(app.state.db, settings)
    assert again.chunks_found == 1
    assert again.embedded == 1


async def test_embed_documents_cli_run_not_configured_message(
    tmp_path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    database_path = tmp_path / "embed_cli.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_EMBEDDINGS_MODEL", "")
    monkeypatch.setenv("SYNCHRO_EMBEDDINGS_BASE_URL", "")
    monkeypatch.setenv("SYNCHRO_AI_BASE_URL", "")
    get_settings.cache_clear()
    try:
        result = await cli_run(None)
    finally:
        get_settings.cache_clear()
    output = capsys.readouterr().out
    assert "эмбеддинги не настроены" in output
    assert "found=0 embedded=0 failed=0 batches=0" in output
    assert result.embedded == 0


async def _project_context(app, owner: dict, project_id: str, settings: Settings):
    session = app.state.db.session_factory()
    context_session = await session.__aenter__()
    try:
        user = await context_session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(
            user_id=user.id,
            project_id=uuid.UUID(project_id),
            title="Embedding hooks",
            model="test-model",
        )
        context_session.add(conversation)
        await context_session.commit()
        await context_session.refresh(conversation)
        return SkillContext(
            session=context_session,
            user=user,
            conversation=conversation,
            settings=settings,
        )
    except Exception:
        await session.__aexit__(None, None, None)
        raise


async def _file_status(app, file_id: uuid.UUID) -> str | None:
    async with app.state.db.session_factory() as session:
        row = await session.get(WorkspaceFile, file_id)
        return row.extract_status if row is not None else None


async def test_auto_extract_schedules_embeddings_after_reindex(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, project_id, files = await _create_files(
        app, client, owner, ["auto.txt"], project_name="AutoEmb"
    )
    file_id = files["auto.txt"]
    fake = _FakeEmbedder()
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)
    settings = _embed_settings(app)

    await auto_extract(app.state.db, settings, user_id, project_id, file_id)
    await wait_for_scheduled_embeddings()

    assert await _file_status(app, file_id) == "ready"
    chunks = await _chunks_for_file(app, file_id)
    assert chunks
    assert all(chunk.embedding is not None for chunk in chunks)
    assert all(chunk.embedding_model == settings.embeddings_model for chunk in chunks)
    assert all(chunk.embedded_at is not None for chunk in chunks)
    assert fake.calls
    assert any("bytes for auto.txt" in text for call in fake.calls for text in call)


async def test_auto_extract_provider_error_logged_and_does_not_break_extraction(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await create_project(client, owner["headers"], name="AutoErrEmb")
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project_row = await session.get(Project, uuid.UUID(project["id"]))
        assert user is not None and project_row is not None
        row = await create_file(
            session,
            user,
            project_row,
            app.state.settings,
            _BytesStream("СекретныйТекст для извлечения".encode()),
            "secret.txt",
            "text/plain",
            None,
        )
        user_id, project_id, file_id = user.id, project_row.id, row.id
    fake = _FakeEmbedder(fail_on_call=1)
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)
    warnings: list[tuple[str, dict]] = []

    def capture_warning(message, *args, **kwargs):
        warnings.append((str(message), dict(kwargs)))

    monkeypatch.setattr("app.services.doc_embeddings.logger.warning", capture_warning)
    settings = _embed_settings(app)
    await auto_extract(app.state.db, settings, user_id, project_id, file_id)
    await wait_for_scheduled_embeddings()
    assert await _file_status(app, file_id) == "ready"
    chunks = await _chunks_for_file(app, file_id)
    assert chunks and all(chunk.embedding is None for chunk in chunks)
    assert any(name == "doc_embeddings_batch_failed" for name, _extra in warnings)
    logged = str(warnings)
    assert "secret-embedding-key" not in logged
    assert "СекретныйТекст" not in logged


async def test_edit_file_schedules_embeddings_and_reembeds_after_reeindex(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, project_id, files = await _create_files(
        app, client, owner, ["edit.txt"], project_name="EditEmb"
    )
    file_id = files["edit.txt"]
    settings = _embed_settings(app)
    fake = _FakeEmbedder()
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)
    context = await _project_context(app, owner, str(project_id), settings)
    try:
        await edit_file(context, {"path": "edit.txt", "find": "bytes", "replace": "edited"})
        await wait_for_scheduled_embeddings()
        chunks = await _chunks_for_file(app, file_id)
        assert chunks
        assert all(chunk.embedding is not None for chunk in chunks)
        assert all(chunk.embedding_model == settings.embeddings_model for chunk in chunks)
        assert any("edited for edit.txt" in text for call in fake.calls for text in call)

        calls_before = len(fake.calls)
        await edit_file(context, {"path": "edit.txt", "find": "edited", "replace": "updated"})
        await wait_for_scheduled_embeddings()
        new_chunks = await _chunks_for_file(app, file_id)
        assert new_chunks
        assert all(chunk.embedding is not None for chunk in new_chunks)
        assert any("updated for edit.txt" in chunk.text for chunk in new_chunks)
        assert any(
            "updated for edit.txt" in text for call in fake.calls[calls_before:] for text in call
        )
    finally:
        await context.session.close()


async def test_sandbox_export_overwrite_schedules_embeddings(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, project_id, files = await _create_files(
        app, client, owner, ["main.py"], project_name="SandboxEmb"
    )
    file_id = files["main.py"]
    settings = _embed_settings(app)
    fake = _FakeEmbedder()
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)
    context = await _project_context(app, owner, str(project_id), settings)
    workspace = str(context.conversation.id)
    try:
        write_workspace_file(workspace, "main.py", "new content for embedding\n")
        result = await sandbox_export(context, {"path": "main.py", "overwrite": True})
        assert result.payload is not None and result.payload["action"] == "обновлён"
        await wait_for_scheduled_embeddings()
        chunks = await _chunks_for_file(app, file_id)
        assert chunks
        assert all(chunk.embedding is not None for chunk in chunks)
        assert all(chunk.embedding_model == settings.embeddings_model for chunk in chunks)
        assert any("new content" in chunk.text for chunk in chunks)
        assert any("new content" in text for call in fake.calls for text in call)
    finally:
        cleanup_workspace(workspace)
        await context.session.close()


async def test_schedule_file_embedding_disabled_and_enabled(
    app, client, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, _project_id, files = await _create_files(
        app, client, owner, ["sched.txt"], project_name="SchedEmb"
    )
    file_id = files["sched.txt"]
    await _add_chunks(app, user_id, file_id, ["sched text"])
    fake = _FakeEmbedder()
    monkeypatch.setattr("app.services.doc_embeddings.embed_texts", fake)

    disabled = _embed_settings(app, embeddings_model="")
    assert await schedule_file_embedding(app.state.db, disabled, user_id, file_id) is False
    await wait_for_scheduled_embeddings()
    chunks = await _chunks_for_file(app, file_id)
    assert chunks and all(chunk.embedding is None for chunk in chunks)
    assert fake.calls == []

    enabled = _embed_settings(app)
    assert await schedule_file_embedding(app.state.db, enabled, user_id, file_id) is True
    await wait_for_scheduled_embeddings()
    chunks_after = await _chunks_for_file(app, file_id)
    assert chunks_after[0].embedding is not None
    assert chunks_after[0].embedding_model == enabled.embeddings_model
