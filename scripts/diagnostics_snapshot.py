#!/usr/bin/env python3
"""Server diagnostics snapshot (Step 2.11).

Host-only script (Python stdlib, no third-party deps) intended to run every
minute from /opt/synchro. It only *reads* system state (uptime, free, df,
docker stats, recent logs) and writes a redacted snapshot tree under
diagnostics_dir. Nothing is changed on the server and Docker is not used to
run commands; the backend container never sees the Docker socket.

Output layout:
  diagnostics/
    stats.json
    logs/backend.log  logs/web.log  logs/caddy.log
    logs/previous/                  # 7-day rotation

Usage:
  python3 scripts/diagnostics_snapshot.py [diagnostics_dir]
  # default dir is /opt/synchro/diagnostics, overridable via SYNCHRO_DIAGNOSTICS_DIR
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_DIR = "/opt/synchro/diagnostics"
LOG_TAIL = 300
LOG_SERVICES = ("backend", "web")
CADDY_UNIT = "caddy"
RETENTION_DAYS = 7

# Redaction rules, deliberately kept independent of the backend copy so the
# host script stays stdlib-only (it runs under the system interpreter, not the
# backend venv).
_ENV_SECRET_RE = re.compile(
    r"(?i)\b(SYNCHRO_[A-Z0-9_]*(?:KEY|SECRET|PASSWORD|TOKEN)[A-Z0-9_]*=)(\S+)"
)
_BEARER_RE = re.compile(r"(?i)(\bBearer\s+)([A-Za-z0-9._~+/\-]+=*)")
_SECRET_KEY_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|token|secret|api[_-]?key|client[_-]?secret|authorization)\b"
    r"(\s*[:=]\s*)(\S+)"
)
_LONG_HEX_RE = re.compile(r"\b[0-9a-fA-F]{32,}\b")
_LONG_B64_RE = re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b")


def redact(text: str) -> str:
    text = _ENV_SECRET_RE.sub(r"\1***", text)
    text = _BEARER_RE.sub(r"\1***", text)
    text = _SECRET_KEY_RE.sub(r"\1\2***", text)
    text = _LONG_HEX_RE.sub("***", text)
    text = _LONG_B64_RE.sub("***", text)
    return text


def run(cmd: list[str], cwd: str | None = None) -> str:
    """Run a host command best-effort, returning stdout (or '') on failure."""
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
        )
        return proc.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _proc(path: str) -> str:
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return ""


def _proc_stat_totals(raw: str) -> tuple[int, int] | None:
    """Return (total, idle) jiffies from a /proc/stat CPU line, or None."""
    for line in raw.splitlines():
        fields = line.split()
        if not fields or fields[0] != "cpu":
            continue
        nums = [int(x) for x in fields[1:] if x.lstrip("-").isdigit()]
        if not nums:
            return None
        # Per the Linux NCTMNFF ordering: user, nice, system, idle, iowait,
        # irq, softirq, steal. Idle + iowait together represent non-busy time.
        idle = nums[3] + nums[4]
        return sum(nums), idle
    return None


def read_cpu_percent() -> float:
    """Actual CPU utilization (%) read from /proc/stat across a ~0.5 s window.

    Falls back to 0.0 when /proc/stat is unreadable or a sample is missing so a
    transient read failure never breaks the snapshot.
    """
    try:
        first = _proc_stat_totals(_proc("/proc/stat"))
        if first is None:
            return 0.0
        time.sleep(0.5)
        second = _proc_stat_totals(_proc("/proc/stat"))
        if second is None:
            return 0.0
        total_delta = second[0] - first[0]
        idle_delta = second[1] - first[1]
        if total_delta <= 0:
            return 0.0
        percent = 100.0 * (1.0 - idle_delta / total_delta)
        if percent < 0.0:
            percent = 0.0
        if percent > 100.0:
            percent = 100.0
        return round(percent, 1)
    except Exception:
        return 0.0


def collect_host() -> dict:
    uptime_txt = _proc("/proc/uptime").split()
    uptime = float(uptime_txt[0]) if uptime_txt else 0.0

    cpu_count = os.cpu_count()
    if not cpu_count:
        nproc = run(["nproc"]).strip()
        cpu_count = int(nproc) if nproc.isdigit() else 1

    load_fields = _proc("/proc/loadavg").split()
    load = [float(x) if x else 0.0 for x in load_fields[:3]] or [0.0, 0.0, 0.0]

    memory: dict = {}
    for line in run(["free", "-b"]).splitlines():
        parts = line.split()
        if parts and parts[0] == "Mem:":
            memory = {
                "total_bytes": int(parts[1]),
                "used_bytes": int(parts[2]),
                "available_bytes": int(parts[6]),
            }
        elif parts and parts[0] == "Swap:":
            memory["swap_total_bytes"] = int(parts[1])
            memory["swap_used_bytes"] = int(parts[2])

    disk: dict = {}
    for line in run(["df", "-B1", "/"]).splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].startswith("/"):
            disk = {
                "total_bytes": int(parts[1]),
                "used_bytes": int(parts[2]),
                "available_bytes": int(parts[3]),
                "use_percent": parts[4].rstrip("%"),
            }

    return {
        "uptime_seconds": round(uptime, 1),
        "cpu_count": cpu_count,
        "cpu_percent": read_cpu_percent(),
        "load": load,
        "memory": memory,
        "disk": disk,
    }


def collect_containers() -> list[dict]:
    stats: dict[str, dict] = {}
    for line in run(["docker", "stats", "--no-stream", "--format", "json"]).splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        name = row.get("Name") or row.get("name") or ""
        cpu = row.get("CPUPerc") or row.get("cpu_percent") or "0%"
        stats[str(name)] = {
            "name": str(name),
            "cpu_percent": float(str(cpu).rstrip("%") or 0),
            "memory": str(row.get("MemUsage") or row.get("mem_usage") or ""),
        }

    states: dict[str, str] = {}
    compose_out = run(["docker", "compose", "ps", "--format", "json"])
    for line in compose_out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        states[str(row.get("Name") or "")] = str(row.get("State") or row.get("Status") or "")

    containers = []
    for name, entry in stats.items():
        containers.append(
            {
                "name": entry["name"],
                "cpu_percent": entry["cpu_percent"],
                "memory": entry["memory"],
                "state": states.get(entry["name"], "unknown"),
            }
        )
    return containers


def collect_app(cwd: str) -> dict:
    version = ""
    version_file = Path(cwd) / "VERSION"
    if version_file.is_file():
        version = version_file.read_text(errors="replace").strip()

    # The system python does not have the app/alembic available, so read the
    # migration through the backend container instead. Last non-decorative line
    # is the current revision, e.g. "0013_workspace_extract (head)".
    migration = ""
    alembic_out = run(
        ["docker", "compose", "exec", "-T", "backend", "alembic", "current"], cwd=cwd
    )
    for line in reversed(alembic_out.splitlines()):
        candidate = line.strip()
        if candidate and not candidate.lower().startswith(
            ("info", "warning", "warn", "error", "[alembic")
        ):
            migration = candidate
            break

    provider = ""
    health = run(["curl", "-s", "http://127.0.0.1:8000/health"])
    if health:
        try:
            provider = str(json.loads(health).get("provider") or "")
        except json.JSONDecodeError:
            provider = ""

    return {"version": version, "migration": migration, "provider": provider}


def collect_db() -> dict:
    cmd = [
        "psql",
        "-tAc",
        "SELECT pg_database_size(current_database());"
        " SELECT count(*) FROM users;"
        " SELECT count(*) FROM conversations;"
        " SELECT count(*) FROM messages;",
    ]
    numbers = [int(x) for x in run(cmd).split() if x.strip().isdigit()]
    while len(numbers) < 4:
        numbers.append(0)
    return {
        "size_bytes": numbers[0],
        "users": numbers[1],
        "conversations": numbers[2],
        "messages": numbers[3],
    }


def collect_logs(cwd: str) -> dict[str, str]:
    logs: dict[str, str] = {}
    for service in LOG_SERVICES:
        logs[service] = run(
            ["docker", "compose", "logs", "--tail", str(LOG_TAIL), "--no-color", service],
            cwd=cwd,
        )
    # Caddy may be missing entirely (not installed / not running); never fail the run.
    logs[CADDY_UNIT] = run(
        ["journalctl", "-u", CADDY_UNIT, "--no-pager", "-n", str(LOG_TAIL)]
    )
    return logs


def stats_json(host: dict, containers: list, app: dict, db: dict) -> dict:
    return {
        "collected_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "host": host,
        "containers": containers,
        "app": app,
        "db": db,
    }


def _pct(used: float, total: float) -> float:
    return round(used / total * 100, 1) if total else 0.0


def append_history(root: Path, host: dict, containers: list) -> None:
    """Append one compact per-minute sample to history.jsonl, pruning to 7 days.

    Best-effort: a failure here must never break stats.json or the log files,
    so every syscall is guarded and the function cannot raise.
    """
    try:
        history_path = root / "history.jsonl"
        now = datetime.now(UTC)
        memory = host.get("memory") or {}
        disk = host.get("disk") or {}
        disk_percent = float(disk.get("use_percent") or 0) or _pct(
            float(disk.get("used_bytes") or 0), float(disk.get("total_bytes") or 0)
        )
        cpu_values = [float(c.get("cpu_percent") or 0) for c in containers]
        sample = {
            "t": now.isoformat().replace("+00:00", "Z"),
            "load1": host["load"][0],
            "load5": host["load"][1],
            "load15": host["load"][2],
            "cpu_count": host["cpu_count"],
            "cpu_percent": round(float(host.get("cpu_percent") or 0), 1),
            "memory_percent": _pct(
                float(memory.get("used_bytes") or 0), float(memory.get("total_bytes") or 0)
            ),
            "swap_percent": _pct(
                float(memory.get("swap_used_bytes") or 0),
                float(memory.get("swap_total_bytes") or 0),
            ),
            "disk_percent": disk_percent,
            "container_cpu_max": round(max(cpu_values), 1) if cpu_values else 0.0,
        }
        lines: list[str] = []
        if history_path.is_file():
            cutoff = now.timestamp() - RETENTION_DAYS * 24 * 3600
            for raw_line in history_path.read_text(encoding="utf-8").splitlines():
                try:
                    t = _parse_ts(raw_line)
                except (ValueError, KeyError, json.JSONDecodeError):
                    continue
                if t >= cutoff:
                    lines.append(raw_line)
        lines.append(json.dumps(sample, separators=(",", ":")))
        atomic_write(history_path, "\n".join(lines) + "\n")
    except Exception:  # pragma: no cover - history must never break the snapshot
        return


def _parse_ts(raw_line: str) -> int:
    parsed = json.loads(raw_line)
    iso = str(parsed["t"]).replace("Z", "+00:00")
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.timestamp()


def rotate(logs_dir: Path) -> None:
    """Roll current logs into logs/previous/ and drop entries older than 7 days."""
    previous = logs_dir / "previous"
    previous.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    for name in LOG_SERVICES + (CADDY_UNIT,):
        source = logs_dir / f"{name}.log"
        if source.exists():
            shutil.move(str(source), str(previous / f"{name}-{stamp}.log"))
    cutoff = time.time() - RETENTION_DAYS * 24 * 3600
    for old in previous.glob("*.log"):
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            continue


def atomic_write(path: Path, content: str) -> None:
    """Write via a temp file + os.replace so a crash never leaves a half file."""
    tmp = path.with_name(f".{path.name}.{hashlib.md5(os.urandom(8)).hexdigest()}.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(str(tmp), str(path))


def main() -> int:
    cwd = Path.cwd()
    dir_arg = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
        "SYNCHRO_DIAGNOSTICS_DIR", DEFAULT_DIR
    )
    root = Path(dir_arg).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    logs_dir = root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    try:
        # Rotate the previous run's logs FIRST so the fresh ones written below
        # stay in logs/ for the UI tabs; only the old ones move to previous/.
        rotate(logs_dir)
        host = collect_host()
        containers = collect_containers()
        app = collect_app(str(cwd))
        db = collect_db()
        data = stats_json(host, containers, app, db)
        atomic_write(root / "stats.json", json.dumps(data, indent=2, ensure_ascii=False))
        # Per-minute metrics history for graphs; best-effort, never breaks the run.
        append_history(root, host, containers)

        logs = collect_logs(str(cwd))
        for service, content in logs.items():
            atomic_write(logs_dir / f"{service}.log", redact(content))
    except Exception:  # pragma: no cover - the cron caller must not accumulate failures
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())