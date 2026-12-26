"""Isolated execution sandbox for the assistant's ``run_python`` skill.

Runs user-supplied Python in a *separate* process (``python -I -m
app.services.code_sandbox``) so a bad script cannot corrupt the API process.
The interpreter is isolated (``-I``: no site, no user-site, no PYTHONPATH), the
environment is scrubbed of secrets, the working directory is a fresh temp dir, and
POSIX resource limits cap CPU, memory, file size and process count.

This is the A1 step of the agent mode (see docs/design/step-3.2-agent-mode-design.md).
It reduces risk substantially but does NOT provide full network/filesystem
isolation; that needs a dedicated locked-down runner container (step A3).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

_MAX_DEFAULT_TIMEOUT = 5
_MAX_TIMEOUT = 30
_MAX_OUTPUT_BYTES = 16 * 1024
_MAX_SOURCE_BYTES = 20_000
# Memory cap for the child (address space). Enough for simple scripts, small
# enough that a runaway allocation dies quickly instead of swapping the VDS.
_MEMORY_LIMIT_BYTES = 256 * 1024 * 1024
_FSIZE_LIMIT_BYTES = 1024 * 1024
# Per-chat sandbox workspace quotas (prevent a chat from filling the disk).
_MAX_WORKSPACE_FILE_BYTES = 512 * 1024
_MAX_WORKSPACE_TOTAL_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class SandboxLimits:
    timeout_seconds: int = _MAX_DEFAULT_TIMEOUT


def _child_env() -> dict[str, str]:
    """Minimal environment: only PATH and LANG, never SYNCHRO_/tokens/DB creds."""
    env = {}
    for key in ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "TEMP", "TMP"):
        value = os.environ.get(key)
        if value is not None:
            env[key] = value
    # Force UTF-8 I/O in the child so Cyrillic output is not mangled by the OS
    # code page (cp1251 on Windows). These are not secrets.
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _preexec_limits() -> None:  # pragma: no cover - runs in the child on POSIX
    """Apply POSIX rlimits in the child process (best-effort; no-op on Windows)."""
    try:
        import resource
    except ImportError:  # Windows has no resource module
        return
    for name, limit in (
        ("RLIMIT_CPU", max(1, _MAX_TIMEOUT)),
        ("RLIMIT_AS", _MEMORY_LIMIT_BYTES),
        ("RLIMIT_FSIZE", _FSIZE_LIMIT_BYTES),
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
    truncated = len(data) > _MAX_OUTPUT_BYTES
    chunk = data[:_MAX_OUTPUT_BYTES]
    return chunk.decode("utf-8", errors="replace"), truncated


def run_python(
    code: str,
    limits: SandboxLimits | None = None,
    runner_url: str = "",
    workspace: str = "",
) -> dict:
    """Execute ``code`` via the isolated runner container when configured.

    When ``runner_url`` is set (production compose points it at the sandbox
    service), the code runs in that locked-down container over HTTP. Otherwise it
    runs in a local isolated subprocess (dev/tests). ``workspace`` (a per-chat id)
    makes the code run inside that chat's scratch dir and lets it read files the
    assistant wrote earlier.
    """
    timeout = (limits or SandboxLimits()).timeout_seconds
    timeout = max(1, min(timeout, _MAX_TIMEOUT))
    if runner_url.strip():
        return _run_remote(code, timeout, runner_url.strip(), workspace)
    return _run_local(code, timeout, workspace)


def _post(runner_url: str, route: str, payload: dict, timeout: float) -> dict:
    import httpx

    url = runner_url.rstrip("/") + route
    response = httpx.post(url, json=payload, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("runner returned a non-object")
    return data


def _run_remote(code: str, timeout: int, runner_url: str, workspace: str = "") -> dict:
    """POST the script to the isolated runner container and return its result."""
    import httpx

    body: dict = {"code": code, "timeout_seconds": timeout}
    if workspace:
        body["workspace"] = workspace
    try:
        return _post(runner_url, "/run", body, timeout + 5)
    except (httpx.HTTPError, ValueError) as exc:
        return {
            "status": "failed",
            "exit_code": None,
            "stdout": "",
            "stderr": f"песочница недоступна: {exc}",
            "duration_ms": 0,
            "timed_out": False,
            "truncated": False,
        }


def write_workspace_file(workspace: str, path: str, content: str, runner_url: str = "") -> dict:
    """Write a file into the chat's sandbox workspace (runner or local temp dir).

    Enforces per-file and per-workspace size quotas so a single chat cannot
    exhaust disk (the runner applies its own limits in production).
    """
    size = len(content.encode("utf-8"))
    if size > _MAX_WORKSPACE_FILE_BYTES:
        return {"status": "failed", "error": "файл слишком большой для песочницы"}
    if runner_url.strip():
        import httpx

        try:
            return _post(
                runner_url.strip(),
                "/write",
                {"workspace": workspace, "path": path, "content": content},
                15,
            )
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "failed", "error": f"песочница недоступна: {exc}"}
    base = _local_workspace(workspace)
    try:
        target = _resolve_inside(base, path)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    existing = target.stat().st_size if target.is_file() else 0
    total = sum(item.stat().st_size for item in base.rglob("*") if item.is_file())
    if total - existing + size > _MAX_WORKSPACE_TOTAL_BYTES:
        return {"status": "failed", "error": "превышена квота рабочей папки песочницы"}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {"status": "ok", "path": path, "bytes": size}


def read_workspace_file(workspace: str, path: str, runner_url: str = "") -> dict:
    """Read a file from the chat's sandbox workspace (runner or local temp dir)."""
    if runner_url.strip():
        import httpx

        try:
            return _post(runner_url.strip(), "/read", {"workspace": workspace, "path": path}, 15)
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "failed", "error": f"песочница недоступна: {exc}"}
    try:
        target = _resolve_inside(_local_workspace(workspace), path)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    if not target.is_file():
        return {"status": "failed", "error": "файл не найден"}
    data = target.read_bytes()[: 64 * 1024]
    return {
        "status": "ok",
        "path": path,
        "content": data.decode("utf-8", errors="replace"),
        "truncated": len(data) >= 64 * 1024,
    }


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


_ALLOWED_EXEC = frozenset({"git", "pytest", "python", "npm"})
_EXACT_ARGS = {
    ("python", "-m", "compileall", "-q", "."),
    ("npm", "run", "build"),
    ("npm", "test"),
}
_GIT_SUBCOMMANDS = frozenset(
    {"status", "diff", "log", "add", "commit", "init", "rev-parse", "ls-files", "show", "branch"}
)


def validate_workspace_command(command: list[str]) -> str | None:
    """Return an error message when an argv array is not allowed, else None.

    Pure validation shared by ``run_workspace_command`` and project hooks; the
    same rules are mirrored by the isolated runner container.
    """
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(item, str) and item for item in command)
    ):
        return "command must be a non-empty list of strings"
    if command[0] not in _ALLOWED_EXEC:
        return "command not allowed"
    if command[0] == "git":
        if _git_subcommand(command[1:]) not in _GIT_SUBCOMMANDS:
            return "git subcommand not allowed"
    elif command[0] == "pytest":
        for arg in command[1:]:
            if arg.startswith("-"):
                if arg not in {"-q", "-x", "--maxfail=1", "--tb=short"}:
                    return "pytest flag not allowed"
            elif ".." in arg or arg.startswith("/") or ":" in arg:
                return "pytest path must stay in the workspace"
    elif command[0] in {"python", "npm"} and tuple(command) not in _EXACT_ARGS:
        return "command arguments not allowed"
    return None


def run_workspace_command(
    workspace: str,
    command: list[str],
    runner_url: str = "",
    timeout_seconds: int = 20,
) -> dict:
    """Run an allowlisted command (git/pytest) inside the chat's workspace.

    Mirrors the runner's strict allowlist locally; never uses a shell, so no
    injection is possible. Used by the code-mode git/test skills.
    """
    validation_error = validate_workspace_command(command)
    if validation_error:
        return {"status": "failed", "error": validation_error}
    if runner_url.strip():
        import httpx

        try:
            return _post(
                runner_url.strip(),
                "/exec",
                {"workspace": workspace, "command": command, "timeout_seconds": timeout_seconds},
                timeout_seconds + 5,
            )
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "failed", "error": f"песочница недоступна: {exc}"}
    import subprocess

    base = _local_workspace(workspace)
    env = {
        key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if key in os.environ
    }
    try:
        completed = subprocess.run(
            command,
            cwd=str(base),
            env=env,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except FileNotFoundError:
        return {"status": "failed", "error": f"команда не установлена: {command[0]}"}
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "exit_code": None, "stdout": "", "stderr": "таймаут"}
    return {
        "status": "ok" if completed.returncode == 0 else "failed",
        "exit_code": completed.returncode,
        "stdout": completed.stdout.decode("utf-8", "replace")[:_MAX_OUTPUT_BYTES],
        "stderr": completed.stderr.decode("utf-8", "replace")[:_MAX_OUTPUT_BYTES],
    }


def _local_workspace(workspace: str) -> Path:
    base = Path(tempfile.gettempdir()) / "synchro-ws" / _workspace_component(workspace)
    base.mkdir(parents=True, exist_ok=True)
    return base


def _local_snapshots(workspace: str) -> Path:
    root = (
        Path(tempfile.gettempdir()) / "synchro-ws" / f"{_workspace_component(workspace)}.snapshots"
    )
    root.mkdir(parents=True, exist_ok=True)
    return root


def _checkpoint_name(name: str) -> str:
    cleaned = "".join(ch for ch in (name or "") if ch.isalnum() or ch in "-_")[:64]
    return cleaned or str(int(time.time()))


def create_checkpoint(workspace: str, name: str = "", runner_url: str = "") -> dict:
    """Snapshot the chat's sandbox workspace (shadow checkpoint, no git needed)."""
    checkpoint = _checkpoint_name(name)
    if runner_url.strip():
        import httpx

        try:
            return _post(
                runner_url.strip(),
                "/snapshot",
                {"workspace": workspace, "name": checkpoint},
                30,
            )
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "failed", "error": f"песочница недоступна: {exc}"}
    base = _local_workspace(workspace)
    root = _local_snapshots(workspace)
    target = root / checkpoint
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(base, target)
    # Keep history bounded: auto-checkpoints can be frequent.
    _prune_snapshots(root, keep=20)
    files = sum(1 for item in target.rglob("*") if item.is_file())
    return {"status": "ok", "name": checkpoint, "files": files}


def _prune_snapshots(root: Path, keep: int) -> None:
    try:
        dirs = sorted(
            (item for item in root.iterdir() if item.is_dir()),
            key=lambda item: item.stat().st_mtime,
        )
    except OSError:
        return
    for stale in dirs[:-keep] if len(dirs) > keep else []:
        shutil.rmtree(stale, ignore_errors=True)


def list_checkpoints(workspace: str, runner_url: str = "") -> dict:
    """List shadow checkpoints of the chat's sandbox workspace."""
    if runner_url.strip():
        import httpx

        try:
            return _post(runner_url.strip(), "/snapshots", {"workspace": workspace}, 15)
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "failed", "error": f"песочница недоступна: {exc}"}
    root = _local_snapshots(workspace)
    items = sorted((item.name for item in root.iterdir() if item.is_dir()), reverse=True)
    return {"status": "ok", "items": [{"name": name} for name in items]}


def restore_checkpoint(workspace: str, name: str, runner_url: str = "") -> dict:
    """Replace the workspace contents with a saved checkpoint (destructive)."""
    checkpoint = _checkpoint_name(name)
    if runner_url.strip():
        import httpx

        try:
            return _post(
                runner_url.strip(),
                "/restore-snapshot",
                {"workspace": workspace, "name": checkpoint},
                30,
            )
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "failed", "error": f"песочница недоступна: {exc}"}
    base = _local_workspace(workspace)
    source = _local_snapshots(workspace) / checkpoint
    if not source.is_dir():
        return {"status": "failed", "error": "чекпоинт не найден"}
    for item in base.iterdir():
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()
    for item in source.iterdir():
        if item.is_dir():
            shutil.copytree(item, base / item.name)
        else:
            shutil.copyfile(item, base / item.name)
    return {"status": "ok", "name": checkpoint}


def _workspace_component(workspace: str) -> str:
    return "".join(ch for ch in workspace if ch.isalnum() or ch in "-_") or "default"


def cleanup_workspace(workspace: str, runner_url: str = "") -> None:
    """Delete a chat's sandbox workspace (files + scratch dir). Best effort."""
    if runner_url.strip():
        try:
            _post(runner_url.strip(), "/cleanup", {"workspace": workspace}, 10)
        except Exception:  # noqa: BLE001 - cleanup must never raise
            return
        return
    base = Path(tempfile.gettempdir()) / "synchro-ws" / _workspace_component(workspace)
    shutil.rmtree(base, ignore_errors=True)


def _safe_rel(path: str) -> Path:
    candidate = Path(path.replace("\\", "/"))
    if candidate.is_absolute() or any(part == ".." for part in candidate.parts):
        raise ValueError("path escapes the workspace")
    return candidate


def _resolve_inside(base: Path, path: str) -> Path:
    """Resolve ``path`` under ``base`` and refuse escapes through symlinks."""
    rel = _safe_rel(path)
    base_resolved = base.resolve()
    target = (base_resolved / rel).resolve()
    if target != base_resolved and base_resolved not in target.parents:
        raise ValueError("path escapes the workspace (symlink)")
    return target


def _run_local(code: str, timeout: int, workspace: str = "") -> dict:
    if len(code.encode("utf-8")) > _MAX_SOURCE_BYTES:
        return {
            "status": "failed",
            "exit_code": None,
            "stdout": "",
            "stderr": "скрипт превышает лимит размера",
            "duration_ms": 0,
            "timed_out": False,
            "truncated": False,
        }

    with tempfile.TemporaryDirectory(prefix="synchro-sandbox-") as workdir:
        script_path = Path(workdir) / "script.py"
        prelude = "import sys as _sys, os as _os; _sys.path.insert(0, _os.getcwd())\n"
        script_path.write_text(prelude + code, encoding="utf-8")
        env = _child_env()
        env["TMPDIR"] = workdir
        env["TMP"] = workdir
        env["TEMP"] = workdir
        run_cwd = str(_local_workspace(workspace)) if workspace else workdir

        started = time.monotonic()
        runner = Path(__file__).resolve()
        try:
            completed = subprocess.run(
                [sys.executable, "-I", "-X", "utf8", str(runner), str(script_path)],
                cwd=run_cwd,
                env=env,
                capture_output=True,
                timeout=timeout,
                check=False,
                preexec_fn=_preexec_limits if os.name == "posix" else None,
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


def main() -> None:
    """Child entry: argv[1] is the script path; run it inside this isolated process."""
    script_path = Path(sys.argv[1])
    code = script_path.read_text(encoding="utf-8")
    namespace: dict[str, object] = {"__name__": "__main__", "__file__": str(script_path)}
    try:
        exec(compile(code, str(script_path), "exec"), namespace)  # noqa: S102 - isolated child
    except SystemExit as exc:  # allow sys.exit(code)
        raise SystemExit(exc.code) from None
    except BaseException:  # report any failure with a traceback, exit non-zero
        import traceback

        traceback.print_exc()
        raise SystemExit(1) from None
    print()


if __name__ == "__main__":  # pragma: no cover - exercised via subprocess
    main()
