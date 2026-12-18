"""Project file versions, dedupe, suffix and explicit replace (7.6a)."""

from __future__ import annotations

import hashlib
import sqlite3
import uuid
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from sqlalchemy import func, select

from alembic import command
from app.core.config import get_settings
from app.models.attachment import ConversationAttachment
from app.models.doc_chunk import DocChunk
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.doc_search import search_chunks
from tests.conftest import register_second_user
from tests.test_projects import create_project, create_project_conversation

BACKEND_DIR = Path(__file__).resolve().parents[1]
USER_ID = "a" * 32
PROJECT_ID = "b" * 32
FILE_ID = "c" * 32


@pytest.fixture
async def ws(app, tmp_path) -> str:
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


def _file_payload(name: str, data: bytes, mime: str = "application/octet-stream"):
    return {"file": (name, data, mime)}


async def _upload(
    client: httpx.AsyncClient,
    headers: dict,
    project_id: str,
    name: str = "report.bin",
    data: bytes = b"first",
    folder: str | None = None,
) -> httpx.Response:
    form = {"path": folder} if folder is not None else {}
    return await client.post(
        f"/api/v1/projects/{project_id}/files",
        files=_file_payload(name, data),
        data=form,
        headers=headers,
    )


async def _replace(
    client: httpx.AsyncClient,
    headers: dict,
    project_id: str,
    file_id: str,
    data: bytes,
    name: str = "ignored-name.bin",
) -> httpx.Response:
    return await client.post(
        f"/api/v1/projects/{project_id}/files/{file_id}/replace",
        files=_file_payload(name, data),
        headers=headers,
    )


async def _versions(
    client: httpx.AsyncClient, headers: dict, project_id: str, file_id: str
) -> httpx.Response:
    return await client.get(
        f"/api/v1/projects/{project_id}/files/{file_id}/versions", headers=headers
    )


async def _files(client: httpx.AsyncClient, headers: dict, project_id: str) -> dict:
    response = await client.get(f"/api/v1/projects/{project_id}/files", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


# --- creation, dedupe, suffix ------------------------------------------------


async def test_upload_creates_v1_group_and_lists_versions(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    response = await _upload(client, owner["headers"], project["id"], "report.bin", b"payload")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["version"] == 1
    assert body["file_group_id"] == body["id"]
    assert body["replaces_id"] is None

    versions = await _versions(client, owner["headers"], project["id"], body["id"])
    assert versions.status_code == 200, versions.text
    payload = versions.json()
    assert payload["total"] == 1
    item = payload["items"][0]
    assert item["id"] == body["id"]
    assert item["version"] == 1
    assert item["size_bytes"] == len(b"payload")
    assert item["sha256"] == hashlib.sha256(b"payload").hexdigest()
    assert item["mime"] == "application/octet-stream"
    assert item["is_current"] is True


async def test_same_hash_reuses_existing_and_does_not_spend_quota(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    first = await _upload(client, owner["headers"], project["id"], "report.pdf", b"same")
    assert first.status_code == 201
    first_body = first.json()

    second = await _upload(client, owner["headers"], project["id"], "report.pdf", b"same")
    assert second.status_code == 201, second.text
    assert second.json()["id"] == first_body["id"]

    listing = await _files(client, owner["headers"], project["id"])
    assert listing["total"] == 1
    assert listing["used_bytes"] == len(b"same")
    versions = await _versions(client, owner["headers"], project["id"], first_body["id"])
    assert versions.json()["total"] == 1


async def test_occupied_name_different_hash_gets_suffix_and_reuses_suffix_dedupe(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    first = (await _upload(client, owner["headers"], project["id"], "report.bin", b"one")).json()
    second_resp = await _upload(client, owner["headers"], project["id"], "report.bin", b"two")
    assert second_resp.status_code == 201, second_resp.text
    second = second_resp.json()
    assert second["id"] != first["id"]
    assert second["path"] == "report (2).bin"
    assert second["name"] == "report (2).bin"
    assert second["version"] == 1
    assert second["file_group_id"] == second["id"]

    third_resp = await _upload(client, owner["headers"], project["id"], "report.bin", b"three")
    assert third_resp.status_code == 201, third_resp.text
    assert third_resp.json()["path"] == "report (3).bin"

    # Re-uploading the content of an already-suffixed current file finds it.
    repeat = await _upload(client, owner["headers"], project["id"], "report.bin", b"two")
    assert repeat.status_code == 201
    assert repeat.json()["id"] == second["id"]

    listing = await _files(client, owner["headers"], project["id"])
    assert listing["total"] == 3
    assert {item["path"] for item in listing["items"]} == {
        "report.bin",
        "report (2).bin",
        "report (3).bin",
    }
    assert listing["used_bytes"] == len(b"one") + len(b"two") + len(b"three")
    download = await client.get(
        f"/api/v1/projects/{project['id']}/files/{second['id']}", headers=owner["headers"]
    )
    assert download.content == b"two"


async def test_suffix_keeps_extension_and_ignores_folders(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    first = await _upload(
        client, owner["headers"], project["id"], "archive.tar.bin", b"a", folder="docs"
    )
    assert first.status_code == 201
    second = await _upload(
        client, owner["headers"], project["id"], "archive.tar.bin", b"b", folder="docs"
    )
    assert second.status_code == 201
    assert second.json()["path"] == "docs/archive.tar (2).bin"

    # A folder in the way of a would-be suffix is skipped rather than 409'd.
    folder = await client.post(
        f"/api/v1/projects/{project['id']}/folders",
        json={"folder": "docs/archive.tar (3).bin"},
        headers=owner["headers"],
    )
    assert folder.status_code == 201, folder.text
    third = await _upload(
        client, owner["headers"], project["id"], "archive.tar.bin", b"c", folder="docs"
    )
    assert third.status_code == 201, third.text
    assert third.json()["path"] == "docs/archive.tar (4).bin"


async def test_chat_upload_dedupes_and_suffixes_per_chat(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    conversation_id = created.json()["id"]

    async def upload_chat(data: bytes) -> httpx.Response:
        return await client.post(
            f"/api/v1/conversations/{conversation_id}/attachments/upload",
            files=_file_payload("note.bin", data),
            headers=owner["headers"],
        )

    first = await upload_chat(b"same")
    assert first.status_code == 201, first.text
    second = await upload_chat(b"same")
    assert second.status_code == 201, second.text
    assert second.json()["file_id"] == first.json()["file_id"]

    other = await upload_chat(b"different")
    assert other.status_code == 201, other.text
    assert other.json()["file_id"] != first.json()["file_id"]
    assert other.json()["path"] == "note (2).bin"

    files = await client.get(
        f"/api/v1/conversations/{conversation_id}/attachments/files",
        headers=owner["headers"],
    )
    assert files.status_code == 200
    names = {item["name"] for item in files.json()["items"]}
    assert names == {"note.bin", "note (2).bin"}


# --- explicit replace and versions -----------------------------------------


async def test_explicit_replace_keeps_old_version_and_attachment(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    first_resp = await _upload(client, owner["headers"], project["id"], "report.bin", b"v1")
    assert first_resp.status_code == 201
    first = first_resp.json()
    attached = await client.post(
        f"/api/v1/conversations/{conversation['id']}/attachments",
        json={"file_id": first["id"]},
        headers=owner["headers"],
    )
    assert attached.status_code == 201, attached.text
    attachment_id = attached.json()["id"]

    replaced_resp = await _replace(
        client, owner["headers"], project["id"], first["id"], b"v2", "other-name.bin"
    )
    assert replaced_resp.status_code == 201, replaced_resp.text
    second = replaced_resp.json()
    assert second["id"] != first["id"]
    assert second["version"] == 2
    assert second["path"] == first["path"] == "report.bin"
    assert second["name"] == "report.bin"
    assert second["file_group_id"] == first["file_group_id"]
    assert second["replaces_id"] == first["id"]

    # Old and new versions download their own bytes by id.
    old_download = await client.get(
        f"/api/v1/projects/{project['id']}/files/{first['id']}", headers=owner["headers"]
    )
    assert old_download.status_code == 200
    assert old_download.content == b"v1"
    new_download = await client.get(
        f"/api/v1/projects/{project['id']}/files/{second['id']}", headers=owner["headers"]
    )
    assert new_download.status_code == 200
    assert new_download.content == b"v2"

    # An old attachment keeps pointing at the old version and downloads it.
    old_attachment = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments/{attachment_id}/download",
        headers=owner["headers"],
    )
    assert old_attachment.status_code == 200
    assert old_attachment.content == b"v1"

    listing = await _files(client, owner["headers"], project["id"])
    assert listing["total"] == 1
    assert listing["items"][0]["id"] == second["id"]
    assert listing["items"][0]["version"] == 2
    assert listing["items"][0]["replaces_id"] == first["id"]
    assert listing["used_bytes"] == len(b"v1") + len(b"v2")

    # /versions works from either id in the group, newest first.
    for file_id in (first["id"], second["id"]):
        versions = await _versions(client, owner["headers"], project["id"], file_id)
        assert versions.status_code == 200, versions.text
        payload = versions.json()
        assert payload["total"] == 2
        assert [item["version"] for item in payload["items"]] == [2, 1]
        assert [item["id"] for item in payload["items"]] == [second["id"], first["id"]]
        assert [item["is_current"] for item in payload["items"]] == [True, False]
        assert payload["items"][1]["sha256"] == hashlib.sha256(b"v1").hexdigest()

    # Replacing with the same bytes as the current version creates no new row.
    same_resp = await _replace(client, owner["headers"], project["id"], second["id"], b"v2")
    assert same_resp.status_code == 200, same_resp.text
    assert same_resp.json()["id"] == second["id"]
    assert same_resp.json()["version"] == 2
    assert (await _versions(client, owner["headers"], project["id"], first["id"])).json()[
        "total"
    ] == 2

    # A further replace resolves the current version even when given an old id.
    third_resp = await _replace(client, owner["headers"], project["id"], first["id"], b"v3")
    assert third_resp.status_code == 201, third_resp.text
    third = third_resp.json()
    assert third["version"] == 3
    assert third["replaces_id"] == second["id"]
    assert third["file_group_id"] == first["file_group_id"]
    versions = (await _versions(client, owner["headers"], project["id"], first["id"])).json()
    assert [item["version"] for item in versions["items"]] == [3, 2, 1]


async def test_replace_limits_are_413_and_do_not_create_version(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    first = (await _upload(client, owner["headers"], project["id"], "report.bin", b"123456")).json()

    app.state.settings.workspace_max_file_bytes = 4
    too_big = await _replace(client, owner["headers"], project["id"], first["id"], b"12345")
    assert too_big.status_code == 413, too_big.text

    app.state.settings.workspace_max_file_bytes = 1024
    app.state.settings.workspace_max_project_bytes = len(b"123456") + 2
    too_big_project = await _replace(client, owner["headers"], project["id"], first["id"], b"789")
    assert too_big_project.status_code == 413, too_big_project.text

    versions = await _versions(client, owner["headers"], project["id"], first["id"])
    assert versions.json()["total"] == 1
    download = await client.get(
        f"/api/v1/projects/{project['id']}/files/{first['id']}", headers=owner["headers"]
    )
    assert download.content == b"123456"

    # Replacing does not increase the logical file count, so max_files keeps
    # allowing it while the same limit blocks a new file.
    app.state.settings.workspace_max_project_bytes = 1024
    app.state.settings.workspace_max_files_per_project = 1
    replaced = await _replace(client, owner["headers"], project["id"], first["id"], b"new")
    assert replaced.status_code == 201, replaced.text
    blocked = await _upload(client, owner["headers"], project["id"], "second.bin", b"x")
    assert blocked.status_code == 413, blocked.text


async def test_replace_and_versions_are_owner_scoped_and_404(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    other_project = await create_project(client, owner["headers"], name="Other")
    first = (await _upload(client, owner["headers"], project["id"], "report.bin", b"v1")).json()

    missing = "00000000-0000-0000-0000-000000000000"
    for url in (
        f"/api/v1/projects/{project['id']}/files/{missing}/versions",
        f"/api/v1/projects/{project['id']}/files/{missing}",
    ):
        assert (await client.get(url, headers=owner["headers"])).status_code == 404
    assert (
        await _replace(client, owner["headers"], project["id"], missing, b"x")
    ).status_code == 404
    # A file id from another owned project is not visible through this project.
    assert (
        await _versions(client, owner["headers"], other_project["id"], first["id"])
    ).status_code == 404
    assert (
        await _replace(client, owner["headers"], other_project["id"], first["id"], b"x")
    ).status_code == 404

    second = await register_second_user(client)
    assert (
        await _versions(client, second["headers"], project["id"], first["id"])
    ).status_code == 404
    assert (
        await _replace(client, second["headers"], project["id"], first["id"], b"x")
    ).status_code == 404


# --- deletion, quotas and current-version visibility ------------------------


async def test_delete_removes_whole_group_from_db_disk_attachments_and_chunks(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    first = (await _upload(client, owner["headers"], project["id"], "report.bin", b"v1")).json()
    second = (await _replace(client, owner["headers"], project["id"], first["id"], b"v2")).json()

    async with app.state.db.session_factory() as session:
        for file_id in (first["id"], second["id"]):
            assert (Path(ws) / owner["user"]["id"] / project["id"] / file_id).exists()
            session.add(
                DocChunk(
                    user_id=uuid.UUID(owner["user"]["id"]),
                    file_id=uuid.UUID(file_id),
                    chunk_no=0,
                    text="chunk",
                    start_line=1,
                    end_line=1,
                )
            )
        await session.commit()
    for file_id in (first["id"], second["id"]):
        attached = await client.post(
            f"/api/v1/conversations/{conversation['id']}/attachments",
            json={"file_id": file_id},
            headers=owner["headers"],
        )
        assert attached.status_code == 201, attached.text

    deleted = await client.delete(
        f"/api/v1/projects/{project['id']}/files/{first['id']}", headers=owner["headers"]
    )
    assert deleted.status_code == 204, deleted.text
    for file_id in (first["id"], second["id"]):
        assert not (Path(ws) / owner["user"]["id"] / project["id"] / file_id).exists()

    async with app.state.db.session_factory() as session:
        remaining = (
            await session.scalars(
                select(WorkspaceFile).where(WorkspaceFile.project_id == uuid.UUID(project["id"]))
            )
        ).all()
        attachments = (
            await session.scalars(
                select(ConversationAttachment).where(
                    ConversationAttachment.file_id.in_(
                        [uuid.UUID(first["id"]), uuid.UUID(second["id"])]
                    )
                )
            )
        ).all()
        chunks = (
            await session.scalars(
                select(DocChunk).where(
                    DocChunk.file_id.in_([uuid.UUID(first["id"]), uuid.UUID(second["id"])])
                )
            )
        ).all()
    assert remaining == []
    assert attachments == []
    assert chunks == []


async def test_materials_and_document_search_see_only_current_version(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    app.state.settings.project_workspace_enabled = True
    project = await create_project(client, owner["headers"])
    first = (
        await _upload(client, owner["headers"], project["id"], "plan.txt", b"first text")
    ).json()
    replaced = await _replace(client, owner["headers"], project["id"], first["id"], b"current text")
    assert replaced.status_code == 201, replaced.text
    second = replaced.json()

    # Both upload and replace auto-extract and index the text.
    async with app.state.db.session_factory() as session:
        old_chunk_count = await session.scalar(
            select(func.count(DocChunk.id)).where(DocChunk.file_id == uuid.UUID(first["id"]))
        )
        new_chunk_count = await session.scalar(
            select(func.count(DocChunk.id)).where(DocChunk.file_id == uuid.UUID(second["id"]))
        )
    assert (old_chunk_count or 0) > 0
    assert (new_chunk_count or 0) > 0

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        old_results = await search_chunks(session, user, "first")
        new_results = await search_chunks(session, user, "current")
        scoped_old = await search_chunks(session, user, "first", file_ids=[uuid.UUID(first["id"])])
    assert old_results == []
    assert scoped_old == []
    assert [item["file_id"] for item in new_results] == [second["id"]]

    materials = await client.get(
        f"/api/v1/projects/{project['id']}/materials", headers=owner["headers"]
    )
    assert materials.status_code == 200, materials.text
    body = materials.json()
    listed_ids = [
        item["id"] for key in ("source", "working", "result", "archive") for item in body[key]
    ]
    assert listed_ids == [second["id"]]
    assert all(item["id"] != first["id"] for item in body["source"])


async def test_delete_folder_removes_versions_and_disk(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    first = (
        await _upload(client, owner["headers"], project["id"], "report.bin", b"v1", folder="docs")
    ).json()
    second = (await _replace(client, owner["headers"], project["id"], first["id"], b"v2")).json()
    deleted = await client.delete(
        f"/api/v1/projects/{project['id']}/folders",
        params={"folder": "docs"},
        headers=owner["headers"],
    )
    assert deleted.status_code == 204, deleted.text
    for file_id in (first["id"], second["id"]):
        assert not (Path(ws) / owner["user"]["id"] / project["id"] / file_id).exists()
    listing = await _files(client, owner["headers"], project["id"])
    assert listing["total"] == 0
    assert listing["used_bytes"] == 0


# --- migration 0087 ---------------------------------------------------------


def _alembic_config(database_path: Path) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def test_0087_workspace_file_versions_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "workspace_versions.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()
    try:
        config = _alembic_config(database_path)
        command.upgrade(config, "0086_doc_chunk_embeddings")
        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "versions@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO projects "
                "(id, user_id, name, preset_key, default_agent_key, agent_keys) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (PROJECT_ID, USER_ID, "Existing", "personal_assistant", "curator", "[]"),
            )
            connection.execute(
                "INSERT INTO workspace_files "
                "(id, user_id, project_id, path, name, mime, size_bytes, sha256, storage_key, "
                "created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (
                    FILE_ID,
                    USER_ID,
                    PROJECT_ID,
                    "doc.txt",
                    "doc.txt",
                    "text/plain",
                    3,
                    "0" * 64,
                    "k",
                ),
            )
            connection.commit()

        command.upgrade(config, "0087_workspace_file_versions")
        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(workspace_files)")}
            row = connection.execute(
                "SELECT version, file_group_id, replaces_id FROM workspace_files WHERE id = ?",
                (FILE_ID,),
            ).fetchone()
            indexes = {
                row[1]: row for row in connection.execute("PRAGMA index_list(workspace_files)")
            }
            new_index_columns = [
                item[2]
                for item in connection.execute(
                    "PRAGMA index_info(ux_workspace_files_project_path_version)"
                )
            ]
            group_index_columns = [
                item[2]
                for item in connection.execute("PRAGMA index_info(ix_workspace_files_group)")
            ]
            foreign_keys = list(connection.execute("PRAGMA foreign_key_list(workspace_files)"))

            assert {"version", "file_group_id", "replaces_id"} <= columns
            assert row == (1, FILE_ID, None)
            assert "ux_workspace_files_project_path" not in indexes
            assert "ux_workspace_files_project_path_version" in indexes
            assert indexes["ux_workspace_files_project_path_version"][2] == 1
            assert new_index_columns == ["project_id", "path", "version"]
            assert "ix_workspace_files_group" in indexes
            assert group_index_columns == ["project_id", "file_group_id"]
            assert any(
                fk[2] == "workspace_files"
                and fk[3] == "replaces_id"
                and fk[4] == "id"
                and fk[6] == "SET NULL"
                for fk in foreign_keys
            )

            # A second version under the same path is allowed; a duplicate
            # (project, path, version) is rejected by the new unique index.
            connection.execute(
                "INSERT INTO workspace_files "
                "(id, user_id, project_id, path, name, mime, size_bytes, sha256, storage_key, "
                "version, file_group_id, replaces_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (
                    "d" * 32,
                    USER_ID,
                    PROJECT_ID,
                    "doc.txt",
                    "doc.txt",
                    "text/plain",
                    4,
                    "1" * 64,
                    "k2",
                    2,
                    FILE_ID,
                    FILE_ID,
                ),
            )
            connection.commit()
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO workspace_files "
                    "(id, user_id, project_id, path, name, mime, size_bytes, sha256, storage_key, "
                    "version, file_group_id, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                    (
                        "e" * 32,
                        USER_ID,
                        PROJECT_ID,
                        "doc.txt",
                        "doc.txt",
                        "text/plain",
                        5,
                        "2" * 64,
                        "k3",
                        1,
                        "f" * 32,
                    ),
                )

        command.downgrade(config, "0086_doc_chunk_embeddings")
        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(workspace_files)")}
            indexes = {row[1] for row in connection.execute("PRAGMA index_list(workspace_files)")}
            remaining = connection.execute("SELECT id, path FROM workspace_files").fetchall()
        assert not ({"version", "file_group_id", "replaces_id"} & columns)
        assert "ux_workspace_files_project_path" in indexes
        assert "ux_workspace_files_project_path_version" not in indexes
        assert "ix_workspace_files_group" not in indexes
        # Downgrade keeps the latest version of a group and removes old ones.
        assert remaining == [("d" * 32, "doc.txt")]
    finally:
        get_settings.cache_clear()
