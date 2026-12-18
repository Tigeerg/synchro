"""RAG step 5.3: background indexing of generated files and document backfill."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation
from app.models.doc_chunk import DocChunk
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.reindex_documents import backfill_documents
from app.services.attachments import get_or_create_attachments_project
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file
from app.services.workspace_extract import (
    schedule_file_extraction,
    wait_for_scheduled_extractions,
)
from app.skills.handlers import (
    SkillContext,
    doc_edit,
    doc_generate,
    sandbox_export,
    spreadsheet_edit,
)
from app.skills.handlers import search_documents as search_documents_skill
from tests.conftest import register_second_user
from tests.test_projects import create_project


async def _projectless_context(app, owner: dict, title: str = "Docs"):
    session = app.state.db.session_factory()
    context_session = await session.__aenter__()
    try:
        user = await context_session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title=title, model="test-model")
        context_session.add(conversation)
        await context_session.flush()
        hidden = await get_or_create_attachments_project(context_session, app.state.settings, user)
        context = SkillContext(
            session=context_session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        return context, hidden, session
    except Exception:
        await session.__aexit__(None, None, None)
        raise


async def _file_id_for_attachment(app, attachment_id: str) -> uuid.UUID:
    async with app.state.db.session_factory() as session:
        attachment = await session.get(ConversationAttachment, uuid.UUID(str(attachment_id)))
        assert attachment is not None
    return attachment.file_id


async def _file_with_chunks(app, file_id: uuid.UUID):
    async with app.state.db.session_factory() as session:
        row = await session.get(WorkspaceFile, file_id)
        chunks = list(
            await session.scalars(
                select(DocChunk).where(DocChunk.file_id == file_id).order_by(DocChunk.chunk_no)
            )
        )
    return row, chunks


async def _search(app, owner: dict, conversation_id: uuid.UUID, arguments: dict):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conversation = await session.get(Conversation, conversation_id)
        assert user is not None and conversation is not None
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        return await search_documents_skill(context, arguments)


async def _create_project_file(
    app,
    client,
    owner: dict,
    project_id: str,
    name: str,
    data: bytes,
    *,
    status: str | None = None,
    extracted: str | None = None,
    anonymized: str | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await session.get(Project, uuid.UUID(project_id))
        assert user is not None and project is not None
        row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(data),
            name,
            "text/plain",
            None,
        )
        if status is not None:
            row.extract_status = status
        if extracted is not None:
            row.extracted_text = extracted
        if anonymized is not None:
            row.anonymized_text = anonymized
        await session.commit()
        return user.id, row.id


async def test_schedule_file_extraction_checks_eligibility_and_runs_in_background(
    app, client, owner, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    project = await create_project(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project_row = await session.get(Project, uuid.UUID(project["id"]))
        assert user is not None and project_row is not None

        pending = await create_file(
            session,
            user,
            project_row,
            app.state.settings,
            _BytesStream("Секретный договор alice@example.com".encode()),
            "pending.txt",
            "text/plain",
            None,
        )
        pending_id = pending.id
        assert pending.extract_status == "pending"

        unsupported = await create_file(
            session,
            user,
            project_row,
            app.state.settings,
            _BytesStream(b"PNG bytes"),
            "image.png",
            "image/png",
            None,
        )
        unsupported_id = unsupported.id
        assert unsupported.extract_status == "unsupported"

        ready = await create_file(
            session,
            user,
            project_row,
            app.state.settings,
            _BytesStream(b"already done"),
            "ready.txt",
            "text/plain",
            None,
        )
        ready_id = ready.id
        ready.extract_status = "ready"
        ready.extracted_text = "already extracted"
        await session.commit()

        # Non-extractable and already-ready files never schedule extraction.
        assert (
            await schedule_file_extraction(
                session,
                app.state.settings,
                user.id,
                project_row.id,
                unsupported_id,
            )
            is False
        )
        assert (
            await schedule_file_extraction(
                session,
                app.state.settings,
                user.id,
                project_row.id,
                ready_id,
            )
            is False
        )
        # Wrong owner/project scope is rejected.
        assert (
            await schedule_file_extraction(
                session,
                app.state.settings,
                uuid.uuid4(),
                project_row.id,
                pending_id,
            )
            is False
        )
        # An unbound source never raises, just returns False.
        assert (
            await schedule_file_extraction(
                object(),
                app.state.settings,
                user.id,
                project_row.id,
                pending_id,
            )
            is False
        )
        # The pending extractable file is scheduled and runs in a background task.
        assert (
            await schedule_file_extraction(
                session,
                app.state.settings,
                user.id,
                project_row.id,
                pending_id,
            )
            is True
        )
        await wait_for_scheduled_extractions()

        row, chunks = await _file_with_chunks(app, pending_id)
        assert row is not None and row.extract_status == "ready"
        assert chunks
        combined = "\n".join(chunk.text for chunk in chunks)
        assert "[EMAIL_1]" in combined and "alice@example.com" not in combined
        _, unsupported_chunks = await _file_with_chunks(app, unsupported_id)
        assert unsupported_chunks == []
        _, ready_chunks = await _file_with_chunks(app, ready_id)
        assert ready_chunks == []

    # Task errors are logged and swallowed instead of leaking out of the task.
    async def broken_auto_extract(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("app.services.workspace_extract.auto_extract", broken_auto_extract)
    async with app.state.db.session_factory() as session:
        row = await session.get(WorkspaceFile, pending_id)
        assert row is not None
        row.extract_status = "pending"
        await session.commit()
        assert (
            await schedule_file_extraction(
                session,
                app.state.settings,
                row.user_id,
                row.project_id,
                row.id,
            )
            is True
        )
    with caplog.at_level("ERROR"):
        await wait_for_scheduled_extractions()
    assert "background_file_extraction_failed" in caplog.text


async def test_doc_generate_docx_and_xlsx_are_extracted_indexed_and_searchable(app, owner) -> None:
    context, _hidden, handle = await _projectless_context(app, owner, "Generated")
    try:
        docx_result = await doc_generate(
            context,
            {
                "format": "docx",
                "title": "Договор",
                "content": "Условие про неустойку и штрафы",
                "filename": "dogovor.docx",
            },
        )
        xlsx_result = await doc_generate(
            context,
            {
                "format": "xlsx",
                "title": "Смета",
                "content": "Статья\tСумма\nАренда\t50000",
                "filename": "smeta.xlsx",
            },
        )
        assert docx_result.payload is not None and xlsx_result.payload is not None
        await wait_for_scheduled_extractions()

        docx_id = await _file_id_for_attachment(app, docx_result.payload["attachment_id"])
        xlsx_id = await _file_id_for_attachment(app, xlsx_result.payload["attachment_id"])
        docx_row, docx_chunks = await _file_with_chunks(app, docx_id)
        xlsx_row, xlsx_chunks = await _file_with_chunks(app, xlsx_id)
        assert docx_row is not None and docx_row.extract_status == "ready"
        assert xlsx_row is not None and xlsx_row.extract_status == "ready"
        assert docx_chunks and xlsx_chunks
        assert "неустойку" in "\n".join(chunk.text for chunk in docx_chunks)
        assert "Аренда" in "\n".join(chunk.text for chunk in xlsx_chunks)

        conv_id = context.conversation.id
        found_docx = await _search(app, owner, conv_id, {"query": "неустойку"})
        assert [item["name"] for item in found_docx.payload["items"]] == ["dogovor.docx"]
        found_xlsx = await _search(app, owner, conv_id, {"query": "Аренда", "scope": "all"})
        assert [item["name"] for item in found_xlsx.payload["items"]] == ["smeta.xlsx"]
    finally:
        await context.session.close()


async def test_doc_edit_and_spreadsheet_edit_results_are_ready_with_chunks(app, owner) -> None:
    context, _hidden, handle = await _projectless_context(app, owner, "Edits")
    try:
        source = await doc_generate(
            context,
            {
                "format": "docx",
                "title": "Исходник",
                "content": "Старый срок действия договора",
                "filename": "source.docx",
            },
        )
        assert source.payload is not None
        await wait_for_scheduled_extractions()

        edited = await doc_edit(
            context,
            {
                "confirm": True,
                "source": "source.docx",
                "filename": "edited.docx",
                "ops": [
                    {
                        "op": "replace_text",
                        "find": "Старый срок",
                        "replace": "Новый срок",
                    }
                ],
            },
        )
        table = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "filename": "plan.xlsx",
                "ops": [
                    {"op": "set_cell", "cell": "A1", "value": "Бюджет"},
                    {"op": "set_cell", "cell": "B1", "value": 1000},
                ],
            },
        )
        assert edited.payload is not None and table.payload is not None
        await wait_for_scheduled_extractions()

        edited_id = await _file_id_for_attachment(app, edited.payload["attachment_id"])
        table_id = await _file_id_for_attachment(app, table.payload["attachment_id"])
        edited_row, edited_chunks = await _file_with_chunks(app, edited_id)
        table_row, table_chunks = await _file_with_chunks(app, table_id)
        assert edited_row is not None and edited_row.extract_status == "ready"
        assert table_row is not None and table_row.extract_status == "ready"
        assert "Новый срок" in "\n".join(chunk.text for chunk in edited_chunks)
        assert "Бюджет" in "\n".join(chunk.text for chunk in table_chunks)

        conv_id = context.conversation.id
        found_edited = await _search(app, owner, conv_id, {"query": "Новый", "scope": "all"})
        assert [item["name"] for item in found_edited.payload["items"]] == ["edited.docx"]
        found_table = await _search(app, owner, conv_id, {"query": "Бюджет", "scope": "all"})
        assert [item["name"] for item in found_table.payload["items"]] == ["plan.xlsx"]
    finally:
        await context.session.close()


async def test_regenerated_file_replaces_old_chunks(app, owner) -> None:
    context, _hidden, _handle = await _projectless_context(app, owner, "Replace")
    try:
        first = await doc_generate(
            context,
            {
                "format": "docx",
                "title": "Отчёт",
                "content": "ПервыйУникальныйТермин",
                "filename": "report.docx",
            },
        )
        assert first.payload is not None
        await wait_for_scheduled_extractions()
        first_id = await _file_id_for_attachment(app, first.payload["attachment_id"])
        first_row, first_chunks = await _file_with_chunks(app, first_id)
        assert first_row is not None and first_chunks

        second = await doc_generate(
            context,
            {
                "format": "docx",
                "title": "Отчёт",
                "content": "ВторойУникальныйТермин",
                "filename": "report.docx",
            },
        )
        assert second.payload is not None
        await wait_for_scheduled_extractions()
        second_id = await _file_id_for_attachment(app, second.payload["attachment_id"])
        assert second_id != first_id

        old_row, old_chunks = await _file_with_chunks(app, first_id)
        assert old_row is None
        assert old_chunks == []
        new_row, new_chunks = await _file_with_chunks(app, second_id)
        assert new_row is not None and new_row.extract_status == "ready"
        combined = "\n".join(chunk.text for chunk in new_chunks)
        assert "ВторойУникальныйТермин" in combined
        assert "ПервыйУникальныйТермин" not in combined

        conv_id = context.conversation.id
        old_search = await _search(
            app, owner, conv_id, {"query": "ПервыйУникальныйТермин", "scope": "all"}
        )
        new_search = await _search(
            app, owner, conv_id, {"query": "ВторойУникальныйТермин", "scope": "all"}
        )
        assert old_search.payload["items"] == []
        assert [item["name"] for item in new_search.payload["items"]] == ["report.docx"]
    finally:
        await context.session.close()


async def test_sandbox_export_indexes_new_and_overwritten_text(app, owner) -> None:
    from app.services.code_sandbox import cleanup_workspace, write_workspace_file

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Export index")
        session.add(project)
        await session.flush()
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
        workspace = str(conversation.id)
        try:
            write_workspace_file(workspace, "notes/first.md", "Первая выгрузка\n")
            created = await sandbox_export(context, {"path": "notes/first.md"})
            assert created.payload is not None and created.payload["action"] == "создан"
            await wait_for_scheduled_extractions()
            row = await session.scalar(
                select(WorkspaceFile).where(
                    WorkspaceFile.project_id == project.id,
                    WorkspaceFile.path == "notes/first.md",
                )
            )
            assert row is not None and row.extract_status == "ready"
            _, chunks = await _file_with_chunks(app, row.id)
            assert "Первая выгрузка" in "\n".join(chunk.text for chunk in chunks)

            write_workspace_file(workspace, "notes/first.md", "Вторая выгрузка\n")
            updated = await sandbox_export(context, {"path": "notes/first.md", "overwrite": True})
            assert updated.payload is not None and updated.payload["action"] == "обновлён"
            _, updated_chunks = await _file_with_chunks(app, row.id)
            combined = "\n".join(chunk.text for chunk in updated_chunks)
            assert "Вторая выгрузка" in combined
            assert "Первая выгрузка" not in combined
        finally:
            cleanup_workspace(workspace)


async def test_backfill_documents_pending_failed_ready_skips_and_idempotency(
    app, client, owner, caplog
) -> None:
    project = await create_project(client, owner["headers"])
    with caplog.at_level("INFO"):
        user_id, pending_id = await _create_project_file(
            app,
            client,
            owner,
            project["id"],
            "pending.txt",
            "Договор со штрафом alice@example.com".encode(),
            status="pending",
        )
        _, failed_id = await _create_project_file(
            app,
            client,
            owner,
            project["id"],
            "failed.txt",
            "Восстановленный текст про пени".encode(),
            status="failed",
        )
        _, ready_id = await _create_project_file(
            app,
            client,
            owner,
            project["id"],
            "ready.txt",
            b"raw bytes",
            status="ready",
            extracted="Готовый текст про поставку",
        )
        _, unsupported_id = await _create_project_file(
            app,
            client,
            owner,
            project["id"],
            "image.png",
            b"PNG",
        )
        _, blocked_id = await _create_project_file(
            app,
            client,
            owner,
            project["id"],
            "blocked.txt",
            b"must be skipped",
            status="unsupported",
        )
        _, binary_pending_id = await _create_project_file(
            app,
            client,
            owner,
            project["id"],
            "archive.bin",
            b"not extractable",
            status="pending",
        )

        result = await backfill_documents(app.state.db, app.state.settings)
    assert result.processed == 3
    assert result.extracted == 2
    assert result.extract_failed == 0
    assert result.reindexed == 3
    assert result.failed == 0
    assert result.skipped == 3
    assert result.chunks >= 3
    assert "reindex_documents_done" in caplog.text

    for file_id, expected_word in (
        (pending_id, "[EMAIL_1]"),
        (failed_id, "пени"),
        (ready_id, "поставку"),
    ):
        row, chunks = await _file_with_chunks(app, file_id)
        assert row is not None and row.extract_status == "ready"
        assert chunks
        combined = "\n".join(chunk.text for chunk in chunks)
        assert expected_word in combined
        assert all(chunk.user_id == user_id for chunk in chunks)
    _, pending_chunks = await _file_with_chunks(app, pending_id)
    assert "alice@example.com" not in "\n".join(chunk.text for chunk in pending_chunks)
    for skipped_id in (unsupported_id, blocked_id, binary_pending_id):
        row, chunks = await _file_with_chunks(app, skipped_id)
        assert row is not None and chunks == []
    async with app.state.db.session_factory() as session:
        blocked = await session.get(WorkspaceFile, blocked_id)
        assert blocked is not None and blocked.extract_status == "unsupported"
        binary = await session.get(WorkspaceFile, binary_pending_id)
        assert binary is not None and binary.extract_status == "pending"

    # Idempotent: a second pass replaces chunks without duplicating them.
    before = {}
    for file_id in (pending_id, failed_id, ready_id):
        _, chunks = await _file_with_chunks(app, file_id)
        before[file_id] = [(chunk.chunk_no, chunk.text) for chunk in chunks]
    second = await backfill_documents(app.state.db, app.state.settings)
    assert second.processed == 3
    assert second.failed == 0
    assert second.chunks == result.chunks
    for file_id, expected in before.items():
        _, chunks = await _file_with_chunks(app, file_id)
        assert [(chunk.chunk_no, chunk.text) for chunk in chunks] == expected

    # The indexed content is searchable through the skill.
    conversation = Conversation(user_id=user_id, title="Search", model="test-model")
    async with app.state.db.session_factory() as session:
        session.add(conversation)
        await session.commit()
        conv_id = conversation.id
    found = await _search(app, owner, conv_id, {"query": "поставку", "scope": "all"})
    assert [item["name"] for item in found.payload["items"]] == ["ready.txt"]


async def test_backfill_documents_limit_and_all_users(app, client, owner) -> None:
    project = await create_project(client, owner["headers"])
    user_id, first_id = await _create_project_file(
        app, client, owner, project["id"], "first.txt", "Первый текст".encode(), status="pending"
    )
    _, second_id = await _create_project_file(
        app, client, owner, project["id"], "second.txt", "Второй текст".encode(), status="pending"
    )

    limited = await backfill_documents(app.state.db, app.state.settings, limit=1)
    assert limited.processed == 1
    rows = {}
    for file_id in (first_id, second_id):
        row, chunks = await _file_with_chunks(app, file_id)
        assert row is not None
        rows[file_id] = (row.extract_status, len(chunks))
    assert sorted(status for status, _ in rows.values()) == ["pending", "ready"]
    assert sum(count > 0 for _, count in rows.values()) == 1
    assert await backfill_documents(app.state.db, app.state.settings, limit=0) == (
        limited.__class__()
    )

    full = await backfill_documents(app.state.db, app.state.settings, limit=10)
    assert full.processed == 2
    for file_id in (first_id, second_id):
        row, chunks = await _file_with_chunks(app, file_id)
        assert row is not None and row.extract_status == "ready" and chunks

    # The pass covers every user and writes chunks under the file owner.
    other = await register_second_user(client)
    other_project = await create_project(client, other["headers"], name="Other")
    other_user_id, other_file_id = await _create_project_file(
        app,
        client,
        other,
        other_project["id"],
        "foreign.txt",
        b"raw",
        status="ready",
        extracted="Чужой секретный термин",
    )
    owner_result = await backfill_documents(app.state.db, app.state.settings)
    assert owner_result.failed == 0
    other_row, other_chunks = await _file_with_chunks(app, other_file_id)
    assert other_row is not None and other_row.extract_status == "ready"
    assert other_chunks
    assert all(chunk.user_id == other_user_id for chunk in other_chunks)
    assert other_user_id != user_id

    async with app.state.db.session_factory() as session:
        owner_row = await session.get(User, user_id)
        other_user = await session.get(User, other_user_id)
        assert owner_row is not None and other_user is not None
        from app.services.doc_search import search_chunks

        assert await search_chunks(session, owner_row, "Чужой секретный термин") == []
        found_other = await search_chunks(session, other_user, "Чужой секретный термин")
    assert found_other and found_other[0]["name"] == "foreign.txt"


async def test_backfill_documents_continues_after_one_file_error(
    app, client, owner, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    project = await create_project(client, owner["headers"])
    _, bad_id = await _create_project_file(
        app, client, owner, project["id"], "bad.txt", b"bad file", status="pending"
    )
    _, good_id = await _create_project_file(
        app,
        client,
        owner,
        project["id"],
        "good.txt",
        b"raw",
        status="ready",
        extracted="Хороший текст для индекса",
    )

    async def flaky_auto_extract(db, settings, user_id, project_id, file_id):
        if file_id == bad_id:
            raise RuntimeError("extraction failed unexpectedly")
        return None

    monkeypatch.setattr("app.reindex_documents.auto_extract", flaky_auto_extract)
    with caplog.at_level("ERROR"):
        result = await backfill_documents(app.state.db, app.state.settings)
    assert result.failed == 1
    assert result.reindexed == 1
    assert "reindex_documents_file_failed" in caplog.text
    bad_row, bad_chunks = await _file_with_chunks(app, bad_id)
    assert bad_row is not None and bad_row.extract_status == "pending"
    assert bad_chunks == []
    good_row, good_chunks = await _file_with_chunks(app, good_id)
    assert good_row is not None and good_chunks
    assert "Хороший текст" in "\n".join(chunk.text for chunk in good_chunks)
