"""Chat folder UI endpoints: create, move file, delete (1.47.0)."""

from __future__ import annotations

import uuid

from app.models.chat import Conversation
from app.models.user import User
from app.services.attachments import attach_file, get_or_create_attachments_project
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file


async def _projectless(app, owner: dict):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await get_or_create_attachments_project(session, app.state.settings, user)
        conversation = Conversation(user_id=user.id, model="test-model", project_id=None)
        session.add(conversation)
        await session.flush()
        row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(b"data"),
            "a.txt",
            "text/plain",
            f"chat-{conversation.id}",
        )
        await attach_file(session, user, conversation, row.id, app.state.settings)
        await session.commit()
        return str(conversation.id), str(row.id)


async def test_create_move_delete_folder(app, owner, client) -> None:
    conversation_id, file_id = await _projectless(app, owner)
    headers = owner["headers"]

    created = await client.post(
        f"/api/v1/conversations/{conversation_id}/folders",
        json={"folder": "графики"},
        headers=headers,
    )
    assert created.status_code == 201, created.text

    attachments = (
        await client.get(f"/api/v1/conversations/{conversation_id}/attachments", headers=headers)
    ).json()["items"]
    assert any(item["path"] == "графики/.keep" for item in attachments)

    moved = await client.patch(
        f"/api/v1/conversations/{conversation_id}/files/{file_id}",
        json={"folder": "графики"},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["path"] == "графики/a.txt"

    left = await client.delete(
        f"/api/v1/conversations/{conversation_id}/folders?folder=графики", headers=headers
    )
    assert left.status_code == 204

    remaining = (
        await client.get(f"/api/v1/conversations/{conversation_id}/attachments", headers=headers)
    ).json()["items"]
    assert not any(item["path"].startswith("графики/") for item in remaining)


async def test_rename_file_and_folder(app, owner, client) -> None:
    conversation_id, file_id = await _projectless(app, owner)
    headers = owner["headers"]
    # Folder + file inside it, then rename both.
    assert (
        await client.post(
            f"/api/v1/conversations/{conversation_id}/folders",
            json={"folder": "старая"},
            headers=headers,
        )
    ).status_code == 201
    moved = await client.patch(
        f"/api/v1/conversations/{conversation_id}/files/{file_id}",
        json={"folder": "старая"},
        headers=headers,
    )
    assert moved.status_code == 200

    renamed_file = await client.patch(
        f"/api/v1/conversations/{conversation_id}/files/{file_id}",
        json={"name": "b.txt"},
        headers=headers,
    )
    assert renamed_file.status_code == 200, renamed_file.text
    assert renamed_file.json()["path"] == "старая/b.txt"

    renamed_folder = await client.patch(
        f"/api/v1/conversations/{conversation_id}/folders",
        json={"old": "старая", "new": "новая"},
        headers=headers,
    )
    assert renamed_folder.status_code == 204, renamed_folder.text
    items = (
        await client.get(f"/api/v1/conversations/{conversation_id}/attachments", headers=headers)
    ).json()["items"]
    paths = {item["path"] for item in items}
    assert "новая/b.txt" in paths
    assert "новая/.keep" in paths


async def test_move_foreign_file_is_404(app, owner, client) -> None:
    from tests.conftest import register_second_user

    second = await register_second_user(client)
    conversation_id, file_id = await _projectless(app, owner)
    response = await client.patch(
        f"/api/v1/conversations/{conversation_id}/files/{file_id}",
        json={"folder": "x"},
        headers=second["headers"],
    )
    assert response.status_code == 404


async def test_folder_rejects_escape(app, owner, client) -> None:
    conversation_id, _ = await _projectless(app, owner)
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/folders",
        json={"folder": "../evil"},
        headers=owner["headers"],
    )
    assert response.status_code in (400, 422)
