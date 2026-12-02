import httpx
import pytest

from tests.conftest import register_second_user
from tests.test_projects import create_project
from tests.test_workspace import PDF_BYTES, upload


@pytest.fixture
async def ws(app, tmp_path) -> str:
    """Point the app's workspace storage at a throwaway dir for this test."""
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


def _auth(owner: dict) -> dict:
    return owner["headers"]


async def _files(client: httpx.AsyncClient, headers: dict, project_id: str) -> dict:
    response = await client.get(f"/api/v1/projects/{project_id}/files", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_create_empty_folder_and_list_it(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, _auth(owner))
    created = await client.post(
        f"/api/v1/projects/{project['id']}/folders",
        json={"folder": "Отчёты"},
        headers=_auth(owner),
    )
    assert created.status_code == 201, created.text
    assert created.json()["folder"] == "Отчёты"

    listing = await _files(client, _auth(owner), project["id"])
    # The folder is visible even though its marker row is filtered out.
    assert "Отчёты" in listing["folders"]
    assert listing["items"] == []
    assert listing["total"] == 0

    duplicate = await client.post(
        f"/api/v1/projects/{project['id']}/folders",
        json={"folder": "Отчёты"},
        headers=_auth(owner),
    )
    assert duplicate.status_code == 409


async def test_nested_folder_is_listed_on_every_level(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, _auth(owner))
    assert (
        await upload(client, _auth(owner), project["id"], folder="a/b", name="x.pdf")
    ).status_code == 201
    listing = await _files(client, _auth(owner), project["id"])
    assert {"a", "a/b"}.issubset(set(listing["folders"]))


async def test_rename_file_keeps_same_object(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, _auth(owner))
    created = await upload(client, _auth(owner), project["id"], folder="docs", name="old.pdf")
    file_id = created.json()["id"]

    renamed = await client.patch(
        f"/api/v1/projects/{project['id']}/files/{file_id}",
        json={"name": "new.pdf"},
        headers=_auth(owner),
    )
    assert renamed.status_code == 200, renamed.text
    body = renamed.json()
    assert body["id"] == file_id
    assert body["path"] == "docs/new.pdf"
    assert body["name"] == "new.pdf"

    download = await client.get(
        f"/api/v1/projects/{project['id']}/files/{file_id}", headers=_auth(owner)
    )
    assert download.status_code == 200
    assert download.content == PDF_BYTES


async def test_move_file_to_folder_and_back_to_root(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, _auth(owner))
    file_id = (await upload(client, _auth(owner), project["id"], name="report.pdf")).json()["id"]

    moved = await client.patch(
        f"/api/v1/projects/{project['id']}/files/{file_id}",
        json={"folder": "docs"},
        headers=_auth(owner),
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["path"] == "docs/report.pdf"

    back = await client.patch(
        f"/api/v1/projects/{project['id']}/files/{file_id}",
        json={"folder": ""},
        headers=_auth(owner),
    )
    assert back.status_code == 200, back.text
    assert back.json()["path"] == "report.pdf"


async def test_move_into_name_clash_is_409(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, _auth(owner))
    # Same name in two folders is fine; moving one onto the other must not overwrite.
    first = await upload(client, _auth(owner), project["id"], folder="a", name="same.pdf")
    await upload(client, _auth(owner), project["id"], folder="b", name="same.pdf")
    assert first.status_code == 201

    response = await client.patch(
        f"/api/v1/projects/{project['id']}/files/{first.json()['id']}",
        json={"folder": "b"},
        headers=_auth(owner),
    )
    assert response.status_code == 409
    listing = await _files(client, _auth(owner), project["id"])
    assert {item["path"] for item in listing["items"]} == {"a/same.pdf", "b/same.pdf"}


async def test_rename_folder_moves_contents(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, _auth(owner))
    await upload(client, _auth(owner), project["id"], folder="old/deep", name="x.pdf")

    renamed = await client.patch(
        f"/api/v1/projects/{project['id']}/folders",
        json={"old": "old", "new": "new"},
        headers=_auth(owner),
    )
    assert renamed.status_code == 204, renamed.text

    listing = await _files(client, _auth(owner), project["id"])
    assert [item["path"] for item in listing["items"]] == ["new/deep/x.pdf"]
    assert "old" not in listing["folders"]
    assert {"new", "new/deep"}.issubset(set(listing["folders"]))


async def test_move_folder_into_itself_is_422(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, _auth(owner))
    await upload(client, _auth(owner), project["id"], folder="a", name="x.pdf")

    response = await client.patch(
        f"/api/v1/projects/{project['id']}/folders",
        json={"old": "a", "new": "a/inside"},
        headers=_auth(owner),
    )
    assert response.status_code == 422
    listing = await _files(client, _auth(owner), project["id"])
    assert [item["path"] for item in listing["items"]] == ["a/x.pdf"]


async def test_rename_onto_existing_folder_is_409(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, _auth(owner))
    await upload(client, _auth(owner), project["id"], folder="a", name="x.pdf")
    await upload(client, _auth(owner), project["id"], folder="b", name="y.pdf")

    response = await client.patch(
        f"/api/v1/projects/{project['id']}/folders",
        json={"old": "a", "new": "b"},
        headers=_auth(owner),
    )
    assert response.status_code == 409
    listing = await _files(client, _auth(owner), project["id"])
    assert [item["path"] for item in listing["items"]] == ["a/x.pdf", "b/y.pdf"]


async def test_delete_folder_removes_contents(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, _auth(owner))
    await upload(client, _auth(owner), project["id"], folder="doomed", name="one.pdf")
    await upload(client, _auth(owner), project["id"], folder="doomed", name="two.pdf")
    await upload(client, _auth(owner), project["id"], name="keep.pdf")

    response = await client.delete(
        f"/api/v1/projects/{project['id']}/folders",
        params={"folder": "doomed"},
        headers=_auth(owner),
    )
    assert response.status_code == 204, response.text

    listing = await _files(client, _auth(owner), project["id"])
    assert [item["path"] for item in listing["items"]] == ["keep.pdf"]
    assert "doomed" not in listing["folders"]


async def test_folder_path_taken_by_a_file_is_409(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    """A file named like a folder keeps the tree unambiguous."""
    project = await create_project(client, _auth(owner))
    await upload(client, _auth(owner), project["id"], name="docs")
    response = await client.post(
        f"/api/v1/projects/{project['id']}/folders",
        json={"folder": "docs"},
        headers=_auth(owner),
    )
    assert response.status_code == 409

    # And a file cannot be moved "into" that file either.
    other = await upload(client, _auth(owner), project["id"], name="report.pdf")
    moved = await client.patch(
        f"/api/v1/projects/{project['id']}/files/{other.json()['id']}",
        json={"folder": "docs"},
        headers=_auth(owner),
    )
    assert moved.status_code == 409


async def test_marker_is_hidden_from_listing(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, _auth(owner))
    await client.post(
        f"/api/v1/projects/{project['id']}/folders",
        json={"folder": "empty"},
        headers=_auth(owner),
    )
    listing = await _files(client, _auth(owner), project["id"])
    assert all(item["name"] != ".keep" for item in listing["items"])
    assert listing["used_bytes"] == 0


async def test_foreign_user_cannot_touch_project_files(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, _auth(owner))
    file_id = (await upload(client, _auth(owner), project["id"], name="secret.pdf")).json()["id"]
    second = await register_second_user(client)

    assert (
        await client.post(
            f"/api/v1/projects/{project['id']}/folders",
            json={"folder": "x"},
            headers=second["headers"],
        )
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/projects/{project['id']}/files/{file_id}",
            json={"folder": "x"},
            headers=second["headers"],
        )
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/projects/{project['id']}/folders",
            json={"old": "docs", "new": "x"},
            headers=second["headers"],
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/projects/{project['id']}/folders",
            params={"folder": "docs"},
            headers=second["headers"],
        )
    ).status_code == 404


async def test_moving_file_keeps_chat_attachment(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    """A project file attached to a chat stays valid after it moves."""
    project = await create_project(client, _auth(owner))
    created = await upload(client, _auth(owner), project["id"], name="report.pdf")
    file_id = created.json()["id"]

    conversation = await client.post(
        "/api/v1/conversations",
        json={"title": "QA", "project_id": project["id"]},
        headers=_auth(owner),
    )
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["id"]

    attached = await client.post(
        f"/api/v1/conversations/{conversation_id}/attachments",
        json={"file_id": file_id},
        headers=_auth(owner),
    )
    assert attached.status_code == 201, attached.text

    moved = await client.patch(
        f"/api/v1/projects/{project['id']}/files/{file_id}",
        json={"folder": "archive"},
        headers=_auth(owner),
    )
    assert moved.status_code == 200, moved.text

    attachments = await client.get(
        f"/api/v1/conversations/{conversation_id}/attachments", headers=_auth(owner)
    )
    assert attachments.status_code == 200
    items = attachments.json()["items"]
    assert any(
        item["file_id"] == file_id and item["path"] == "archive/report.pdf" for item in items
    )
