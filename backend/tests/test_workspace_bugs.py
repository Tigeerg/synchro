"""Regression tests for BUG-033/034 (workspace paths).

Every test here fails on the 1.51.9 code before the fix:
- BUG-033: LIKE wildcards in path-prefix checks (`_`, `%`) hit neighbouring folders.
- BUG-034: a file and a folder can occupy the same path / a path may exceed the
  limit / a concurrent write surfaces as a 500 instead of 409.
"""

from __future__ import annotations

import httpx
import pytest

from tests.test_chat_folders import _projectless
from tests.test_projects import create_project
from tests.test_workspace import PDF_BYTES, upload


@pytest.fixture
async def ws(app, tmp_path) -> str:
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


async def _files(client: httpx.AsyncClient, headers: dict, project_id: str) -> dict:
    response = await client.get(f"/api/v1/projects/{project_id}/files", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def _folder(client: httpx.AsyncClient, headers: dict, project_id: str, name: str) -> None:
    response = await client.post(
        f"/api/v1/projects/{project_id}/folders", json={"folder": name}, headers=headers
    )
    assert response.status_code == 201, response.text


# --- BUG-033: prefix checks must be literal ----------------------------------


async def test_delete_folder_with_underscore_does_not_touch_neighbour(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    headers = owner["headers"]
    project = await create_project(client, headers)
    project_id = project["id"]

    await upload(client, headers, project_id, folder="report_2026", name="ours.pdf")
    await upload(client, headers, project_id, folder="reportX2026", name="neighbour.pdf")

    deleted = await client.delete(
        f"/api/v1/projects/{project_id}/folders",
        params={"folder": "report_2026"},
        headers=headers,
    )
    assert deleted.status_code == 204, deleted.text

    listing = await _files(client, headers, project_id)
    assert [item["path"] for item in listing["items"]] == ["reportX2026/neighbour.pdf"]


async def test_delete_folder_with_percent_does_not_touch_neighbour(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    headers = owner["headers"]
    project = await create_project(client, headers)
    project_id = project["id"]

    await upload(client, headers, project_id, folder="100%", name="ours.pdf")
    await upload(client, headers, project_id, folder="100Z", name="neighbour.pdf")

    deleted = await client.delete(
        f"/api/v1/projects/{project_id}/folders", params={"folder": "100%"}, headers=headers
    )
    assert deleted.status_code == 204, deleted.text

    listing = await _files(client, headers, project_id)
    assert [item["path"] for item in listing["items"]] == ["100Z/neighbour.pdf"]


async def test_rename_folder_with_underscore_does_not_move_neighbour(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    headers = owner["headers"]
    project = await create_project(client, headers)
    project_id = project["id"]

    await upload(client, headers, project_id, folder="a_1", name="ours.pdf")
    await upload(client, headers, project_id, folder="ab1", name="neighbour.pdf")

    rename = await client.patch(
        f"/api/v1/projects/{project_id}/folders",
        json={"old": "a_1", "new": "renamed"},
        headers=headers,
    )
    assert rename.status_code == 204, rename.text

    listing = await _files(client, headers, project_id)
    paths = {item["path"] for item in listing["items"]}
    assert paths == {"renamed/ours.pdf", "ab1/neighbour.pdf"}


async def test_chat_folder_delete_does_not_touch_underscore_neighbour(
    app, owner, client: httpx.AsyncClient
) -> None:
    conversation_id, file_id = await _projectless(app, owner)
    headers = owner["headers"]

    for folder in ("a_1", "ab1"):
        created = await client.post(
            f"/api/v1/conversations/{conversation_id}/folders",
            json={"folder": folder},
            headers=headers,
        )
        assert created.status_code == 201, created.text

    moved = await client.patch(
        f"/api/v1/conversations/{conversation_id}/files/{file_id}",
        json={"folder": "ab1"},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text

    deleted = await client.delete(
        f"/api/v1/conversations/{conversation_id}/folders?folder=a_1", headers=headers
    )
    assert deleted.status_code == 204, deleted.text

    remaining = (
        await client.get(f"/api/v1/conversations/{conversation_id}/attachments", headers=headers)
    ).json()["items"]
    assert any(item["path"] == "ab1/a.txt" for item in remaining)


# --- BUG-034: one path is either a file or a folder, never both -------------


async def test_file_cannot_take_an_existing_folder_name(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    headers = owner["headers"]
    project = await create_project(client, headers)
    project_id = project["id"]
    await _folder(client, headers, project_id, "docs")

    response = await upload(client, headers, project_id, name="docs")
    assert response.status_code == 409, response.text


async def test_folder_cannot_be_created_inside_a_file_path(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    headers = owner["headers"]
    project = await create_project(client, headers)
    project_id = project["id"]
    assert (await upload(client, headers, project_id, name="docs")).status_code == 201

    response = await client.post(
        f"/api/v1/projects/{project_id}/folders", json={"folder": "docs/sub"}, headers=headers
    )
    assert response.status_code == 409, response.text


async def test_file_cannot_be_created_inside_a_file_path(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    headers = owner["headers"]
    project = await create_project(client, headers)
    project_id = project["id"]
    assert (await upload(client, headers, project_id, name="docs")).status_code == 201

    response = await upload(client, headers, project_id, folder="docs", name="plan.pdf")
    assert response.status_code == 409, response.text


async def test_move_into_a_file_path_is_409(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    headers = owner["headers"]
    project = await create_project(client, headers)
    project_id = project["id"]
    assert (await upload(client, headers, project_id, name="docs")).status_code == 201
    movable = await upload(client, headers, project_id, name="plan.pdf")
    assert movable.status_code == 201

    response = await client.patch(
        f"/api/v1/projects/{project_id}/files/{movable.json()['id']}",
        json={"folder": "docs"},
        headers=headers,
    )
    assert response.status_code == 409, response.text


async def test_rename_folder_beyond_path_limit_is_422(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    headers = owner["headers"]
    project = await create_project(client, headers)
    project_id = project["id"]
    await upload(client, headers, project_id, folder="d", name="n" * 200 + ".pdf")

    response = await client.patch(
        f"/api/v1/projects/{project_id}/folders",
        json={"old": "d", "new": "x" * 350},
        headers=headers,
    )
    assert response.status_code == 422, response.text
    listing = await _files(client, headers, project_id)
    assert [item["path"] for item in listing["items"]] == ["d/" + "n" * 200 + ".pdf"]


async def test_concurrent_rename_conflict_is_409_not_500(
    client: httpx.AsyncClient, owner: dict, ws: str, monkeypatch
) -> None:
    """The DB unique index is the last line of defence for a race."""
    from app.services import workspace as workspace_service

    headers = owner["headers"]
    project = await create_project(client, headers)
    project_id = project["id"]
    # Both folders hold a file with the same name, so renaming both onto one
    # target collides on the (project_id, path) unique index.
    await upload(client, headers, project_id, folder="a", name="x.pdf")
    await upload(client, headers, project_id, folder="c", name="x.pdf")
    first = await client.patch(
        f"/api/v1/projects/{project_id}/folders",
        json={"old": "a", "new": "b"},
        headers=headers,
    )
    assert first.status_code == 204, first.text

    async def _no_taken(*_args, **_kwargs) -> bool:
        return False

    # Simulate the other request committing between our check and our update.
    monkeypatch.setattr(workspace_service, "_folder_path_taken", _no_taken)

    response = await client.patch(
        f"/api/v1/projects/{project_id}/folders",
        json={"old": "c", "new": "b"},
        headers=headers,
    )
    assert response.status_code == 409, response.text
    listing = await _files(client, headers, project_id)
    assert {item["path"] for item in listing["items"]} == {"b/x.pdf", "c/x.pdf"}


async def test_upload_pdf_bytes_are_unchanged(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    """Sanity: the shared upload helper still stores the payload as is."""
    project = await create_project(client, owner["headers"])
    created = await upload(client, owner["headers"], project["id"], name="report.pdf")
    assert created.status_code == 201
    download = await client.get(
        f"/api/v1/projects/{project['id']}/files/{created.json()['id']}",
        headers=owner["headers"],
    )
    assert download.content == PDF_BYTES
