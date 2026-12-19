from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import time
import types
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.services.diagnostics import (
    _safe_read,
    build_snapshot,
    build_worker_warning,
    load_service_log,
)
from app.services.errors import NotFoundError, ValidationError
from app.services.worker_limits import get_worker_stats, reset_worker_stats, worker_slot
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
            "cpu_count": 4,
            "cpu_percent": 42.5,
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
        "/api/v1/admin/diagnostics/history",
        "/api/v1/admin/diagnostics/bundle",
        "/api/v1/admin/diagnostics/logs/backend",
        "/api/v1/admin/diagnostics/workers",
    ):
        response = await client.get(path, headers=second["headers"])
        assert response.status_code == 403, path
    anonymous = await client.get("/api/v1/admin/diagnostics/workers")
    assert anonymous.status_code == 401


async def test_workers_diagnostics_snapshot_and_limit_warning(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    reset_worker_stats()
    app.state.settings.parser_max_concurrency = 1
    app.state.settings.parser_mem_limit = 512 * 1024 * 1024
    app.state.settings.parser_queue_timeout_seconds = 7.5
    try:
        response = await client.get("/api/v1/admin/diagnostics/workers", headers=owner["headers"])
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["limit"] == 1
        assert body["memory_limit_mb"] == 512
        assert body["queue_timeout_seconds"] == 7.5
        assert body["active"] == 0
        assert body["waiting"] == 0
        assert body["peak_active"] == 0
        assert body["peak_waiting"] == 0
        assert body["total"] == 0
        assert body["rejected"] == 0
        assert body["failed"] == 0
        assert body["warning"] is None
        assert body["at"]

        async with worker_slot(app.state.settings, kind="test"):
            busy = await client.get("/api/v1/admin/diagnostics/workers", headers=owner["headers"])
        assert busy.status_code == 200, busy.text
        busy_body = busy.json()
        assert busy_body["active"] == 1
        assert busy_body["peak_active"] == 1
        assert busy_body["warning"]

        after = await client.get("/api/v1/admin/diagnostics/workers", headers=owner["headers"])
        assert after.json()["active"] == 0
    finally:
        reset_worker_stats()
        app.state.settings.parser_max_concurrency = 2
        app.state.settings.parser_mem_limit = 768 * 1024 * 1024
        app.state.settings.parser_queue_timeout_seconds = 10.0


def test_build_worker_warning_thresholds() -> None:
    base = {"limit": 2, "active": 0, "waiting": 0}
    assert build_worker_warning(base) is None
    assert build_worker_warning({**base, "active": 2}) is not None
    assert build_worker_warning({**base, "waiting": 2}) is not None
    assert build_worker_warning({**base, "active": 1}) is None
    stats = get_worker_stats(Settings(environment="test", parser_max_concurrency=2))
    assert set(stats) >= {"limit", "active", "waiting", "rejected"}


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
    assert body["host"]["cpu_count"] == 4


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


def _load_host_script() -> types.ModuleType:
    script = Path(__file__).resolve().parents[2] / "scripts" / "diagnostics_snapshot.py"
    spec = importlib.util.spec_from_file_location("diag_host", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_host_main_rotates_old_logs_before_writing_fresh(tmp_path: Path) -> None:
    host = _load_host_script()
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    for svc, content in (
        ("backend", "old-backend-line"),
        ("web", "old-web-line"),
        ("caddy", "old-caddy-line"),
    ):
        (logs_dir / f"{svc}.log").write_text(content, encoding="utf-8")

    # Run offline and deterministically: every external command is stubbed out.
    host.run = lambda cmd, cwd=None: ""
    # main() reads sys.argv[1] before the env var; force argv to a single element
    # so the target below comes from SYNCHRO_DIAGNOSTICS_DIR and nothing leaks out.
    saved_argv = sys.argv
    os.environ["SYNCHRO_DIAGNOSTICS_DIR"] = str(tmp_path)
    try:
        sys.argv = saved_argv[:1]
        rc = host.main()
    finally:
        sys.argv = saved_argv
        os.environ.pop("SYNCHRO_DIAGNOSTICS_DIR", None)
    assert rc == 0
    assert (tmp_path / "stats.json").is_file()

    # Fresh logs must sit in logs/, old content must have moved out first.
    for svc in ("backend", "web", "caddy"):
        current = logs_dir / f"{svc}.log"
        assert current.is_file(), f"{svc}.log should exist in logs/"
        assert "old-backend-line" not in current.read_text()

    previous_text = "".join(p.read_text() for p in (logs_dir / "previous").glob("*.log"))
    assert previous_text, "rotated logs should exist in logs/previous/"
    assert "old-backend-line" in previous_text
    assert "old-web-line" in previous_text
    assert "old-caddy-line" in previous_text


def test_host_rotate_prunes_older_than_retention(tmp_path: Path) -> None:
    host = _load_host_script()
    logs_dir = tmp_path / "logs"
    previous = logs_dir / "previous"
    previous.mkdir(parents=True)

    stale = previous / "backend-20260101-000000.log"
    stale.write_text("ancient", encoding="utf-8")
    stale_ts = time.time() - host.RETENTION_DAYS * 24 * 3600 - 60
    os.utime(stale, (stale_ts, stale_ts))
    host.rotate(logs_dir)
    assert not stale.exists()

    recent = previous / "backend-20261101-000000.log"
    recent.write_text("recent", encoding="utf-8")
    os.utime(recent, (time.time() - 60, time.time() - 60))
    host.rotate(logs_dir)
    assert recent.exists()


def make_sample(t: datetime, **over: float) -> dict:
    data: dict = {
        "t": t.isoformat().replace("+00:00", "Z"),
        "load1": 0.0,
        "load5": 0.0,
        "load15": 0.0,
        "cpu_count": 4,
        "cpu_percent": 0.0,
        "memory_percent": 0.0,
        "swap_percent": 0.0,
        "disk_percent": 0.0,
        "container_cpu_max": 0.0,
    }
    data.update(over)
    return data


def seed_history(dir_path: Path, samples: list[dict]) -> None:
    (dir_path / "logs").mkdir(exist_ok=True)
    lines = "\n".join(json.dumps(s, separators=(",", ":")) for s in samples)
    (dir_path / "history.jsonl").write_text(lines + "\n", encoding="utf-8")


async def test_history_ranges_validation(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    configure(app, tmp_path)
    for hours in (0, -1, 169, 1000):
        r = await client.get(
            f"/api/v1/admin/diagnostics/history?hours={hours}", headers=owner["headers"]
        )
        assert r.status_code == 422, hours
    for points in (5, 9, 1001, 5000):
        r = await client.get(
            f"/api/v1/admin/diagnostics/history?points={points}", headers=owner["headers"]
        )
        assert r.status_code == 422, points
    for hours, points in ((1, 10), (24, 240), (168, 1000)):
        r = await client.get(
            f"/api/v1/admin/diagnostics/history?hours={hours}&points={points}",
            headers=owner["headers"],
        )
        assert r.status_code == 200, r.text


async def test_history_empty_returns_zero_peaks(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    configure(app, tmp_path)
    response = await client.get("/api/v1/admin/diagnostics/history", headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["samples"] == []
    assert body["peaks"] == {
        "load1": 0,
        "load5": 0,
        "load15": 0,
        "cpu_percent": 0,
        "memory_percent": 0,
        "disk_percent": 0,
        "container_cpu_max": 0,
    }


async def test_history_broken_lines_are_skipped(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    good = make_sample(datetime.now(UTC) - timedelta(minutes=1), load1=2.5)
    broken = ["{ not json", "not-a-json", '{"t": "bad-date", "load1": "x"}']
    seed_history(tmp_path, [broken[0], good, broken[1], broken[2]])
    configure(app, tmp_path)
    response = await client.get(
        "/api/v1/admin/diagnostics/history?hours=24", headers=owner["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["samples"]) == 1
    assert body["samples"][0]["load1"] == 2.5
    assert body["peaks"]["load1"] == 2.5


async def test_history_peaks_over_period(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    now = datetime.now(UTC)
    seed_history(
        tmp_path,
        [
            make_sample(now - timedelta(minutes=2), load1=1.0, memory_percent=30.0),
            make_sample(now - timedelta(minutes=1), load1=5.0, disk_percent=70.0),
            make_sample(now, load1=3.0, container_cpu_max=99.0),
        ],
    )
    configure(app, tmp_path)
    response = await client.get(
        "/api/v1/admin/diagnostics/history?hours=1&points=100", headers=owner["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["peaks"]["load1"] == 5.0
    assert body["peaks"]["memory_percent"] == 30.0
    assert body["peaks"]["disk_percent"] == 70.0
    assert body["peaks"]["container_cpu_max"] == 99.0
    assert len(body["samples"]) == 3


async def test_history_downsample_keeps_bucket_max(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    now = datetime.now(UTC)
    samples = [make_sample(now - timedelta(minutes=i), load1=1.0) for i in range(25)]
    samples[5] = make_sample(now - timedelta(minutes=5), load1=1.0, container_cpu_max=99.0)
    seed_history(tmp_path, samples)
    configure(app, tmp_path)
    response = await client.get(
        "/api/v1/admin/diagnostics/history?hours=1&points=10", headers=owner["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["samples"]) <= 10
    assert body["peaks"]["container_cpu_max"] == 99.0
    assert any(s["container_cpu_max"] == 99.0 for s in body["samples"])


def test_build_history_confined_to_history_file(tmp_path: Path) -> None:
    from app.services.diagnostics import build_history

    # A stray file in the tree must never be read; only history.jsonl is used.
    (tmp_path / "logs").mkdir()
    (tmp_path / "other.jsonl").write_text("garbage", encoding="utf-8")
    result = build_history(str(tmp_path), 24, 100)
    assert result.samples == []
    assert result.peaks.container_cpu_max == 0.0


def test_snapshot_host_carries_cpu_percent(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "stats.json").write_text(json.dumps(make_stats()), encoding="utf-8")
    snapshot = build_snapshot(str(tmp_path), 120)
    assert snapshot.host.cpu_percent == 42.5


def test_host_stats_json_includes_cpu_percent() -> None:
    host = _load_host_script()
    host_data = {"cpu_count": 4, "cpu_percent": 12.3, "load": [0.0, 0.0, 0.0]}
    out = host.stats_json(host_data, [], {}, {})
    assert out["host"]["cpu_percent"] == 12.3


def test_read_cpu_percent_from_synthetic_proc_stat() -> None:
    host = _load_host_script()

    # Sample 1: total=250 (user 150), idle=100.
    # Sample 2: total=450 (user 300), idle=150.
    # delta total=200, idle delta=50, busy=150 -> 75%.
    first = "cpu  150 0 0 100 0 0 0 0 0 0\ncpu0 ...\n"
    second = "cpu  300 0 0 150 0 0 0 0 0 0\ncpu0 ...\n"
    calls = {"n": 0}

    def fake_raw(path: str) -> str:
        calls["n"] += 1
        return first if calls["n"] == 1 else second

    host._proc = fake_raw
    assert host.read_cpu_percent() == 75.0
    assert calls["n"] == 2


def test_read_cpu_percent_clamps_to_range() -> None:
    host = _load_host_script()

    # Two identical samples -> zero deltas -> busy 0% (also under 100%).
    host._proc = lambda path: "cpu  100 0 300 250 40 0 0 0 0 0\n"
    assert host.read_cpu_percent() == 0.0

    # Negative-ish sample (idle grows more than total) is clamped to a floor of 0.
    first = "cpu  200 0 0 200 0 0 0 0 0 0\n"  # total=400, idle=200
    second = "cpu  150 0 0 260 0 0 0 0 0 0\n"  # total=410, idle=260 -> idle delta 60 > total 10
    host._proc = lambda path: first
    host._proc = lambda path: second if path.endswith("b") else first
    x = [first, second]
    host._proc = lambda path: x.pop(0)
    assert host.read_cpu_percent() == 0.0


def test_read_cpu_percent_falls_back_on_unreadable() -> None:
    host = _load_host_script()
    host._proc = lambda path: ""
    assert host.read_cpu_percent() == 0.0


def test_append_history_includes_cpu_percent(tmp_path: Path) -> None:
    host = _load_host_script()
    root = tmp_path / "diag"
    root.mkdir(parents=True)
    host.atomic_write(root / "history.jsonl", "")
    host_data = {
        "load": [0.1, 0.2, 0.3],
        "cpu_count": 4,
        "cpu_percent": 33.3,
        "memory": {"used_bytes": 1, "total_bytes": 2, "swap_used_bytes": 0, "swap_total_bytes": 1},
        "disk": {"use_percent": "50", "used_bytes": 1, "total_bytes": 2},
    }
    host.append_history(root, host_data, [])
    line = (root / "history.jsonl").read_text(encoding="utf-8").strip()
    sample = json.loads(line)
    assert sample["cpu_percent"] == 33.3


async def test_history_peaks_cpu_percent(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    now = datetime.now(UTC)
    seed_history(
        tmp_path,
        [
            make_sample(now - timedelta(minutes=2), cpu_percent=10.0),
            make_sample(now - timedelta(minutes=1), cpu_percent=88.5),
            make_sample(now, cpu_percent=20.0),
        ],
    )
    configure(app, tmp_path)
    response = await client.get(
        "/api/v1/admin/diagnostics/history?hours=1&points=100", headers=owner["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["peaks"]["cpu_percent"] == 88.5


async def test_history_old_samples_without_cpu_percent_default_to_zero(
    client: httpx.AsyncClient, owner: dict, app, tmp_path
) -> None:
    now = datetime.now(UTC)
    old = make_sample(now - timedelta(minutes=1))
    old.pop("cpu_percent")
    seed_history(
        tmp_path,
        [
            old,
            make_sample(now, cpu_percent=55.0),
        ],
    )
    configure(app, tmp_path)
    response = await client.get(
        "/api/v1/admin/diagnostics/history?hours=1&points=100", headers=owner["headers"]
    )
    assert response.status_code == 200, response.text
    samples = response.json()["samples"]
    assert len(samples) == 2
    by_cpu = {s["cpu_percent"]: s for s in samples}
    assert 55.0 in by_cpu
    assert by_cpu[0.0]["load1"] == old["load1"]
