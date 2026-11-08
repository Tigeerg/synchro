from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import func, select

from app.models.chat import Conversation
from app.models.project import Project
from app.models.workspace import WorkspaceFile
from app.services.chat import build_attachments_context
from tests.conftest import register_second_user
from tests.test_projects import create_project, create_project_conversation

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
    async with app.state.db.session_factory() as session:
        row = await session.get(WorkspaceFile, uuid.UUID(file_id))
        row.extract_status = status
        row.extracted_text = text
        row.extract_meta = {}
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


async def test_duplicate_attachment_is_409(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    file_row = await upload(client, owner["headers"], project["id"])

    assert (
        await attach(client, owner["headers"], conversation["id"], file_row["id"])
    ).status_code == 201
    assert (
        await attach(client, owner["headers"], conversation["id"], file_row["id"])
    ).status_code == 409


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
    assert attachment.status_code == 409  # already attached by the upload endpoint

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
