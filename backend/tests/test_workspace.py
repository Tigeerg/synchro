from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.services.errors import PayloadTooLargeError, ValidationError
from app.services.workspace import create_file
from tests.conftest import register_second_user
from tests.test_projects import create_project

PDF_BYTES = b"%PDF-1.4 fake pdf for workspace tests"


class CountingStream:
    """UploadFile-like reader that counts how many bytes were consumed."""

    def __init__(self, data: bytes, chunk: int) -> None:
        self.data = data
        self.chunk = chunk
        self.offset = 0
        self.read_total = 0

    async def read(self, size: int = -1) -> bytes:
        if self.offset >= len(self.data):
            return b""
        limit = self.chunk if size == -1 else min(size, self.chunk)
        piece = self.data[self.offset : self.offset + limit]
        self.offset += len(piece)
        self.read_total += len(piece)
        return piece


@pytest.fixture
async def ws(app, tmp_path) -> str:
    """Point the app's workspace storage at a throwaway dir for this test."""
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


def _files(file_bytes: bytes = PDF_BYTES, name: str = "report.pdf"):
    return {"file": (name, file_bytes, "application/pdf")}


async def upload(client, headers, project_id: str, **kwargs) -> httpx.Response:
    files = _files(kwargs.pop("file_bytes", PDF_BYTES), kwargs.pop("name", "report.pdf"))
    data = {}
    folder = kwargs.pop("folder", None)
    if folder is not None:
        data["path"] = folder
    return await client.post(
        f"/api/v1/projects/{project_id}/files", files=files, data=data, headers=headers
    )


async def test_upload_list_download_delete(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    assert project["id"]

    upload_response = await upload(client, owner["headers"], project["id"], folder="docs")
    assert upload_response.status_code == 201, upload_response.text
    body = upload_response.json()
    assert body["path"] == "docs/report.pdf"
    assert body["name"] == "report.pdf"
    assert body["mime"] == "application/pdf"
    assert body["size_bytes"] == len(PDF_BYTES)
    file_id = body["id"]

    listing = await client.get(f"/api/v1/projects/{project['id']}/files", headers=owner["headers"])
    assert listing.status_code == 200
    list_body = listing.json()
    assert list_body["total"] == 1
    assert list_body["used_bytes"] == len(PDF_BYTES)
    assert list_body["limits"]["max_file_bytes"] > 0
    assert list_body["items"][0]["id"] == file_id

    download = await client.get(
        f"/api/v1/projects/{project['id']}/files/{file_id}", headers=owner["headers"]
    )
    assert download.status_code == 200
    assert download.content == PDF_BYTES

    deleted = await client.delete(
        f"/api/v1/projects/{project['id']}/files/{file_id}", headers=owner["headers"]
    )
    assert deleted.status_code == 204
    listing2 = await client.get(f"/api/v1/projects/{project['id']}/files", headers=owner["headers"])
    assert listing2.json()["total"] == 0


async def test_foreign_project_and_file_are_404(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    fid = (await upload(client, owner["headers"], project["id"])).json()["id"]
    second = await register_second_user(client)

    assert (
        await client.get(f"/api/v1/projects/{project['id']}/files", headers=second["headers"])
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/projects/{project['id']}/files",
            files=_files(),
            headers=second["headers"],
        )
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/projects/{project['id']}/files/{fid}", headers=second["headers"])
    ).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/projects/{project['id']}/files/{fid}", headers=second["headers"]
        )
    ).status_code == 404


async def test_missing_file_is_404(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    missing = "00000000-0000-0000-0000-000000000000"
    assert (
        await client.get(
            f"/api/v1/projects/{project['id']}/files/{missing}", headers=owner["headers"]
        )
    ).status_code == 404


async def test_path_traversal_and_empty_segment_are_422(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    for folder in ("..", "a/../../b", "a//b", "a/", "docs/..", "a/./b"):
        response = await upload(client, owner["headers"], project["id"], folder=folder)
        assert response.status_code == 422, f"folder={folder!r}: {response.status_code}"


async def test_duplicate_path_is_409(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    first = await upload(client, owner["headers"], project["id"])
    assert first.status_code == 201
    second = await upload(client, owner["headers"], project["id"])
    assert second.status_code == 409
    # A different path for the same file name is fine.
    other = await upload(client, owner["headers"], project["id"], folder="elsewhere")
    assert other.status_code == 201


async def test_file_exceeding_limit_is_413(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    app.state.settings.workspace_max_file_bytes = 8
    project = await create_project(client, owner["headers"])
    response = await upload(client, owner["headers"], project["id"])
    assert response.status_code == 413


async def test_project_exceeding_limit_is_413(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    app.state.settings.workspace_max_project_bytes = len(PDF_BYTES) + 1
    project = await create_project(client, owner["headers"])
    assert (await upload(client, owner["headers"], project["id"])).status_code == 201
    assert (await upload(client, owner["headers"], project["id"], folder="more")).status_code == 413


async def test_file_count_limit_is_413(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    app.state.settings.workspace_max_files_per_project = 1
    project = await create_project(client, owner["headers"])
    assert (await upload(client, owner["headers"], project["id"])).status_code == 201
    assert (
        await upload(client, owner["headers"], project["id"], folder="second")
    ).status_code == 413


async def test_empty_file_is_422(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    response = await upload(client, owner["headers"], project["id"], file_bytes=b"")
    assert response.status_code == 422


async def test_delete_project_cleans_disk(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    from pathlib import Path

    project = await create_project(client, owner["headers"])
    await upload(client, owner["headers"], project["id"], folder="docs")
    # Same user/project dir path as the service computes.
    project_dir = Path(ws) / owner["user"]["id"] / project["id"]
    assert project_dir.is_dir()

    deleted = await client.delete(f"/api/v1/projects/{project['id']}", headers=owner["headers"])
    assert deleted.status_code == 204
    assert not project_dir.exists()


async def test_download_headers(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    fid = (await upload(client, owner["headers"], project["id"], folder="docs")).json()["id"]
    download = await client.get(
        f"/api/v1/projects/{project['id']}/files/{fid}", headers=owner["headers"]
    )
    assert download.status_code == 200
    assert download.headers["content-disposition"].startswith("attachment")
    assert download.headers["x-content-type-options"] == "nosniff"


async def test_docx_preview_single_doc(
    client: httpx.AsyncClient, owner: dict, ws: str, monkeypatch
) -> None:
    project = await create_project(client, owner["headers"])
    fid = (
        await upload(client, owner["headers"], project["id"], file_bytes=b"old doc", name="old.doc")
    ).json()["id"]

    monkeypatch.setattr(
        "app.api.routes.workspace.legacy_doc_to_docx",
        lambda path: b"PK\x03\x04 docx bytes",
    )
    response = await client.get(
        f"/api/v1/projects/{project['id']}/files/{fid}/preview-docx",
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert response.content.startswith(b"PK")


async def test_streaming_aborts_read_early_when_file_too_large(app, ws: str) -> None:
    app.state.settings.workspace_max_file_bytes = 10
    user_id = uuid.uuid4()
    project_id = uuid.uuid4()
    stream = CountingStream(b"x" * 10_000, chunk=512)

    async with app.state.db.session_factory() as session:
        with pytest.raises(PayloadTooLargeError):
            await create_file(
                session,
                SimpleNamespace(id=user_id),
                SimpleNamespace(id=project_id),
                app.state.settings,
                stream,
                "big.bin",
                "application/octet-stream",
                None,
            )

    # Reading stopped right after the limit, not the whole 10k payload.
    assert stream.read_total <= app.state.settings.workspace_max_file_bytes + 512
    assert stream.read_total < 10_000
    # The streaming temp file must not linger in the storage dir.
    project_dir = Path(ws) / str(user_id) / str(project_id)
    assert not project_dir.exists() or not any(project_dir.iterdir())


async def test_streaming_empty_file_is_422_and_cleans_temp(app, ws: str) -> None:
    user_id = uuid.uuid4()
    project_id = uuid.uuid4()
    stream = CountingStream(b"", chunk=512)

    async with app.state.db.session_factory() as session:
        with pytest.raises(ValidationError):
            await create_file(
                session,
                SimpleNamespace(id=user_id),
                SimpleNamespace(id=project_id),
                app.state.settings,
                stream,
                "empty.bin",
                "application/octet-stream",
                None,
            )

    project_dir = Path(ws) / str(user_id) / str(project_id)
    assert not project_dir.exists() or not any(project_dir.iterdir())
