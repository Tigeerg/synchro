from __future__ import annotations

import os
import sqlite3
import sys
import uuid
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from alembic import command
from app.core.config import get_settings
from app.services.agents import apply_task_result
from tests.conftest import register_second_user

BACKEND_DIR = Path(__file__).resolve().parents[1]
USER_ID = "a" * 32


def _hello(device_key: str) -> dict:
    return {"type": "hello", "protocol_version": 1, "device_key": device_key, "name": "desktop"}


async def _create_device(
    client: httpx.AsyncClient, owner: dict, name: str = "Agent"
) -> tuple[str, str]:
    resp = await client.post("/api/v1/devices", json={"name": name}, headers=owner["headers"])
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body["device"]["id"], body["key"]


# --- WebSocket handshake ------------------------------------------------


# TestClient's in-process WebSocket portal deadlocks on Windows and also hangs
# under the GitHub Actions sandbox (observed: a 120 s pytest-timeout). The agent
# handshake is covered by a real end-to-end run, so skip it in CI as well.
_skip_windows_ws = pytest.mark.skipif(
    sys.platform == "win32" or os.environ.get("CI", "").lower() == "true",
    reason="TestClient WebSocket is unstable in this environment",
)


@_skip_windows_ws
def test_hello_ok_returns_device_id(app, owner) -> None:
    with TestClient(app) as tc:
        resp = tc.post("/api/v1/devices", json={"name": "Agent"}, headers=owner["headers"])
        assert resp.status_code == 201, resp.text
        body = resp.json()
        device_id, key = body["device"]["id"], body["key"]
        with tc.websocket_connect("/api/v1/agent/ws") as ws:
            ws.send_json(_hello(key))
            data = ws.receive_json()
            assert data["type"] == "hello_ok"
            assert data["protocol_version"] == 1
            assert data["device_id"] == str(device_id)


@_skip_windows_ws
def test_invalid_device_key_closes_4401(app) -> None:
    with TestClient(app) as tc:
        with tc.websocket_connect("/api/v1/agent/ws") as ws:
            ws.send_json(_hello("sk_sync_this_is_not_a_real_key"))
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == 4401


@_skip_windows_ws
def test_revoked_device_key_closes_4401(app, owner) -> None:
    with TestClient(app) as tc:
        resp = tc.post("/api/v1/devices", json={"name": "Agent"}, headers=owner["headers"])
        assert resp.status_code == 201, resp.text
        body = resp.json()
        device_id, key = body["device"]["id"], body["key"]
        revoked = tc.delete(f"/api/v1/devices/{device_id}", headers=owner["headers"])
        assert revoked.status_code == 204
        with tc.websocket_connect("/api/v1/agent/ws") as ws:
            ws.send_json(_hello(key))
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == 4401


# --- Create-task validation ---------------------------------------------


async def test_create_task_rejects_empty_argv(client, owner) -> None:
    device_id, _ = await _create_device(client, owner)
    resp = await client.post(
        "/api/v1/agent/tasks", json={"device_id": device_id, "argv": []}, headers=owner["headers"]
    )
    assert resp.status_code == 422


async def test_create_task_rejects_timeout_out_of_range(client, owner) -> None:
    device_id, _ = await _create_device(client, owner)
    for timeout in (0, 601):
        resp = await client.post(
            "/api/v1/agent/tasks",
            json={"device_id": device_id, "argv": ["ls"], "timeout_seconds": timeout},
            headers=owner["headers"],
        )
        assert resp.status_code == 422


async def test_create_task_rejects_bad_cwd(client, owner) -> None:
    device_id, _ = await _create_device(client, owner)
    for cwd in ("/abs/path", "C:\\abs", "..", "../etc", "a/../b"):
        resp = await client.post(
            "/api/v1/agent/tasks",
            json={"device_id": device_id, "argv": ["ls"], "cwd": cwd},
            headers=owner["headers"],
        )
        assert resp.status_code == 422, cwd


async def test_create_task_on_other_users_device_is_404(client, owner) -> None:
    device_id, _ = await _create_device(client, owner)
    other = await register_second_user(client)
    resp = await client.post(
        "/api/v1/agent/tasks",
        json={"device_id": device_id, "argv": ["ls"]},
        headers=other["headers"],
    )
    assert resp.status_code == 404


# --- Create / list / get (no live connection -> queued) -----------------


async def test_create_and_list_and_get_task(client, owner) -> None:
    device_id, _ = await _create_device(client, owner)
    created = await client.post(
        "/api/v1/agent/tasks",
        json={
            "device_id": device_id,
            "argv": ["git", "status"],
            "cwd": "sub/dir",
            "timeout_seconds": 30,
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "queued"
    assert body["argv"] == ["git", "status"]
    assert body["cwd"] == "sub/dir"
    assert body["timeout_seconds"] == 30
    assert body["device_id"] == str(device_id)

    listing = await client.get("/api/v1/agent/tasks", headers=owner["headers"])
    assert listing.status_code == 200
    assert len(listing.json()["items"]) == 1

    filtered = await client.get(
        f"/api/v1/agent/tasks?device_id={device_id}", headers=owner["headers"]
    )
    assert len(filtered.json()["items"]) == 1

    one = await client.get(f"/api/v1/agent/tasks/{body['id']}", headers=owner["headers"])
    assert one.status_code == 200
    assert one.json()["id"] == body["id"]


async def test_get_other_users_task_is_404(client, owner) -> None:
    device_id, _ = await _create_device(client, owner)
    created = await client.post(
        "/api/v1/agent/tasks",
        json={"device_id": device_id, "argv": ["ls"]},
        headers=owner["headers"],
    )
    task_id = created.json()["id"]
    other = await register_second_user(client)
    resp = await client.get(f"/api/v1/agent/tasks/{task_id}", headers=other["headers"])
    assert resp.status_code == 404


# --- task_result through the service -------------------------------------


async def test_task_result_updates_status_and_output(app, client, owner) -> None:
    device_id, _ = await _create_device(client, owner)
    created = await client.post(
        "/api/v1/agent/tasks",
        json={"device_id": device_id, "argv": ["echo", "hi"]},
        headers=owner["headers"],
    )
    task_id = uuid.UUID(created.json()["id"])

    factory = app.state.db.session_factory
    async with factory() as session:
        await apply_task_result(
            session,
            task_id,
            status="ok",
            exit_code=0,
            output="hello world",
            error=None,
        )

    one = await client.get(f"/api/v1/agent/tasks/{task_id}", headers=owner["headers"])
    body = one.json()
    assert body["status"] == "ok"
    assert body["exit_code"] == 0
    assert body["output"] == "hello world"
    assert body["error"] is None


# --- Migration -----------------------------------------------------------


def test_0021_agent_tasks_upgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "agent_tasks.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    device_id = "b" * 32
    try:
        config = Config(str(BACKEND_DIR / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        command.upgrade(config, "0020_attachment_message")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "agent@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO device_keys "
                "(id, user_id, name, key_prefix, key_hash, created_at) "
                "VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)",
                (device_id, USER_ID, "desktop", "sk_sync_test_123", "0" * 64),
            )
            connection.commit()

        command.upgrade(config, "0021_agent_tasks")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            connection.execute(
                "INSERT INTO agent_tasks (id, user_id, device_id, argv) VALUES (?, ?, ?, ?)",
                ("c" * 32, USER_ID, device_id, '["ls"]'),
            )
            connection.commit()
            row = connection.execute(
                "SELECT kind, timeout_seconds, status FROM agent_tasks"
            ).fetchone()
            indexes = {row[1] for row in connection.execute("PRAGMA index_list(agent_tasks)")}

        assert "agent_tasks" in tables
        assert row[0] == "run"
        assert row[1] == 60
        assert row[2] == "queued"
        assert "ix_agent_tasks_user_id" in indexes
        assert "ix_agent_tasks_device_id" in indexes
        assert "ix_agent_tasks_status" in indexes

        command.downgrade(config, "0020_attachment_message")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
        assert "agent_tasks" not in tables
    finally:
        get_settings.cache_clear()


async def test_cancel_queued_task(client, owner) -> None:
    device_id, _ = await _create_device(client, owner)
    created = await client.post(
        "/api/v1/agent/tasks",
        json={"device_id": device_id, "argv": ["sleep", "10"]},
        headers=owner["headers"],
    )
    task_id = created.json()["id"]
    resp = await client.post(f"/api/v1/agent/tasks/{task_id}/cancel", headers=owner["headers"])
    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelled"
