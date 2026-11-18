"""Project git mirror: status, commit, log over the project's file tree."""

from __future__ import annotations

import shutil

import httpx
import pytest


async def _create_project(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post("/api/v1/projects", json={"name": "Git project"}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def _upload(client: httpx.AsyncClient, headers: dict, project_id: str) -> None:
    response = await client.post(
        f"/api/v1/projects/{project_id}/files",
        files={"file": ("readme.txt", b"hello world", "text/plain")},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text


async def test_git_remote_is_optional_and_token_hidden(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await _create_project(client, owner["headers"])
    base = f"/api/v1/projects/{project['id']}/git/remote"

    bad = await client.put(
        base,
        json={"url": "https://evil.example/repo", "token": "x"},
        headers=owner["headers"],
    )
    assert bad.status_code == 422

    connected = await client.put(
        base,
        json={"url": "https://github.com/owner/repo", "token": "ghp_secret"},
        headers=owner["headers"],
    )
    assert connected.status_code == 200, connected.text
    body = connected.json()
    assert body["connected"] is True
    assert body["provider"] == "github"
    assert body["url"].endswith("/owner/repo.git")
    assert "token" not in body

    info = await client.get(base, headers=owner["headers"])
    assert info.json()["connected"] is True
    assert "token" not in info.json()

    off = await client.delete(base, headers=owner["headers"])
    assert off.json()["connected"] is False


async def test_project_git_status_commit_log(client: httpx.AsyncClient, owner: dict) -> None:
    if shutil.which("git") is None:
        pytest.skip("git is not installed on this machine")
    project = await _create_project(client, owner["headers"])
    await _upload(client, owner["headers"], project["id"])

    status = await client.get(
        f"/api/v1/projects/{project['id']}/git/status", headers=owner["headers"]
    )
    assert status.status_code == 200
    assert status.json()["initialized"] is True
    assert "readme.txt" in status.json()["files"]

    commit = await client.post(
        f"/api/v1/projects/{project['id']}/git/commit",
        json={"message": "initial"},
        headers=owner["headers"],
    )
    assert commit.status_code == 200, commit.text
    assert commit.json()["committed"] is True

    clean = await client.get(
        f"/api/v1/projects/{project['id']}/git/status", headers=owner["headers"]
    )
    assert clean.json()["files"].strip() == ""

    log = await client.get(f"/api/v1/projects/{project['id']}/git/log", headers=owner["headers"])
    assert log.status_code == 200
    entries = log.json()["items"]
    assert len(entries) == 1
    assert entries[0]["subject"] == "initial"
