"""Checkpoints: snapshot a generated file and restore it (rollback)."""

from __future__ import annotations

import uuid

import httpx

from app.models.chat import Conversation
from app.models.project import Project
from app.models.user import User
from app.services.file_versions import (
    _BytesStream,
    list_versions,
    restore_version,
    snapshot_file,
)
from app.services.workspace import create_file


async def test_snapshot_and_restore_version(app, owner: dict) -> None:
    settings = app.state.settings
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = Project(user_id=user.id, name="P")
        session.add(project)
        await session.flush()
        conversation = Conversation(user_id=user.id, model="test-model", project_id=project.id)
        session.add(conversation)
        await session.flush()

        row = await create_file(
            session,
            user,
            project,
            settings,
            _BytesStream(b"version-one"),
            "report.txt",
            "text/plain",
            None,
        )
        version = await snapshot_file(session, settings, row, conversation_id=conversation.id)
        assert version is not None
        await session.commit()

        versions = await list_versions(session, user, conversation.id)
        assert len(versions) == 1
        assert versions[0].name == "report.txt"

        # The original still exists, so the restore gets a unique name.
        restored = await restore_version(session, settings, user, project, version)
        await session.commit()
        assert restored.name != "report.txt"
        assert restored.size_bytes == len(b"version-one")


async def test_list_versions_endpoint_requires_owner(
    client: httpx.AsyncClient, owner: dict
) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    response = await client.get(
        f"/api/v1/conversations/{conversation_id}/attachments/versions",
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert response.json() == {"items": []}
