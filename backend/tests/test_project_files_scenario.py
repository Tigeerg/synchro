"""End-to-end path for the project file manager (manual scenario as a test).

Mirrors the acceptance walkthrough: two folders, uploads into different folders,
open/download, rename file and folder, move a file between folders and back to
the root, move a folder with its contents, cancel a delete (data stays), confirm
a delete, then re-login and check the saved structure.
"""

from __future__ import annotations

import httpx
import pytest

from tests.conftest import PASSWORD, register_second_user
from tests.test_projects import create_project
from tests.test_workspace import PDF_BYTES, upload


@pytest.fixture
async def ws(app, tmp_path) -> str:
    """Point the app's workspace storage at a throwaway dir for this test."""
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


async def _create_folder(
    client: httpx.AsyncClient, headers: dict, project_id: str, path: str
) -> None:
    response = await client.post(
        f"/api/v1/projects/{project_id}/folders", json={"folder": path}, headers=headers
    )
    assert response.status_code == 201, response.text


async def _listing(client: httpx.AsyncClient, headers: dict, project_id: str) -> dict:
    response = await client.get(f"/api/v1/projects/{project_id}/files", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_manual_project_files_scenario(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    headers = owner["headers"]
    project = await create_project(client, headers)
    project_id = project["id"]

    # 1. Two folders.
    await _create_folder(client, headers, project_id, "Проекты")
    await _create_folder(client, headers, project_id, "Архив")
    listing = await _listing(client, headers, project_id)
    assert {"Проекты", "Архив"}.issubset(set(listing["folders"]))

    # 2. Uploads into different folders.
    first = await upload(client, headers, project_id, folder="Проекты", name="план.pdf")
    second = await upload(client, headers, project_id, folder="Архив", name="старый.pdf")
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    first_id = first.json()["id"]

    # 3. Open (download) a file.
    download = await client.get(f"/api/v1/projects/{project_id}/files/{first_id}", headers=headers)
    assert download.status_code == 200
    assert download.content == PDF_BYTES

    # 4. Rename a file, then a folder.
    renamed = await client.patch(
        f"/api/v1/projects/{project_id}/files/{first_id}",
        json={"name": "план-2026.pdf"},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["path"] == "Проекты/план-2026.pdf"

    renamed_folder = await client.patch(
        f"/api/v1/projects/{project_id}/folders",
        json={"old": "Архив", "new": "Архив 2025"},
        headers=headers,
    )
    assert renamed_folder.status_code == 204, renamed_folder.text

    # 5. Move the file to another folder and back to the root.
    moved = await client.patch(
        f"/api/v1/projects/{project_id}/files/{first_id}",
        json={"folder": "Архив 2025"},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["path"] == "Архив 2025/план-2026.pdf"
    to_root = await client.patch(
        f"/api/v1/projects/{project_id}/files/{first_id}",
        json={"folder": ""},
        headers=headers,
    )
    assert to_root.status_code == 200
    assert to_root.json()["path"] == "план-2026.pdf"

    # 6. Move a folder with its contents.
    await _create_folder(client, headers, project_id, "Проекты/2026")
    nested = await upload(client, headers, project_id, folder="Проекты/2026", name="смета.pdf")
    assert nested.status_code == 201
    folder_move = await client.patch(
        f"/api/v1/projects/{project_id}/folders",
        json={"old": "Проекты", "new": "Работа/Проекты"},
        headers=headers,
    )
    assert folder_move.status_code == 204, folder_move.text
    listing = await _listing(client, headers, project_id)
    paths = {item["path"] for item in listing["items"]}
    assert "Работа/Проекты/2026/смета.pdf" in paths
    assert "Работа" in listing["folders"] and "Работа/Проекты" in listing["folders"]

    # 7. Search by name happens in the UI; the list already carries the name.
    assert any(item["name"] == "смета.pdf" for item in listing["items"])

    # 8. Cancel a delete: nothing is called, the file stays (server-side check).
    still_there = await client.get(
        f"/api/v1/projects/{project_id}/files/{first_id}", headers=headers
    )
    assert still_there.status_code == 200

    # 9. Confirm deletion of the training object (the folder with contents).
    deleted = await client.delete(
        f"/api/v1/projects/{project_id}/folders",
        params={"folder": "Работа"},
        headers=headers,
    )
    assert deleted.status_code == 204
    listing = await _listing(client, headers, project_id)
    assert all(not item["path"].startswith("Работа/") for item in listing["items"])

    # 10. Re-login and check the saved structure.
    relogin = await client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": PASSWORD},
    )
    assert relogin.status_code == 200, relogin.text
    fresh = {"Authorization": f"Bearer {relogin.json()['tokens']['access_token']}"}
    after = await _listing(client, fresh, project_id)
    assert {item["path"] for item in after["items"]} == {
        "план-2026.pdf",
        "Архив 2025/старый.pdf",
    }
    assert "Архив 2025" in after["folders"]

    # Foreign user still sees nothing, even knowing the ids.
    other = await register_second_user(client)
    denied = await client.get(f"/api/v1/projects/{project_id}/files", headers=other["headers"])
    assert denied.status_code == 404
