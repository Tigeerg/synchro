"""Iterative spreadsheet edits as file versions (Step 3.5.1 T4, 1.98.0)."""

from __future__ import annotations

import hashlib
import uuid
from contextlib import asynccontextmanager
from io import BytesIO

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select

from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation, Message, MessageRole
from app.models.doc_chunk import DocChunk
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.attachments import get_or_create_attachments_project
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file, list_files, resolve_file_path
from app.services.workspace_extract import wait_for_scheduled_extractions
from app.skills.handlers import (
    SkillContext,
    SkillError,
    search_documents,
    spreadsheet_edit,
    spreadsheet_read,
)
from app.skills.handlers import (
    list_files as list_files_skill,
)
from tests.test_projects import create_project, create_project_conversation

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _workbook_bytes(marker: str = "Исходник") -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Данные"
    sheet["A1"] = marker
    sheet["B1"] = 10
    sheet["B2"] = 20
    sheet["C1"] = "=SUM(B1:B2)"
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _cell_ops(cell: str, value) -> dict:
    return {"op": "set_cell", "cell": cell, "value": value}


@asynccontextmanager
async def _projectless_context(app, owner, title: str = "Tables"):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title=title, model="test-model")
        session.add(conversation)
        await session.flush()
        hidden = await get_or_create_attachments_project(session, app.state.settings, user)
        await session.commit()
        await session.refresh(conversation)
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        yield context, hidden


@asynccontextmanager
async def _project_context(app, client, owner, title: str = "Tables"):
    project = await create_project(client, owner["headers"])
    conversation_data = await create_project_conversation(client, owner["headers"], project["id"])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project_row = await session.get(Project, uuid.UUID(project["id"]))
        conversation = await session.get(Conversation, uuid.UUID(conversation_data["id"]))
        assert user is not None and project_row is not None and conversation is not None
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        yield context, project_row


async def _store_xlsx(context: SkillContext, project: Project, name: str, data: bytes):
    return await create_file(
        context.session,
        context.user,
        project,
        context.settings,
        _BytesStream(data),
        name,
        XLSX_MIME,
        f"chat-{context.conversation.id}" if context.conversation.project_id is None else None,
    )


async def _file_id_for_attachment(app, attachment_id: str) -> uuid.UUID:
    async with app.state.db.session_factory() as session:
        attachment = await session.get(ConversationAttachment, uuid.UUID(str(attachment_id)))
        assert attachment is not None
        return attachment.file_id


async def _workbook_snapshot(app, file_id: uuid.UUID) -> tuple[str, bytes]:
    async with app.state.db.session_factory() as session:
        row = await session.get(WorkspaceFile, file_id)
        assert row is not None
        return row.sha256, resolve_file_path(app.state.settings, row).read_bytes()


async def _group_rows(app, project_id: uuid.UUID, file_group_id: uuid.UUID):
    async with app.state.db.session_factory() as session:
        return list(
            await session.scalars(
                select(WorkspaceFile)
                .where(
                    WorkspaceFile.project_id == project_id,
                    WorkspaceFile.file_group_id == file_group_id,
                )
                .order_by(WorkspaceFile.version)
            )
        )


async def _project_rows_count(app, project_id: uuid.UUID) -> int:
    async with app.state.db.session_factory() as session:
        return (
            await session.scalar(
                select(func.count(WorkspaceFile.id)).where(WorkspaceFile.project_id == project_id)
            )
        ) or 0


async def _attachments_count(app, conversation_id: uuid.UUID) -> int:
    async with app.state.db.session_factory() as session:
        return (
            await session.scalar(
                select(func.count(ConversationAttachment.id)).where(
                    ConversationAttachment.conversation_id == conversation_id
                )
            )
        ) or 0


async def _file_with_chunks(app, file_id: uuid.UUID):
    async with app.state.db.session_factory() as session:
        row = await session.get(WorkspaceFile, file_id)
        chunks = list(
            await session.scalars(
                select(DocChunk).where(DocChunk.file_id == file_id).order_by(DocChunk.chunk_no)
            )
        )
        return row, chunks


async def test_edit_existing_xlsx_creates_versions_v1_v2_v3(app, client, owner) -> None:
    async with _projectless_context(app, owner, "Versions") as (context, hidden):
        conversation_id = context.conversation.id

        first = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "filename": "plan.xlsx",
                "ops": [
                    _cell_ops("A1", "Статья"),
                    _cell_ops("B1", "Сумма"),
                    _cell_ops("A2", "Аренда"),
                    _cell_ops("B2", 100),
                ],
            },
        )
        p1 = first.payload
        assert p1 is not None
        assert p1["version"] == 1
        assert p1["replaces_id"] is None
        assert p1["source"] is None
        assert p1["source_version_id"] is None
        assert p1["file_group_id"] is not None
        assert "v1" in first.summary

        v1_id = await _file_id_for_attachment(app, p1["attachment_id"])
        v1_sha, v1_bytes = await _workbook_snapshot(app, v1_id)
        assert v1_sha == hashlib.sha256(v1_bytes).hexdigest()

        async with app.state.db.session_factory() as session:
            v1_row = await session.get(WorkspaceFile, v1_id)
            assert v1_row is not None
            group_id = v1_row.file_group_id
            assert p1["file_group_id"] == str(group_id)
            message = Message(
                conversation_id=conversation_id,
                sequence=1,
                role=MessageRole.assistant,
                content="v1",
            )
            session.add(message)
            await session.flush()
            old_attachment = await session.get(
                ConversationAttachment, uuid.UUID(p1["attachment_id"])
            )
            assert old_attachment is not None
            old_attachment.message_id = message.id
            await session.commit()
            message_id = message.id

        # Editing without filename creates the next version of the same file.
        second = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "source": "plan.xlsx",
                "ops": [
                    {"op": "set_cell", "cell": "B3", "value": 250},
                    {"op": "set_formula", "cell": "C3", "formula": "=SUM(B2:B3)"},
                ],
            },
        )
        p2 = second.payload
        assert p2 is not None
        assert p2["version"] == 2
        assert p2["file_group_id"] == str(group_id)
        assert p2["replaces_id"] == str(v1_id)
        assert p2["source_version_id"] == str(v1_id)
        assert p2["filename"] == "plan.xlsx"
        assert p2["source"] == "plan.xlsx"
        assert p2["attachment_id"] != p1["attachment_id"]
        assert "v2" in second.summary

        v2_id = await _file_id_for_attachment(app, p2["attachment_id"])
        v2_sha, v2_bytes = await _workbook_snapshot(app, v2_id)
        assert v2_id != v1_id
        assert v2_sha != v1_sha
        assert v2_bytes != v1_bytes
        async with app.state.db.session_factory() as session:
            v2_row = await session.get(WorkspaceFile, v2_id)
            assert v2_row is not None
            assert v2_row.version == 2
            assert v2_row.file_group_id == group_id
            assert v2_row.replaces_id == v1_id
            assert v2_row.path == "chat-" + str(conversation_id) + "/plan.xlsx"
            assert v2_row.name == "plan.xlsx"

        # Reading by name resolves the current version and sees the edit.
        read_v2 = await spreadsheet_read(context, {"file": "plan.xlsx"})
        assert read_v2.payload is not None
        assert read_v2.payload["sha256"] == v2_sha
        cells = {cell["address"]: cell for cell in read_v2.payload["cells"]}
        assert cells["C3"]["formula"] == "=SUM(B2:B3)"
        assert cells["C3"]["computed_value"] == 350

        # Old row, bytes, attachment and message binding stay untouched.
        assert await _workbook_snapshot(app, v1_id) == (v1_sha, v1_bytes)
        async with app.state.db.session_factory() as session:
            old_attachment = await session.get(
                ConversationAttachment, uuid.UUID(p1["attachment_id"])
            )
            assert old_attachment is not None
            assert old_attachment.file_id == v1_id
            assert old_attachment.message_id == message_id
        old_download = await client.get(
            f"/api/v1/conversations/{conversation_id}/attachments/{p1['attachment_id']}/download",
            headers=owner["headers"],
        )
        assert old_download.status_code == 200, old_download.text
        assert old_download.content == v1_bytes

        # Explicit filename equal to the source name also creates a version.
        third = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "source": "plan.xlsx",
                "filename": "plan.xlsx",
                "ops": [_cell_ops("A1", "Итог")],
            },
        )
        p3 = third.payload
        assert p3 is not None
        assert p3["version"] == 3
        assert p3["file_group_id"] == str(group_id)
        assert p3["replaces_id"] == str(v2_id)
        assert p3["source_version_id"] == str(v2_id)
        assert "v3" in third.summary
        v3_id = await _file_id_for_attachment(app, p3["attachment_id"])
        assert await _workbook_snapshot(app, v2_id) == (v2_sha, v2_bytes)
        read_v3 = await spreadsheet_read(context, {"file": "plan.xlsx"})
        assert read_v3.payload is not None
        assert read_v3.payload["sha256"] == (await _workbook_snapshot(app, v3_id))[0]
        cells_v3 = {cell["address"]: cell for cell in read_v3.payload["cells"]}
        assert cells_v3["A1"]["value"] == "Итог"

        # Versions history and old downloads are available by any group id.
        versions = await client.get(
            f"/api/v1/projects/{hidden.id}/files/{v1_id}/versions",
            headers=owner["headers"],
        )
        assert versions.status_code == 200, versions.text
        body = versions.json()
        assert body["total"] == 3
        assert [item["version"] for item in body["items"]] == [3, 2, 1]
        assert [item["id"] for item in body["items"]] == [
            str(v3_id),
            str(v2_id),
            str(v1_id),
        ]
        assert [item["is_current"] for item in body["items"]] == [True, False, False]
        old_project_download = await client.get(
            f"/api/v1/projects/{hidden.id}/files/{v1_id}", headers=owner["headers"]
        )
        assert old_project_download.status_code == 200, old_project_download.text
        assert old_project_download.content == v1_bytes

        group_rows = await _group_rows(app, hidden.id, group_id)
        assert [row.version for row in group_rows] == [1, 2, 3]
        assert group_rows[0].sha256 == v1_sha
        assert group_rows[1].sha256 == v2_sha
        assert group_rows[0].replaces_id is None
        assert group_rows[1].replaces_id == group_rows[0].id
        assert group_rows[2].replaces_id == group_rows[1].id
        # Current list has one logical file, quota accounts for all versions.
        listing = await list_files(context.session, context.user, context.settings, hidden.id)
        assert listing.total == 1
        assert listing.items[0].id == v3_id
        assert listing.items[0].version == 3
        assert listing.used_bytes == sum(row.size_bytes for row in group_rows)
        await wait_for_scheduled_extractions()


async def test_edit_no_source_and_save_as_create_new_v1_files(app, client, owner) -> None:
    async with _project_context(app, client, owner, "SaveAs") as (context, project):
        created = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "filename": "report.xlsx",
                "ops": [_cell_ops("A1", "Исходник")],
            },
        )
        p1 = created.payload
        assert p1 is not None
        assert p1["version"] == 1
        assert p1["replaces_id"] is None
        assert p1["source"] is None
        assert p1["source_version_id"] is None
        assert "v1" in created.summary
        source_id = await _file_id_for_attachment(app, p1["attachment_id"])
        source_sha, source_bytes = await _workbook_snapshot(app, source_id)

        # A different filename is "save as": a new v1 file in its own group.
        saved = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "source": "report.xlsx",
                "filename": "copy.xlsx",
                "ops": [_cell_ops("A1", "Копия"), _cell_ops("B2", 42)],
            },
        )
        p2 = saved.payload
        assert p2 is not None
        assert p2["version"] == 1
        assert p2["replaces_id"] is None
        assert p2["source"] == "report.xlsx"
        assert p2["source_version_id"] == str(source_id)
        assert p2["filename"] == "copy.xlsx"
        assert p2["file_group_id"] is not None
        assert p2["file_group_id"] != p1["file_group_id"]
        assert "v1" in saved.summary
        copy_id = await _file_id_for_attachment(app, p2["attachment_id"])
        assert copy_id != source_id
        copy_sha, copy_bytes = await _workbook_snapshot(app, copy_id)
        assert copy_sha != source_sha and copy_bytes != source_bytes

        async with app.state.db.session_factory() as session:
            source_row = await session.get(WorkspaceFile, source_id)
            copy_row = await session.get(WorkspaceFile, copy_id)
            assert source_row is not None and copy_row is not None
            assert copy_row.version == 1
            assert copy_row.file_group_id == copy_row.id
            assert copy_row.replaces_id is None
            assert copy_row.file_group_id != source_row.file_group_id
            assert source_row.version == 1
            assert source_row.name == "report.xlsx"
            assert copy_row.name == "copy.xlsx"

        # Both files are readable independently; the source was not modified.
        read_source = await spreadsheet_read(context, {"file": "report.xlsx"})
        read_copy = await spreadsheet_read(context, {"file": "copy.xlsx"})
        assert read_source.payload is not None and read_copy.payload is not None
        assert read_source.payload["sha256"] == source_sha
        assert read_copy.payload["sha256"] == copy_sha
        source_cells = {cell["address"]: cell for cell in read_source.payload["cells"]}
        copy_cells = {cell["address"]: cell for cell in read_copy.payload["cells"]}
        assert source_cells["A1"]["value"] == "Исходник"
        assert copy_cells["A1"]["value"] == "Копия"
        assert copy_cells["B2"]["value"] == 42
        assert await _workbook_snapshot(app, source_id) == (source_sha, source_bytes)

        listing = await list_files(context.session, context.user, context.settings, project.id)
        assert listing.total == 2
        assert {item.name for item in listing.items} == {"report.xlsx", "copy.xlsx"}
        assert all(item.version == 1 for item in listing.items)
        await wait_for_scheduled_extractions()


async def test_version_edit_limits_fail_without_new_rows(app, owner) -> None:
    async with _projectless_context(app, owner, "Limits") as (context, hidden):
        conversation_id = context.conversation.id
        source = await _store_xlsx(context, hidden, "plan.xlsx", _workbook_bytes())
        source_sha = hashlib.sha256(
            resolve_file_path(context.settings, source).read_bytes()
        ).hexdigest()
        rows_before = await _project_rows_count(app, hidden.id)
        attachments_before = await _attachments_count(app, conversation_id)

        original_file_limit = context.settings.workspace_max_file_bytes
        original_project_limit = context.settings.workspace_max_project_bytes
        original_files_limit = context.settings.workspace_max_files_per_project

        # Per-file size limit: no version row, no attachment.
        context.settings.workspace_max_file_bytes = 10
        with pytest.raises(SkillError, match="limit"):
            await spreadsheet_edit(
                context,
                {
                    "confirm": True,
                    "source": "plan.xlsx",
                    "ops": [_cell_ops("A1", "СлишкомБольшой")],
                },
            )
        assert await _project_rows_count(app, hidden.id) == rows_before
        assert await _attachments_count(app, conversation_id) == attachments_before
        context.settings.workspace_max_file_bytes = original_file_limit

        # Project size limit includes existing versions and blocks before a row.
        used = source.size_bytes
        context.settings.workspace_max_project_bytes = used + 1
        with pytest.raises(SkillError, match="limit"):
            await spreadsheet_edit(
                context,
                {
                    "confirm": True,
                    "source": "plan.xlsx",
                    "ops": [_cell_ops("A1", "НеВлезает")],
                },
            )
        assert await _project_rows_count(app, hidden.id) == rows_before
        assert await _attachments_count(app, conversation_id) == attachments_before
        context.settings.workspace_max_project_bytes = original_project_limit

        # The file count limit counts current logical files, so a version edit
        # is allowed while it is at the limit.
        context.settings.workspace_max_files_per_project = 1
        edited = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "source": "plan.xlsx",
                "ops": [_cell_ops("A1", "Версия2")],
            },
        )
        assert edited.payload is not None
        assert edited.payload["version"] == 2
        group_rows = await _group_rows(app, hidden.id, source.file_group_id)
        assert [row.version for row in group_rows] == [1, 2]
        assert group_rows[0].sha256 == source_sha
        assert group_rows[0].version == 1

        # Save-as would add a second logical file and is blocked by max_files.
        with pytest.raises(SkillError, match="file limit"):
            await spreadsheet_edit(
                context,
                {
                    "confirm": True,
                    "source": "plan.xlsx",
                    "filename": "copy.xlsx",
                    "ops": [_cell_ops("A1", "Копия")],
                },
            )
        assert await _project_rows_count(app, hidden.id) == rows_before + 1
        context.settings.workspace_max_files_per_project = original_files_limit

        # Quota bytes across all versions: the next version does not fit.
        total_used = sum(row.size_bytes for row in group_rows)
        context.settings.workspace_max_project_bytes = total_used + 1
        with pytest.raises(SkillError, match="limit"):
            await spreadsheet_edit(
                context,
                {
                    "confirm": True,
                    "source": "plan.xlsx",
                    "ops": [_cell_ops("A1", "Версия3")],
                },
            )
        assert await _project_rows_count(app, hidden.id) == rows_before + 1
        assert await _attachments_count(app, conversation_id) == attachments_before + 1
        versions = await _group_rows(app, hidden.id, source.file_group_id)
        assert [row.version for row in versions] == [1, 2]
        source_after_sha, _ = await _workbook_snapshot(app, source.id)
        assert source_after_sha == source_sha


async def test_missing_and_foreign_source_in_project_and_projectless_chats(
    app, client, owner
) -> None:
    workbook = _workbook_bytes()

    # Projectless chat: a file in another chat is not visible here.
    async with _projectless_context(app, owner, "Here") as (context, hidden):
        other_chat = Conversation(user_id=context.user.id, title="Other", model="test-model")
        context.session.add(other_chat)
        await context.session.flush()
        foreign = await create_file(
            context.session,
            context.user,
            hidden,
            context.settings,
            _BytesStream(workbook),
            "foreign.xlsx",
            XLSX_MIME,
            f"chat-{other_chat.id}",
        )
        rows_before = await _project_rows_count(app, hidden.id)
        for target in ("foreign.xlsx", "missing.xlsx"):
            with pytest.raises(SkillError, match="исходный файл не найден"):
                await spreadsheet_edit(
                    context,
                    {
                        "confirm": True,
                        "source": target,
                        "ops": [_cell_ops("A1", "Правка")],
                    },
                )
        assert await _project_rows_count(app, hidden.id) == rows_before
        foreign_rows = await _group_rows(app, hidden.id, foreign.file_group_id)
        assert [(row.id, row.version) for row in foreign_rows] == [(foreign.id, 1)]
        assert await _attachments_count(app, context.conversation.id) == 0

    # Project chat: a file from another project is not visible here either.
    project = await create_project(client, owner["headers"])
    conversation_data = await create_project_conversation(client, owner["headers"], project["id"])
    other_project = await create_project(client, owner["headers"], name="Other project")
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conversation = await session.get(Conversation, uuid.UUID(conversation_data["id"]))
        project_row = await session.get(Project, uuid.UUID(other_project["id"]))
        assert user is not None and conversation is not None and project_row is not None
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        foreign = await create_file(
            session,
            user,
            project_row,
            app.state.settings,
            _BytesStream(workbook),
            "foreign.xlsx",
            XLSX_MIME,
            None,
        )
        rows_before = await _project_rows_count(app, project_row.id)
        for target in ("foreign.xlsx", "missing.xlsx"):
            with pytest.raises(SkillError, match="исходный файл не найден"):
                await spreadsheet_edit(
                    context,
                    {
                        "confirm": True,
                        "source": target,
                        "ops": [_cell_ops("A1", "Правка")],
                    },
                )
        assert await _project_rows_count(app, project_row.id) == rows_before
        foreign_rows = await _group_rows(app, project_row.id, foreign.file_group_id)
        assert [(row.id, row.version) for row in foreign_rows] == [(foreign.id, 1)]
        assert await _attachments_count(app, conversation.id) == 0


async def test_version_edit_reindexes_and_search_lists_see_current_only(app, owner) -> None:
    async with _projectless_context(app, owner, "Index") as (context, _hidden):
        first = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "filename": "ledger.xlsx",
                "ops": [_cell_ops("A1", "СтарыйУникальныйТермин")],
            },
        )
        p1 = first.payload
        assert p1 is not None
        await wait_for_scheduled_extractions()
        v1_id = await _file_id_for_attachment(app, p1["attachment_id"])
        v1_row, v1_chunks = await _file_with_chunks(app, v1_id)
        assert v1_row is not None and v1_row.extract_status == "ready"
        assert "СтарыйУникальныйТермин" in "\n".join(chunk.text for chunk in v1_chunks)

        initial_search = await search_documents(
            context, {"query": "СтарыйУникальныйТермин", "scope": "all"}
        )
        assert initial_search.payload is not None
        assert [item["name"] for item in initial_search.payload["items"]] == ["ledger.xlsx"]

        second = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "source": "ledger.xlsx",
                "ops": [
                    _cell_ops("A1", "НовыйУникальныйТермин"),
                    _cell_ops("B1", 99),
                ],
            },
        )
        p2 = second.payload
        assert p2 is not None and p2["version"] == 2
        await wait_for_scheduled_extractions()
        v2_id = await _file_id_for_attachment(app, p2["attachment_id"])
        v2_row, v2_chunks = await _file_with_chunks(app, v2_id)
        assert v2_row is not None and v2_row.extract_status == "ready"
        assert "НовыйУникальныйТермин" in "\n".join(chunk.text for chunk in v2_chunks)
        # Old chunks still exist on the old version row...
        old_row, old_chunks = await _file_with_chunks(app, v1_id)
        assert old_row is not None
        assert "СтарыйУникальныйТермин" in "\n".join(chunk.text for chunk in old_chunks)

        # ...but search sees only the current version in every scope/filter.
        for scope in ("all", "current"):
            old_search = await search_documents(
                context, {"query": "СтарыйУникальныйТермин", "scope": scope}
            )
            assert old_search.payload is not None
            assert old_search.payload["items"] == []
            new_search = await search_documents(
                context, {"query": "НовыйУникальныйТермин", "scope": scope}
            )
            assert new_search.payload is not None
            assert [item["name"] for item in new_search.payload["items"]] == ["ledger.xlsx"]
        filtered = await search_documents(
            context,
            {"query": "НовыйУникальныйТермин", "file": "ledger.xlsx", "scope": "all"},
        )
        assert filtered.payload is not None
        assert [item["name"] for item in filtered.payload["items"]] == ["ledger.xlsx"]

        # Chat file listing has one logical file at its current version.
        listed = await list_files_skill(context, {})
        assert listed.payload is not None
        assert len(listed.payload["items"]) == 1
        assert listed.payload["items"][0]["name"] == "ledger.xlsx"
        assert listed.payload["items"][0]["sha256"] == v2_row.sha256


async def test_two_edits_in_one_turn_keep_only_latest_unbound_attachment(
    app, client, owner
) -> None:
    async with _projectless_context(app, owner, "Dedup") as (context, hidden):
        conversation_id = context.conversation.id
        first = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "filename": "budget.xlsx",
                "ops": [
                    _cell_ops("A1", "Статья"),
                    _cell_ops("B1", "План"),
                    {"op": "rename_sheet", "sheet": "Sheet", "name": "Бюджет"},
                ],
            },
        )
        assert first.payload is not None
        assert await _attachments_count(app, conversation_id) == 1

        second = await spreadsheet_edit(
            context,
            {
                "confirm": True,
                "source": "budget.xlsx",
                "ops": [{"op": "set_style", "sheet": "Бюджет", "range": "A1:B1", "bold": True}],
            },
        )
        assert second.payload is not None and second.payload["version"] == 2
        # The stale unbound v1 chip is superseded: the user sees one file.
        assert await _attachments_count(app, conversation_id) == 1
        file_id = await _file_id_for_attachment(app, second.payload["attachment_id"])
        async with app.state.db.session_factory() as session:
            row = await session.get(WorkspaceFile, file_id)
            assert row is not None and row.version == 2
