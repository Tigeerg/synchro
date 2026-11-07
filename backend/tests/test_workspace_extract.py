from __future__ import annotations

import subprocess
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.services.workspace_extract import _run_subprocess
from tests.conftest import register_second_user
from tests.test_projects import create_project


@pytest.fixture
async def ws(app, tmp_path) -> str:
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


async def _upload(
    client: httpx.AsyncClient, headers: dict, project_id: str, name: str, data: bytes
) -> dict:
    files = {"file": (name, data, "application/octet-stream")}
    response = await client.post(
        f"/api/v1/projects/{project_id}/files", files=files, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_timeout_surfaces_failed_status(monkeypatch) -> None:
    def _timeout(*_args, **_kwargs) -> subprocess.CompletedProcess:
        raise subprocess.TimeoutExpired("cmd", 1)

    monkeypatch.setattr("app.services.workspace_extract.subprocess.run", _timeout)
    result = _run_subprocess(Path("nowhere"), Settings(environment="test"), "note.txt")
    assert result.status == "failed"
    assert "timed out" in (result.error or "")
    assert result.timed_out


async def test_extract_and_get_text_route(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    row = await _upload(
        client,
        owner["headers"],
        project["id"],
        "note.txt",
        b"contact alice@example.com phone 8 916 123 45 67",
    )
    file_id = row["id"]

    trigger = await client.post(
        f"/api/v1/projects/{project['id']}/files/{file_id}/extract", headers=owner["headers"]
    )
    assert trigger.status_code == 202, trigger.text
    assert trigger.json()["status"] == "pending"

    # The background task has finished by the time the response returns.
    text = await client.get(
        f"/api/v1/projects/{project['id']}/files/{file_id}/text", headers=owner["headers"]
    )
    assert text.status_code == 200
    body = text.json()
    assert body["status"] == "ready"
    assert "[EMAIL_1]" in body["text"] and "[PHONE_1]" in body["text"]
    assert "alice@example" not in body["text"]
    assert body["redactions"] >= 2
    assert body["policy"] == "pii"
    assert body["error"] is None


async def test_unsupported_file_via_extract_route(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "clip.mp4", b"\x00\x00")
    trigger = await client.post(
        f"/api/v1/projects/{project['id']}/files/{row['id']}/extract", headers=owner["headers"]
    )
    assert trigger.status_code == 202
    assert trigger.json()["status"] == "pending"
    text = await client.get(
        f"/api/v1/projects/{project['id']}/files/{row['id']}/text", headers=owner["headers"]
    )
    assert text.json()["status"] == "unsupported"


async def test_foreign_user_is_404(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "note.txt", b"hello world")
    second = await register_second_user(client)
    assert (
        await client.get(
            f"/api/v1/projects/{project['id']}/files/{row['id']}/text", headers=second["headers"]
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/projects/{project['id']}/files/{row['id']}/extract",
            headers=second["headers"],
        )
    ).status_code == 404


async def test_missing_file_is_404(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    missing = "00000000-0000-0000-0000-000000000000"
    assert (
        await client.get(
            f"/api/v1/projects/{project['id']}/files/{missing}/text", headers=owner["headers"]
        )
    ).status_code == 404


async def test_repeat_extract_returns_202(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "note.txt", b"some plain text")
    first = await client.post(
        f"/api/v1/projects/{project['id']}/files/{row['id']}/extract", headers=owner["headers"]
    )
    second = await client.post(
        f"/api/v1/projects/{project['id']}/files/{row['id']}/extract", headers=owner["headers"]
    )
    assert first.status_code == 202 and second.status_code == 202
    assert first.json()["status"] == "pending" and second.json()["status"] == "pending"
    text = await client.get(
        f"/api/v1/projects/{project['id']}/files/{row['id']}/text", headers=owner["headers"]
    )
    assert text.json()["status"] == "ready"


async def test_auto_extract_runs_on_upload(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    await _upload(client, owner["headers"], project["id"], "note.txt", b"mail bob@corp.io")
    # No explicit POST /extract: the background task must have extracted already.
    listing = await client.get(f"/api/v1/projects/{project['id']}/files", headers=owner["headers"])
    file_id = listing.json()["items"][0]["id"]
    text = await client.get(
        f"/api/v1/projects/{project['id']}/files/{file_id}/text", headers=owner["headers"]
    )
    body = text.json()
    assert body["status"] == "ready"
    assert "[EMAIL_1]" in body["text"]


async def test_auto_extract_respects_char_limit(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    app.state.settings.extract_max_chars = 40
    project = await create_project(client, owner["headers"])
    await _upload(client, owner["headers"], project["id"], "note.txt", b"x" * 200)
    listing = await client.get(f"/api/v1/projects/{project['id']}/files", headers=owner["headers"])
    file_id = listing.json()["items"][0]["id"]
    text = await client.get(
        f"/api/v1/projects/{project['id']}/files/{file_id}/text", headers=owner["headers"]
    )
    body = text.json()
    assert body["status"] == "ready"
    assert len(body["text"]) == 40
    assert body["meta"]["truncated"] is True


async def test_no_temp_extract_file_left_behind(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    await _upload(client, owner["headers"], project["id"], "note.txt", b"no temp files")
    listing = await client.get(f"/api/v1/projects/{project['id']}/files", headers=owner["headers"])
    file_id = listing.json()["items"][0]["id"]
    await client.get(
        f"/api/v1/projects/{project['id']}/files/{file_id}/text", headers=owner["headers"]
    )
    project_dir = Path(ws) / owner["user"]["id"] / project["id"]
    leftovers = [p for p in project_dir.rglob("*") if p.suffix == ".json"]
    assert leftovers == []
