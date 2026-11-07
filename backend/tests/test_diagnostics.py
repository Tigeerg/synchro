from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.services.diagnostics import _safe_read, build_snapshot, load_service_log
from app.services.errors import NotFoundError, ValidationError
from tests.conftest import register_second_user

SECRET_NEEDLE = "hunter2-hidden-secret-value"
API_KEY_NEEDLE = "sk-0123456789abcdef-secret-key"
SYNCHRO_NEEDLE = "super-secret-synchro-env-value-42"
HEX_NEEDLE = "abcdef0123456789abcdef0123456789abcdef0123456789abcdef01"


def make_stats(collected_at: str | None = None) -> dict:
    data = {
        "collected_at": collected_at or datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "host": {
            "uptime_seconds": 100.0,
            "load": [0.1, 0.2, 0.3],
            "memory": {
                "total_bytes": 1024,
                "used_bytes": 512,
                "available_bytes": 512,
                "swap_total_bytes": 256,
                "swap_used_bytes": 0,
            },
            "disk": {
                "total_bytes": 2048,
                "used_bytes": 256,
                "available_bytes": 1792,
                "use_percent": "12.5",
            },
        },
        "containers": [
            {"name": "backend", "cpu_percent": 1.0, "memory": "10.0MiB", "state": "running"}
        ],
        "app": {"version": "0.16.0", "migration": "0011", "provider": "mock"},
        "db": {"size_bytes": 4096, "users": 1, "conversations": 2, "messages": 3},
    }
    return data


def seed_diagnostics(dir_path: Path, *, stale: bool = False, count: int = 5) -> None:
    (dir_path / "logs").mkdir(parents=True, exist_ok=True)
    collected = datetime.now(UTC) - timedelta(minutes=30) if stale else datetime.now(UTC)
    (dir_path / "stats.json").write_text(
        json.dumps(make_stats(collected.isoformat().replace("+00:00", "Z"))),
        encoding="utf-8",
    )
    secret_lines = (
        f"password={SECRET_NEEDLE}\n"
        f"api_key={API_KEY_NEEDLE}\n"
        f"Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload0123456789value\n"
        f"SYNCHRO_AI_API_KEY={SYNCHRO_NEEDLE}\n"
        f"long {HEX_NEEDLE} blob\n"
    )
    for name in ("backend.log", "web.log", "caddy.log"):
        body = secret_lines
        if name == "backend.log":
            body = "".join(f"line {i}\n" for i in range(1, count + 1)) + secret_lines
        (dir_path / "logs" / name).write_text(body, encoding="utf-8")


def configure(app, dir_path: Path) -> None:
    app.state.settings.diagnostics_dir = str(dir_path)


async def test_diagnostics_requires_owner(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    seed_diagnostics(tmp_path)
    configure(app, tmp_path)
    second = await register_second_user(client)
    for path in (
        "/api/v1/admin/diagnostics",
        "/api/v1/admin/diagnostics/bundle",
        "/api/v1/admin/diagnostics/logs/backend",
    ):
        response = await client.get(path, headers=second["headers"])
        assert response.status_code == 403, path


async def test_missing_directory_returns_clear_error(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    configure(app, tmp_path / "does-not-exist")
    response = await client.get("/api/v1/admin/diagnostics", headers=owner["headers"])
    assert response.status_code == 404, response.text
    assert "diagnostics" in response.json()["detail"].lower()


async def test_missing_snapshot_returns_404(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    configure(app, tmp_path)
    response = await client.get("/api/v1/admin/diagnostics", headers=owner["headers"])
    assert response.status_code == 404, response.text


async def test_owner_sees_snapshot(client: httpx.AsyncClient, owner: dict, app, tmp_path) -> None:
    seed_diagnostics(tmp_path)
    configure(app, tmp_path)
    response = await client.get("/api/v1/admin/diagnostics", headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stale"] is False
    assert body["app"]["version"] == "0.16.0"
    assert body["db"] == {"size_bytes": 4096, "users": 1, "conversations": 2, "messages": 3}
    assert body["containers"][0]["name"] == "backend"
    assert body["host"]["memory"]["total_bytes"] == 1024
    assert body["host"]["memory"]["swap_total_bytes"] == 256
    assert body["host"]["disk"]["total_bytes"] == 2048
    assert body["host"]["disk"]["use_percent"] == "12.5"


async def test_stale_snapshot_is_marked(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    seed_diagnostics(tmp_path, stale=True)
    configure(app, tmp_path)
    response = await client.get("/api/v1/admin/diagnostics", headers=owner["headers"])
    assert response.status_code == 200, response.text
    assert response.json()["stale"] is True


async def test_logs_return_requested_tail(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    (tmp_path / "logs").mkdir(parents=True)
    (tmp_path / "stats.json").write_text(json.dumps(make_stats()), encoding="utf-8")
    (tmp_path / "logs" / "backend.log").write_text(
        "".join(f"line {i}\n" for i in range(1, 201)), encoding="utf-8"
    )
    configure(app, tmp_path)
    response = await client.get(
        "/api/v1/admin/diagnostics/logs/backend?lines=50", headers=owner["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["service"] == "backend"
    lines = body["text"].splitlines()
    assert len(lines) == 50
    assert lines[0] == "line 151"
    assert lines[-1] == "line 200"


async def test_logs_redact_secrets(client: httpx.AsyncClient, owner: dict, app, tmp_path) -> None:
    seed_diagnostics(tmp_path)
    configure(app, tmp_path)
    response = await client.get("/api/v1/admin/diagnostics/logs/backend", headers=owner["headers"])
    assert response.status_code == 200, response.text
    text = response.json()["text"]
    assert SECRET_NEEDLE not in text
    assert API_KEY_NEEDLE not in text
    assert SYNCHRO_NEEDLE not in text
    assert HEX_NEEDLE not in text


async def test_logs_invalid_service_returns_404(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    seed_diagnostics(tmp_path)
    configure(app, tmp_path)
    for service in ("db", "redis", "other"):
        response = await client.get(
            f"/api/v1/admin/diagnostics/logs/{service}", headers=owner["headers"]
        )
        assert response.status_code == 404, service


async def test_logs_lines_out_of_range_returns_422(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    seed_diagnostics(tmp_path)
    configure(app, tmp_path)
    for lines in (5, 9, 1001, 5000):
        response = await client.get(
            f"/api/v1/admin/diagnostics/logs/backend?lines={lines}",
            headers=owner["headers"],
        )
        assert response.status_code == 422, lines


async def test_missing_log_file_returns_404(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "stats.json").write_text(json.dumps(make_stats()), encoding="utf-8")
    configure(app, tmp_path)
    response = await client.get("/api/v1/admin/diagnostics/logs/caddy", headers=owner["headers"])
    assert response.status_code == 404, response.text


async def test_bundle_has_manifest_and_logs_without_secrets(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    seed_diagnostics(tmp_path, count=20)
    configure(app, tmp_path)
    response = await client.get("/api/v1/admin/diagnostics/bundle", headers=owner["headers"])
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/zip")
    assert "attachment" in response.headers["content-disposition"]

    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())
    assert "stats.json" in names
    assert "manifest.json" in names
    assert {"logs/backend.log", "logs/web.log", "logs/caddy.log"} <= names

    raw = response.content
    assert SECRET_NEEDLE.encode() not in raw
    assert API_KEY_NEEDLE.encode() not in raw
    assert SYNCHRO_NEEDLE.encode() not in raw
    assert HEX_NEEDLE.encode() not in raw

    manifest = json.loads(archive.read("manifest.json"))
    assert {entry["name"] for entry in manifest["files"]} == {
        "logs/backend.log",
        "logs/web.log",
        "logs/caddy.log",
    }
    stats = json.loads(archive.read("stats.json"))
    assert stats["app"]["version"] == "0.16.0"


def test_redact_recognises_keyword_variants() -> None:
    from app.services.diagnostics import redact_text

    text = (
        "password=hunter2 Authorization: Bearer abc.def.ghi "
        "secret: xyz client_secret=qwerty SYNCHRO_SECRETS_KEY=k && api-key=z"
    )
    out = redact_text(text)
    assert "hunter2" not in out
    assert "abc.def.ghi" not in out
    assert "xyz" not in out
    assert "qwerty" not in out
    assert "=z" not in out


def test_build_snapshot_rejects_path_traversal(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "stats.json").write_text(json.dumps(make_stats()), encoding="utf-8")
    with pytest.raises(NotFoundError):
        _safe_read(tmp_path.resolve(), "../outside.txt")
    with pytest.raises(NotFoundError):
        load_service_log(str(tmp_path), "../../etc/passwd", 10)


def test_build_snapshot_stale_flag_independent_of_route(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "stats.json").write_text(json.dumps(make_stats()), encoding="utf-8")
    now = datetime.now(UTC)
    fresh = build_snapshot(str(tmp_path), 120, now=now)
    assert fresh.stale is False
    old = build_snapshot(str(tmp_path), 120, now=now + timedelta(minutes=5))
    assert old.stale is True


def test_old_metric_names_are_rejected(tmp_path: Path) -> None:
    """Frontend + host contract uses *_bytes names; legacy total/used must fail loudly."""
    (tmp_path / "logs").mkdir()
    data = make_stats()
    data["host"]["memory"] = {
        "total": 1024,
        "used": 512,
        "available": 512,
        "swap_total": 256,
        "swap_used": 0,
    }
    data["host"]["disk"] = {"total": 2048, "used": 256}
    (tmp_path / "stats.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValidationError) as excinfo:
        build_snapshot(str(tmp_path), 120)
    assert "malformed" in str(excinfo.value)


async def test_malformed_stats_json_returns_422(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "stats.json").write_text("{ definitely not valid json", encoding="utf-8")
    configure(app, tmp_path)
    response = await client.get("/api/v1/admin/diagnostics", headers=owner["headers"])
    assert response.status_code == 422, response.text
    assert "malformed" in response.json()["detail"].lower()


async def test_incomplete_stats_json_returns_422(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    (tmp_path / "logs").mkdir()
    data = make_stats()
    del data["host"]["memory"]
    (tmp_path / "stats.json").write_text(json.dumps(data), encoding="utf-8")
    configure(app, tmp_path)
    response = await client.get("/api/v1/admin/diagnostics", headers=owner["headers"])
    assert response.status_code == 422, response.text
    assert "malformed" in response.json()["detail"].lower()


def test_redact_masks_bare_base64url_token() -> None:
    from app.services.diagnostics import redact_text

    needle = "abcDEFghijKLmnopQRSTuvwxyz012345_6789-ABCDEFG"  # 43 URL-safe chars
    out = redact_text(f"session {needle} end; plain='hello'; short=abc12345")
    assert needle not in out
    assert "hello" in out
    assert "abc12345" in out
