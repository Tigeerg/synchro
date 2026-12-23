from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from sqlalchemy import func, select

from alembic import command
from app.core.config import get_settings
from app.models.chat import Conversation
from app.models.project import Project
from app.models.workspace import WorkspaceFile
from app.services.chat import build_attachments_context
from tests.conftest import register_second_user
from tests.test_projects import create_project, create_project_conversation

BACKEND_DIR = Path(__file__).resolve().parents[1]
USER_ID = "a" * 32

TEXT_BYTES = b"plain text content for an attachment"
FILE_NAME = "note.txt"
READY_TEXT = "Обнаружен секрет в документе"


@pytest.fixture
async def ws(app, tmp_path) -> str:
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


async def upload(
    client: httpx.AsyncClient, headers: dict, project_id: str, name: str = FILE_NAME
) -> dict:
    files = {"file": (name, TEXT_BYTES, "text/plain")}
    response = await client.post(
        f"/api/v1/projects/{project_id}/files", files=files, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def attach(
    client: httpx.AsyncClient, headers: dict, conv_id: str, file_id: str
) -> httpx.Response:
    return await client.post(
        f"/api/v1/conversations/{conv_id}/attachments",
        json={"file_id": file_id},
        headers=headers,
    )


async def _set_extract(app, file_id: str, status: str, text: str | None) -> None:
    from app.services.anonymize import DEFAULT_POLICY, anonymize

    async with app.state.db.session_factory() as session:
        row = await session.get(WorkspaceFile, uuid.UUID(file_id))
        row.extract_status = status
        row.extracted_text = text
        if status == "ready" and text:
            anonymous, redactions = anonymize(text, DEFAULT_POLICY)
            row.anonymized_text = anonymous
            row.anonymized_redactions = redactions
        else:
            row.anonymized_text = None
            row.anonymized_redactions = 0
        row.extract_meta = {}
        # The upload path launches a background file-summary task which can leave
        # a "ready" summary; reset it so these tests exercise the extraction
        # state they explicitly set (the chat context prefers a ready summary).
        row.summary = None
        row.summary_status = "none"
        row.summary_updated_at = None
        await session.commit()


async def _attachment_context(app, conv_id: str) -> str:
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conv_id))
        return await build_attachments_context(session, conversation, app.state.settings)


async def test_attach_list_detach(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    file_row = await upload(client, owner["headers"], project["id"])

    created = await attach(client, owner["headers"], conversation["id"], file_row["id"])
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["file_id"] == file_row["id"]
    assert body["name"] == FILE_NAME
    assert body["path"] == FILE_NAME
    assert body["size_bytes"] == len(TEXT_BYTES)
    # Auto-extraction runs right after upload of a text file, so the file may
    # already be "ready"; the response must still carry a valid extract_status.
    assert body["extract_status"] in {"none", "pending", "ready", "failed"}
    # The attachment exposes the underlying workspace file's content type.
    assert body["mime"] == "text/plain"

    listed = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments", headers=owner["headers"]
    )
    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == body["id"]

    removed = await client.delete(
        f"/api/v1/conversations/{conversation['id']}/attachments/{body['id']}",
        headers=owner["headers"],
    )
    assert removed.status_code == 204
    empty = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments", headers=owner["headers"]
    )
    assert empty.json()["items"] == []


async def test_foreign_chat_is_404(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    other = await register_second_user(client)

    assert (
        await client.get(
            f"/api/v1/conversations/{conversation['id']}/attachments", headers=other["headers"]
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/conversations/{conversation['id']}/attachments",
            json={"file_id": str(uuid.uuid4())},
            headers=other["headers"],
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/conversations/{conversation['id']}/attachments/{uuid.uuid4()}",
            headers=other["headers"],
        )
    ).status_code == 404


async def test_attachment_exposes_uploaded_mime(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    # A png upload surfaces its content type as `mime` on the AttachmentRead.
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    png = b"\x89PNG\r\n\x1a\nfake-png-bytes"
    files = {"file": ("pic.png", png, "image/png")}
    uploaded = await client.post(
        f"/api/v1/projects/{project['id']}/files", files=files, headers=owner["headers"]
    )
    assert uploaded.status_code == 201, uploaded.text
    file_row = uploaded.json()

    created = await attach(client, owner["headers"], conversation["id"], file_row["id"])
    assert created.status_code == 201, created.text
    assert created.json()["mime"] == "image/png"

    listed = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments", headers=owner["headers"]
    )
    assert listed.status_code == 200
    assert listed.json()["items"][0]["mime"] == "image/png"


async def test_file_from_other_project_is_404(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"], name="Project A")
    other_project = await create_project(client, owner["headers"], name="Project B")
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    foreign_file = await upload(client, owner["headers"], other_project["id"])

    response = await attach(client, owner["headers"], conversation["id"], foreign_file["id"])
    assert response.status_code == 404


async def test_foreign_user_file_is_404(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    other = await register_second_user(client)
    other_project = await create_project(client, other["headers"])
    other_file = await upload(client, other["headers"], other_project["id"])

    response = await attach(client, owner["headers"], conversation["id"], other_file["id"])
    assert response.status_code == 404


async def test_foreign_attachment_text_is_404(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    file_row = await upload(client, owner["headers"], project["id"])
    attached = await attach(client, owner["headers"], conversation["id"], file_row["id"])
    assert attached.status_code == 201, attached.text
    attachment_id = attached.json()["id"]

    url = f"/api/v1/conversations/{conversation['id']}/attachments/{attachment_id}/text"
    own = await client.get(url, headers=owner["headers"])
    assert own.status_code == 200, own.text

    other = await register_second_user(client)
    foreign = await client.get(url, headers=other["headers"])
    assert foreign.status_code == 404


async def test_chat_without_project_rejects_foreign_file(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    # A file from a regular project is not hostable by a no-project chat: its
    # attachments live under the hidden system project, so the file is foreign.
    project = await create_project(client, owner["headers"])
    file_row = await upload(client, owner["headers"], project["id"])
    plain = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert plain.status_code == 201

    response = await attach(client, owner["headers"], plain.json()["id"], file_row["id"])
    assert response.status_code == 404


async def test_duplicate_attachment_returns_existing(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    file_row = await upload(client, owner["headers"], project["id"])

    first = await attach(client, owner["headers"], conversation["id"], file_row["id"])
    assert first.status_code == 201
    # Attaching the same free file again returns the same (unbound) attachment.
    second = await attach(client, owner["headers"], conversation["id"], file_row["id"])
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


async def test_extract_status_ready_includes_and_pending_failed_exclude(
    client: httpx.AsyncClient, owner: dict, ws: str, app
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])

    ready_file = await upload(client, owner["headers"], project["id"], "a.txt")
    pending_file = await upload(client, owner["headers"], project["id"], "b.txt")

    await attach(client, owner["headers"], conversation["id"], ready_file["id"])
    await attach(client, owner["headers"], conversation["id"], pending_file["id"])

    await _set_extract(app, ready_file["id"], "ready", READY_TEXT)
    await _set_extract(app, pending_file["id"], "pending", None)

    context = await _attachment_context(app, conversation["id"])
    assert context.startswith("Файлы проекта:")
    assert READY_TEXT in context
    assert f"--- {ready_file['path']} ---" in context
    # Only one block: the pending file has no extracted text.
    assert "b.txt" not in context
    assert context.count("--- ") == 1


async def test_no_attachments_yields_empty_context(
    client: httpx.AsyncClient, owner: dict, ws: str, app
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    assert await _attachment_context(app, conversation["id"]) == ""

    # A chat with only a pending attachment still yields nothing.
    file_row = await upload(client, owner["headers"], project["id"])
    await attach(client, owner["headers"], conversation["id"], file_row["id"])
    # Text auto-extracts to "ready" on upload; force it back to "pending" so the
    # block stays empty in the model context.
    await _set_extract(app, file_row["id"], "pending", None)
    assert await _attachment_context(app, conversation["id"]) == ""


async def test_context_respects_char_limit_and_truncates(
    client: httpx.AsyncClient, owner: dict, ws: str, app
) -> None:
    app.state.settings.attachment_context_chars = 40
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    file_row = await upload(client, owner["headers"], project["id"])
    await attach(client, owner["headers"], conversation["id"], file_row["id"])
    await _set_extract(app, file_row["id"], "ready", "y" * 500)

    context = await _attachment_context(app, conversation["id"])
    assert context.startswith("Файлы проекта:")
    assert context.endswith("…обрезано")


async def test_attach_text_does_not_break_mock_chat(
    client: httpx.AsyncClient, owner: dict, ws: str, app
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    file_row = await upload(client, owner["headers"], project["id"])
    await attach(client, owner["headers"], conversation["id"], file_row["id"])
    await _set_extract(app, file_row["id"], "ready", READY_TEXT)

    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "секрет в документе"},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    from tests.test_chat import parse_sse

    events = parse_sse(response.text)
    names = [name for name, _ in events]
    assert names[-1] == "done"
    assert "error" not in names


async def test_project_mode_create_default_update_and_reject(
    client: httpx.AsyncClient, owner: dict
) -> None:
    default = await create_project(client, owner["headers"])
    assert default["mode"] == "files"

    code = await create_project(client, owner["headers"], mode="code")
    assert code["mode"] == "code"

    updated = await client.patch(
        f"/api/v1/projects/{code['id']}", json={"mode": "rules"}, headers=owner["headers"]
    )
    assert updated.status_code == 200
    assert updated.json()["mode"] == "rules"

    detail = await client.get(f"/api/v1/projects/{code['id']}", headers=owner["headers"])
    assert detail.json()["mode"] == "rules"

    bad_create = await client.post(
        "/api/v1/projects",
        json={"name": "Bad", "preset_key": "personal_assistant", "mode": "sandbox"},
        headers=owner["headers"],
    )
    assert bad_create.status_code == 422

    bad_update = await client.patch(
        f"/api/v1/projects/{code['id']}", json={"mode": "invalid"}, headers=owner["headers"]
    )
    assert bad_update.status_code == 422


async def upload_attachment(
    client: httpx.AsyncClient, headers: dict, conv_id: str, name: str = FILE_NAME
) -> httpx.Response:
    files = {"file": (name, TEXT_BYTES, "text/plain")}
    return await client.post(
        f"/api/v1/conversations/{conv_id}/attachments/upload", files=files, headers=headers
    )


async def _system_project_count(app) -> int:
    async with app.state.db.session_factory() as session:
        return (
            await session.scalar(select(func.count(Project.id)).where(Project.is_system.is_(True)))
            or 0
        )


async def _system_project_id(app) -> uuid.UUID:
    async with app.state.db.session_factory() as session:
        project = await session.scalar(select(Project).where(Project.is_system.is_(True)))
        assert project is not None
        return project.id


async def _new_plain_chat(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_upload_chat_without_project_uses_system_project(
    client: httpx.AsyncClient, owner: dict, ws: str, app
) -> None:
    chat = await _new_plain_chat(client, owner["headers"])

    created = await upload_attachment(client, owner["headers"], chat["id"])
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["name"] == FILE_NAME

    # The file must live under the hidden system project.
    sys_project_id = await _system_project_id(app)
    async with app.state.db.session_factory() as session:
        file_row = await session.get(WorkspaceFile, uuid.UUID(body["file_id"]))
        assert file_row is not None
        assert file_row.project_id == sys_project_id

    # A second upload reuses the same system project, never creating a second one.
    second = await upload_attachment(client, owner["headers"], chat["id"], "second.txt")
    assert second.status_code == 201, second.text
    assert (await _system_project_count(app)) == 1

    # The attachment is listed for the no-project chat.
    listed = await client.get(
        f"/api/v1/conversations/{chat['id']}/attachments", headers=owner["headers"]
    )
    assert listed.status_code == 200
    assert {item["id"] for item in listed.json()["items"]} == {body["id"], second.json()["id"]}


async def test_attach_chat_without_project_system_ok_foreign_404(
    client: httpx.AsyncClient, owner: dict, ws: str, app
) -> None:
    # Seed the system project and obtain its id, then add a file directly to it.
    seed_chat = await _new_plain_chat(client, owner["headers"])
    await upload_attachment(client, owner["headers"], seed_chat["id"])
    sys_project_id = await _system_project_id(app)
    sys_file = await upload(client, owner["headers"], str(sys_project_id), "sys.txt")

    chat = await _new_plain_chat(client, owner["headers"])
    ok = await attach(client, owner["headers"], chat["id"], sys_file["id"])
    assert ok.status_code == 201, ok.text

    # A file from a regular (non-system) project is not allowed in a no-project chat.
    regular = await create_project(client, owner["headers"])
    foreign_file = await upload(client, owner["headers"], regular["id"], "foreign.txt")
    bad = await attach(client, owner["headers"], chat["id"], foreign_file["id"])
    assert bad.status_code == 404


async def test_system_project_hidden_from_projects_list(
    client: httpx.AsyncClient, owner: dict, ws: str, app
) -> None:
    chat = await _new_plain_chat(client, owner["headers"])
    await upload_attachment(client, owner["headers"], chat["id"])
    assert (await _system_project_count(app)) == 1

    projects = await client.get("/api/v1/projects", headers=owner["headers"])
    assert projects.status_code == 200
    items = projects.json()["items"]
    assert all(project["name"] != "Вложения" for project in items)
    assert all(not project["is_system"] for project in items)


async def test_upload_chat_with_project_uses_project(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])

    created = await upload_attachment(client, owner["headers"], conversation["id"])
    assert created.status_code == 201, created.text
    attachment = await attach(
        client, owner["headers"], conversation["id"], created.json()["file_id"]
    )
    assert attachment.status_code == 201  # upload already attached it; returns that row
    assert attachment.json()["id"] == created.json()["id"]

    listed = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments", headers=owner["headers"]
    )
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1


async def test_reupload_same_file_after_detach_reuses_existing(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])

    first = await upload_attachment(client, owner["headers"], conversation["id"])
    assert first.status_code == 201, first.text
    first_body = first.json()

    detached = await client.delete(
        f"/api/v1/conversations/{conversation['id']}/attachments/{first_body['id']}",
        headers=owner["headers"],
    )
    assert detached.status_code == 204

    again = await upload_attachment(client, owner["headers"], conversation["id"])
    assert again.status_code == 201, again.text
    assert again.json()["file_id"] == first_body["file_id"]

    listed = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments", headers=owner["headers"]
    )
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1


async def _stream_meta(client: httpx.AsyncClient, headers: dict, conv_id: str, content: str) -> str:
    from tests.test_chat import parse_sse

    response = await client.post(
        f"/api/v1/conversations/{conv_id}/messages/stream",
        json={"content": content},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    events = parse_sse(response.text)
    names = [name for name, _ in events]
    assert "error" not in names
    assert names[-1] == "done"
    return events[0][1]["user_message_id"]


async def test_attachments_bind_to_first_sent_message(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    first = await upload(client, owner["headers"], project["id"], "a.txt")
    second = await upload(client, owner["headers"], project["id"], "b.txt")
    await attach(client, owner["headers"], conversation["id"], first["id"])
    await attach(client, owner["headers"], conversation["id"], second["id"])

    # Before sending, attachments have no message_id.
    listed = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments", headers=owner["headers"]
    )
    assert listed.json()["items"][0]["message_id"] is None

    user_message_id = await _stream_meta(client, owner["headers"], conversation["id"], "hello")

    listed = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments", headers=owner["headers"]
    )
    items = listed.json()["items"]
    assert len(items) == 2
    assert all(item["message_id"] == user_message_id for item in items)


async def test_second_message_does_not_rebind_attachments(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    file_row = await upload(client, owner["headers"], project["id"])
    await attach(client, owner["headers"], conversation["id"], file_row["id"])

    first_id = await _stream_meta(client, owner["headers"], conversation["id"], "first")
    second_id = await _stream_meta(client, owner["headers"], conversation["id"], "second")

    listed = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments", headers=owner["headers"]
    )
    attachments = listed.json()["items"]
    assert attachments[0]["message_id"] == first_id
    assert attachments[0]["message_id"] != second_id


async def test_attachment_binding_scoped_to_own_chat(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    # Bindings are scoped to the chat: another user's chat attachment must never
    # be touched when this user sends a message in their own chat.
    project = await create_project(client, owner["headers"])
    other = await register_second_user(client)
    other_project = await create_project(client, other["headers"])
    other_conversation = await create_project_conversation(
        client, other["headers"], other_project["id"]
    )
    other_file = await upload(client, other["headers"], other_project["id"], "other.txt")
    await attach(client, other["headers"], other_conversation["id"], other_file["id"])

    file_row = await upload(client, owner["headers"], project["id"], "own.txt")
    own_conversation = await create_project_conversation(client, owner["headers"], project["id"])
    await attach(client, owner["headers"], own_conversation["id"], file_row["id"])

    user_message_id = await _stream_meta(client, owner["headers"], own_conversation["id"], "msg")

    listed = await client.get(
        f"/api/v1/conversations/{own_conversation['id']}/attachments", headers=owner["headers"]
    )
    assert listed.json()["items"][0]["message_id"] == user_message_id


def _alembic_config(database_path: Path) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def test_0020_attachment_message_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "attachment_message.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    project_id = "b" * 32
    conversation_id = "c" * 32
    file_id = "d" * 32
    message_id = "e" * 32
    attachment_id = "f" * 32
    try:
        config = _alembic_config(database_path)
        command.upgrade(config, "0019_project_rules")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "attach@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO projects "
                "(id, user_id, name, preset_key, default_agent_key, agent_keys) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, USER_ID, "P", "personal_assistant", "curator", "[]"),
            )
            connection.execute(
                "INSERT INTO workspace_files "
                "(id, user_id, project_id, name, path, size_bytes, mime, "
                "sha256, storage_key, extract_status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    file_id,
                    USER_ID,
                    project_id,
                    "note.txt",
                    "note.txt",
                    4,
                    "text/plain",
                    "0" * 64,
                    "storage-1",
                    "none",
                    "2026-11-08 00:00:00",
                    "2026-11-08 00:00:00",
                ),
            )
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, project_id, title, model, summary_through_sequence, "
                "pinned, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, USER_ID, project_id, "Chat", "test-model", 0, 0, 0),
            )
            connection.execute(
                "INSERT INTO messages "
                "(id, conversation_id, sequence, role, content, input_tokens, "
                "output_tokens, cost_rub) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (message_id, conversation_id, 1, "user", "hi", 0, 0, 0),
            )
            connection.execute(
                "INSERT INTO conversation_attachments "
                "(id, conversation_id, file_id, user_id, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (attachment_id, conversation_id, file_id, USER_ID, "2026-11-08 00:00:00"),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(conversation_attachments)")
            }
            indexes = {
                row[1] for row in connection.execute("PRAGMA index_list(conversation_attachments)")
            }
            fks = connection.execute("PRAGMA foreign_key_list(conversation_attachments)").fetchall()
            connection.execute(
                "UPDATE conversation_attachments SET message_id = ? WHERE id = ?",
                (message_id, attachment_id),
            )
            connection.commit()
            bound = connection.execute(
                "SELECT message_id FROM conversation_attachments WHERE id = ?",
                (attachment_id,),
            ).fetchone()[0]

        assert "message_id" in columns
        assert "ix_conversation_attachments_message_id" in indexes
        assert any(fk[2] == "messages" and fk[6] == "CASCADE" for fk in fks)
        assert bound == message_id

        command.downgrade(config, "0019_project_rules")

        with sqlite3.connect(database_path) as connection:
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(conversation_attachments)")
            }
            indexes = {
                row[1] for row in connection.execute("PRAGMA index_list(conversation_attachments)")
            }

        assert "message_id" not in columns
        assert "ix_conversation_attachments_message_id" not in indexes
    finally:
        get_settings.cache_clear()


async def test_projectless_chat_files_are_scoped(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    chat_a = (await client.post("/api/v1/conversations", json={}, headers=owner["headers"])).json()
    chat_b = (await client.post("/api/v1/conversations", json={}, headers=owner["headers"])).json()
    created = await upload_attachment(client, owner["headers"], chat_a["id"])
    assert created.status_code == 201, created.text

    files_b = await client.get(
        f"/api/v1/conversations/{chat_b['id']}/attachments/files", headers=owner["headers"]
    )
    assert files_b.status_code == 200
    assert files_b.json()["items"] == []

    files_a = await client.get(
        f"/api/v1/conversations/{chat_a['id']}/attachments/files", headers=owner["headers"]
    )
    assert any(f["id"] == created.json()["file_id"] for f in files_a.json()["items"])


async def test_retry_extract_endpoint_schedules_failed_attachment(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    chat = (await client.post("/api/v1/conversations", json={}, headers=owner["headers"])).json()
    created = await upload_attachment(client, owner["headers"], chat["id"])
    assert created.status_code == 201, created.text
    body = created.json()
    await _set_extract(app, body["file_id"], "failed", None)

    retried = await client.post(
        f"/api/v1/conversations/{chat['id']}/attachments/{body['id']}/retry-extract",
        headers=owner["headers"],
    )
    assert retried.status_code == 200, retried.text
    payload = retried.json()
    assert payload["id"] == body["id"]
    assert payload["name"] == FILE_NAME
    assert payload["extract_status"] in {"pending", "ready", "failed"}

    foreign = await register_second_user(client)
    denied = await client.post(
        f"/api/v1/conversations/{chat['id']}/attachments/{body['id']}/retry-extract",
        headers=foreign["headers"],
    )
    assert denied.status_code == 404
