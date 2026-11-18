"""Minimal isolated code runner (HTTP) used by the backend agent sandbox.

This is a *separate service container* (see docker-compose `sandbox`): the
backend posts a short Python script over an internal-only network, this service
runs it in an isolated subprocess (``-I -X utf8``, temp cwd, rlimits, timeout)
and returns stdout/stderr/exit code. Because the container itself is locked down
(internal-only network, read-only rootfs, non-root, memory/cpu limits), a
runaway or hostile script is contained: it cannot reach the internet or the
backend's secrets, and an OOM only kills this container.

Step A4 adds a per-chat *workspace* (a scratch dir under /tmp) so the assistant
can write a file, run it, read the output and iterate. Workspaces are bounded
(file count/size) and paths cannot escape them.

Intentionally dependency-free (stdlib only). Endpoints:
  GET  /health                       -> {"status":"ok"}
  POST /run    {code, timeout_seconds, workspace?}
  POST /write  {workspace, path, content}
  POST /read   {workspace, path}
  POST /reset  {workspace}
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_SOURCE_BYTES = 20_000
MAX_OUTPUT_BYTES = 16 * 1024
DEFAULT_TIMEOUT = 5
MAX_TIMEOUT = 30
MEMORY_LIMIT_BYTES = 192 * 1024 * 1024
FSIZE_LIMIT_BYTES = 1024 * 1024

# Per-workspace limits (scratch space for one chat).
WORKSPACE_ROOT = Path(os.environ.get("SANDBOX_WORKSPACE_ROOT", "/tmp/ws"))
SNAPSHOT_ROOT = WORKSPACE_ROOT / "_snapshots"
MAX_FILES = 50
MAX_FILE_BYTES = 512 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024
MAX_READ_BYTES = 64 * 1024
# Snapshots live next to workspaces; cap a single snapshot and the total so they
# cannot exhaust the (small) tmpfs and take every chat down with them.
MAX_SNAPSHOT_BYTES = 32 * 1024 * 1024
MAX_SNAPSHOT_TOTAL_BYTES = 48 * 1024 * 1024
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


def _child_env() -> dict[str, str]:
    env = {}
    for key in ("PATH", "LANG"):
        value = os.environ.get(key)
        if value is not None:
            env[key] = value
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _preexec_limits() -> None:  # pragma: no cover - child only, POSIX
    try:
        import resource
    except ImportError:
        return
    for name, limit in (
        ("RLIMIT_CPU", MAX_TIMEOUT),
        ("RLIMIT_AS", MEMORY_LIMIT_BYTES),
        ("RLIMIT_FSIZE", FSIZE_LIMIT_BYTES),
        ("RLIMIT_NPROC", 0),
    ):
        res = getattr(resource, name, None)
        if res is None:
            continue
        try:
            resource.setrlimit(res, (limit, limit))
        except (ValueError, OSError):
            pass


def _truncate(data: bytes) -> tuple[str, bool]:
    truncated = len(data) > MAX_OUTPUT_BYTES
    return data[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace"), truncated


def _with_cwd_on_path(code: str) -> str:
    """Let a script import modules from its working dir (isolated ``-I`` drops it).

    Required for the A4 loop: write ``m.py`` into the workspace, then ``import m``.
    """
    prelude = "import sys as _sys, os as _os; _sys.path.insert(0, _os.getcwd())\n"
    return prelude + code


def _workspace_dir(workspace: str) -> Path:
    """Return (creating) the scratch dir for a valid workspace id."""
    if not isinstance(workspace, str) or not _SAFE_ID.match(workspace):
        raise ValueError("invalid workspace id")
    path = WORKSPACE_ROOT / workspace
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_target(workspace_dir: Path, rel_path: str) -> Path:
    """Resolve a workspace-relative path, rejecting traversal/absolute escapes."""
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValueError("path is required")
    root = os.path.realpath(workspace_dir)
    candidate = os.path.realpath(os.path.join(root, rel_path))
    if os.path.commonpath([root, candidate]) != root:
        raise ValueError("path escapes the workspace")
    return Path(candidate)


def _workspace_usage(workspace_dir: Path) -> tuple[int, int]:
    files = 0
    total = 0
    for item in workspace_dir.rglob("*"):
        if item.is_file():
            files += 1
            total += item.stat().st_size
    return files, total


def write_file(workspace: str, rel_path: str, content: str) -> dict:
    workspace_dir = _workspace_dir(workspace)
    target = _safe_target(workspace_dir, rel_path)
    data = content.encode("utf-8") if isinstance(content, str) else b""
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"file exceeds {MAX_FILE_BYTES} bytes")
    files, total = _workspace_usage(workspace_dir)
    existing = target.stat().st_size if target.is_file() else 0
    if files + (0 if target.is_file() else 1) > MAX_FILES:
        raise ValueError(f"too many files (max {MAX_FILES})")
    if total - existing + len(data) > MAX_TOTAL_BYTES:
        raise ValueError("workspace size limit exceeded")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    rel = os.path.relpath(target, os.path.realpath(workspace_dir)).replace("\\", "/")
    return {"status": "ok", "path": rel, "bytes": len(data)}


def read_file(workspace: str, rel_path: str) -> dict:
    workspace_dir = _workspace_dir(workspace)
    target = _safe_target(workspace_dir, rel_path)
    if not target.is_file():
        raise FileNotFoundError("file not found")
    data = target.read_bytes()
    truncated = len(data) > MAX_READ_BYTES
    text = data[:MAX_READ_BYTES].decode("utf-8", errors="replace")
    return {"status": "ok", "path": rel_path, "content": text, "truncated": truncated}


def reset_workspace(workspace: str) -> dict:
    if not isinstance(workspace, str) or not _SAFE_ID.match(workspace):
        raise ValueError("invalid workspace id")
    path = WORKSPACE_ROOT / workspace
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    snapshots = SNAPSHOT_ROOT / workspace
    if snapshots.exists():
        shutil.rmtree(snapshots, ignore_errors=True)
    return {"status": "ok"}


def _snapshot_name(name: object) -> str:
    cleaned = "".join(ch for ch in str(name or "") if ch.isalnum() or ch in "-_")[:64]
    return cleaned or str(int(time.time()))


def _tree_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def snapshot_workspace(workspace: str, name: object) -> dict:
    """Copy the workspace into a shadow checkpoint (no git; 3.4 C1)."""
    workspace_dir = _workspace_dir(workspace)
    if _tree_size(workspace_dir) > MAX_SNAPSHOT_BYTES:
        raise ValueError("workspace is too large to snapshot")
    root = SNAPSHOT_ROOT / workspace
    target = root / _snapshot_name(name)
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(workspace_dir, target)
    # Keep at most 20 checkpoints and stay under the total size budget.
    siblings = sorted(
        (item for item in root.iterdir() if item.is_dir()),
        key=lambda item: item.stat().st_mtime,
    )
    for stale in siblings[:-20] if len(siblings) > 20 else []:
        shutil.rmtree(stale, ignore_errors=True)
    siblings = sorted(
        (item for item in root.iterdir() if item.is_dir()),
        key=lambda item: item.stat().st_mtime,
    )
    total = 0
    for item in reversed(siblings):
        size = _tree_size(item)
        if total + size > MAX_SNAPSHOT_TOTAL_BYTES:
            shutil.rmtree(item, ignore_errors=True)
            continue
        total += size
    files = sum(1 for item in target.rglob("*") if item.is_file())
    return {"status": "ok", "name": target.name, "files": files}


def list_snapshots(workspace: str) -> dict:
    if not isinstance(workspace, str) or not _SAFE_ID.match(workspace):
        raise ValueError("invalid workspace id")
    root = SNAPSHOT_ROOT / workspace
    items = sorted((item.name for item in root.iterdir() if item.is_dir()), reverse=True) if root.exists() else []
    return {"status": "ok", "items": [{"name": name} for name in items]}


def restore_snapshot(workspace: str, name: object) -> dict:
    workspace_dir = _workspace_dir(workspace)
    source = SNAPSHOT_ROOT / workspace / _snapshot_name(name)
    if not source.is_dir():
        raise FileNotFoundError("checkpoint not found")
    for item in workspace_dir.iterdir():
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink()
    for item in source.iterdir():
        if item.is_dir():
            shutil.copytree(item, workspace_dir / item.name)
        else:
            shutil.copyfile(item, workspace_dir / item.name)
    return {"status": "ok", "name": source.name}


def _git_subcommand(args: list[str]) -> str | None:
    """First git subcommand, skipping global options and their values (-c <v>)."""
    skip_next = False
    for item in args:
        if skip_next:
            skip_next = False
            continue
        if item in {"-c", "-C", "--git-dir", "--work-tree"}:
            skip_next = True
            continue
        if item.startswith("-"):
            continue
        return item
    return None


ALLOWED_EXEC = frozenset({"git", "pytest", "python", "npm"})
# Exact argument vectors permitted for the interpreter/toolchain executables.
EXACT_ARGS = {
    ("python", "-m", "compileall", "-q", "."),
    ("npm", "run", "build"),
    ("npm", "test"),
}
GIT_SUBCOMMANDS = frozenset(
    {"status", "diff", "log", "add", "commit", "init", "rev-parse", "ls-files", "show", "branch"}
)


def _exec_limits() -> None:  # pragma: no cover - POSIX child only
    """CPU/memory/file caps for an allowlisted command (no NPROC: git may fork)."""
    try:
        import resource
    except ImportError:
        return
    for name, limit in (
        ("RLIMIT_CPU", max(1, MAX_TIMEOUT)),
        ("RLIMIT_AS", MEMORY_LIMIT_BYTES * 2),
        ("RLIMIT_FSIZE", FSIZE_LIMIT_BYTES),
    ):
        res = getattr(resource, name, None)
        if res is None:
            continue
        try:
            resource.setrlimit(res, (limit, limit))
        except (ValueError, OSError):
            pass


def run_command(workspace: str, command: object, timeout_seconds: int = 20) -> dict:
    """Run an allowlisted command (git/pytest) in the workspace, no shell.

    Only exact executables and git subcommands in allowlists are accepted, so
    the endpoint cannot be used to run arbitrary programs or shell.
    """
    if not isinstance(command, list) or not command:
        raise ValueError("command must be a non-empty list")
    exe = str(command[0])
    if exe not in ALLOWED_EXEC:
        raise ValueError("command not allowed")
    args = [str(item) for item in command[1:]]
    if exe == "git":
        if _git_subcommand(args) not in GIT_SUBCOMMANDS:
            raise ValueError("git subcommand not allowed")
    elif exe == "pytest":
        for arg in args:
            if arg.startswith("-"):
                if arg not in {"-q", "-x", "--maxfail=1", "--tb=short"}:
                    raise ValueError("pytest flag not allowed")
            elif ".." in arg or arg.startswith("/") or ":" in arg:
                raise ValueError("pytest path must stay in the workspace")
    elif exe in {"python", "npm"}:
        if tuple([exe, *args]) not in EXACT_ARGS:
            raise ValueError("command arguments not allowed")
    workspace_dir = _workspace_dir(workspace)
    timeout = max(1, min(int(timeout_seconds or 20), MAX_TIMEOUT * 2))
    env = _child_env()
    try:
        completed = subprocess.run(
            [exe, *args],
            cwd=str(workspace_dir),
            env=env,
            capture_output=True,
            timeout=timeout,
            check=False,
            preexec_fn=_exec_limits if os.name == "posix" else None,
        )
    except FileNotFoundError as exc:
        raise ValueError(f"command not installed: {exe}") from exc
    except subprocess.TimeoutExpired as exc:
        stdout, _ = _truncate(exc.stdout or b"")
        stderr, _ = _truncate(exc.stderr or b"")
        return {
            "status": "timeout",
            "exit_code": None,
            "stdout": stdout,
            "stderr": stderr or f"превышен таймаут {timeout} с",
        }
    stdout, out_trunc = _truncate(completed.stdout)
    stderr, err_trunc = _truncate(completed.stderr)
    return {
        "status": "ok" if completed.returncode == 0 else "failed",
        "exit_code": completed.returncode,
        "stdout": stdout,
        "stderr": stderr,
        "truncated": out_trunc or err_trunc,
    }


_ISOLATION_MODE: str | None = None


def isolation_mode() -> str:
    """Filesystem isolation for chat code: "bwrap" when usable, else "degraded".

    ``bwrap`` runs each script in its own mount/pid/net namespace with only the
    chat's workspace visible (other workspaces are masked). When unprivileged
    user namespaces are unavailable we fall back to the shared runner (existing
    behaviour) and report it explicitly in /health rather than hiding it.
    """
    global _ISOLATION_MODE
    if _ISOLATION_MODE is not None:
        return _ISOLATION_MODE
    if shutil.which("bwrap") is None:
        _ISOLATION_MODE = "degraded"
        return _ISOLATION_MODE
    try:
        probe = subprocess.run(
            [
                "bwrap",
                "--unshare-all",
                "--die-with-parent",
                "--ro-bind",
                "/",
                "/",
                "true",
            ],
            capture_output=True,
            timeout=5,
            check=False,
        )
        _ISOLATION_MODE = "bwrap" if probe.returncode == 0 else "degraded"
    except (OSError, subprocess.SubprocessError):
        _ISOLATION_MODE = "degraded"
    return _ISOLATION_MODE


def run_code(code: str, timeout_seconds: int, workspace: str | None = None) -> dict:
    if len(code.encode("utf-8")) > MAX_SOURCE_BYTES:
        return {
            "status": "failed",
            "exit_code": None,
            "stdout": "",
            "stderr": "скрипт превышает лимит размера",
            "duration_ms": 0,
            "timed_out": False,
            "truncated": False,
        }
    timeout = max(1, min(int(timeout_seconds or DEFAULT_TIMEOUT), MAX_TIMEOUT))

    use_bwrap = bool(workspace) and isolation_mode() == "bwrap"

    with tempfile.TemporaryDirectory(prefix="runner-") as workdir:
        run_dir = _workspace_dir(workspace) if workspace else Path(workdir)
        run_script_dir: Path | None = None
        if use_bwrap:
            run_script_dir = run_dir / ".run"
            run_script_dir.mkdir(parents=True, exist_ok=True)
            script_path = run_script_dir / "script.py"
        else:
            script_path = Path(workdir) / "script.py"
        script_path.write_text(_with_cwd_on_path(code), encoding="utf-8")
        env = _child_env()
        if use_bwrap:
            # Only the chat's workspace is visible; /tmp is a private tmpfs so
            # other chats' workspaces cannot be reached by absolute path.
            env["TMPDIR"] = env["TMP"] = env["TEMP"] = "/tmp"
            command = [
                "bwrap",
                "--unshare-all",
                "--die-with-parent",
                "--ro-bind",
                "/",
                "/",
                "--tmpfs",
                "/tmp",
                "--proc",
                "/proc",
                "--dev",
                "/dev",
                "--bind",
                str(run_dir),
                "/ws",
                "--chdir",
                "/ws",
                sys.executable,
                "-I",
                "-X",
                "utf8",
                "/ws/.run/script.py",
            ]
            cwd = None
            preexec = _exec_limits if os.name == "posix" else None
        else:
            env["TMPDIR"] = env["TMP"] = env["TEMP"] = workdir
            command = [sys.executable, "-I", "-X", "utf8", str(script_path)]
            cwd = str(run_dir)
            preexec = _preexec_limits if os.name == "posix" else None
        started = time.monotonic()
        try:
            completed = subprocess.run(
                command,
                cwd=cwd,
                env=env,
                capture_output=True,
                timeout=timeout,
                check=False,
                preexec_fn=preexec,
            )
        except subprocess.TimeoutExpired as exc:
            duration = int((time.monotonic() - started) * 1000)
            stdout, _ = _truncate(exc.stdout or b"")
            stderr, _ = _truncate(exc.stderr or b"")
            return {
                "status": "timeout",
                "exit_code": None,
                "stdout": stdout,
                "stderr": stderr or f"превышен таймаут {timeout} с",
                "duration_ms": duration,
                "timed_out": True,
                "truncated": False,
            }
        finally:
            if run_script_dir is not None:
                shutil.rmtree(run_script_dir, ignore_errors=True)
        duration = int((time.monotonic() - started) * 1000)
        stdout, out_trunc = _truncate(completed.stdout)
        stderr, err_trunc = _truncate(completed.stderr)
        return {
            "status": "ok" if completed.returncode == 0 else "failed",
            "exit_code": completed.returncode,
            "stdout": stdout,
            "stderr": stderr,
            "duration_ms": duration,
            "timed_out": False,
            "truncated": out_trunc or err_trunc,
        }


class _Handler(BaseHTTPRequestHandler):
    server_version = "SynchroSandbox/2"

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send(200, {"status": "ok", "isolation": isolation_mode()})
        else:
            self._send(404, {"error": "not found"})

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_FILE_BYTES + 4096:
            raise ValueError("invalid body size")
        payload = json.loads(self.rfile.read(length))
        if not isinstance(payload, dict):
            raise TypeError("body must be an object")
        return payload

    def do_POST(self) -> None:
        try:
            payload = self._read_json()
        except (ValueError, TypeError) as exc:
            self._send(400, {"error": str(exc)})
            return
        route = self.path
        try:
            if route == "/run":
                code = payload.get("code")
                if not isinstance(code, str) or not code.strip():
                    raise ValueError("code is required")
                workspace = payload.get("workspace")
                result = run_code(
                    code, payload.get("timeout_seconds", DEFAULT_TIMEOUT), workspace
                )
            elif route == "/write":
                result = write_file(
                    payload.get("workspace"),
                    payload.get("path"),
                    payload.get("content"),
                )
            elif route == "/read":
                result = read_file(payload.get("workspace"), payload.get("path"))
            elif route == "/reset" or route == "/cleanup":
                result = reset_workspace(payload.get("workspace"))
            elif route == "/snapshot":
                result = snapshot_workspace(
                    payload.get("workspace"), payload.get("name")
                )
            elif route == "/snapshots":
                result = list_snapshots(payload.get("workspace"))
            elif route == "/restore-snapshot":
                result = restore_snapshot(
                    payload.get("workspace"), payload.get("name")
                )
            elif route == "/exec":
                result = run_command(
                    payload.get("workspace"),
                    payload.get("command"),
                    payload.get("timeout_seconds", 20),
                )
            else:
                self._send(404, {"error": "not found"})
                return
        except FileNotFoundError as exc:
            self._send(404, {"error": str(exc)})
            return
        except (ValueError, TypeError) as exc:
            self._send(400, {"error": str(exc)})
            return
        self._send(200, result)

    def log_message(self, fmt: str, *args: object) -> None:  # keep logs quiet-ish
        sys.stderr.write("runner: " + (fmt % args) + "\n")


def main() -> None:
    port = int(os.environ.get("SANDBOX_PORT", "8090"))
    WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("0.0.0.0", port), _Handler)
    sys.stderr.write(f"synchro sandbox runner on :{port}\n")
    server.serve_forever()


if __name__ == "__main__":
    main()
