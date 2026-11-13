"""Minimal isolated code runner (HTTP) used by the backend agent sandbox.

This is a *separate service container* (see docker-compose `sandbox`): the
backend posts a short Python script over an internal-only network, this service
runs it in an isolated subprocess (``-I -X utf8``, temp cwd, rlimits, timeout)
and returns stdout/stderr/exit code. Because the container itself is locked down
(``--network internal``, read-only rootfs, non-root, memory/cpu limits), a
runaway or hostile script is contained: it cannot reach the internet or the
backend's secrets, and an OOM only kills this container.

Intentionally dependency-free (stdlib only) so the image stays small and the
attack surface minimal. Protocol: POST /run {"code": str, "timeout_seconds": int}
-> {"status","exit_code","stdout","stderr","duration_ms","timed_out","truncated"}.
GET /health -> {"status":"ok"}.
"""

from __future__ import annotations

import json
import os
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
MAX_CONCURRENT = 1  # enforced by the container's memory limit + single worker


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


def run_code(code: str, timeout_seconds: int) -> dict:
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
    with tempfile.TemporaryDirectory(prefix="runner-") as workdir:
        script_path = Path(workdir) / "script.py"
        script_path.write_text(code, encoding="utf-8")
        env = _child_env()
        env["TMPDIR"] = env["TMP"] = env["TEMP"] = workdir
        started = time.monotonic()
        try:
            completed = subprocess.run(
                [sys.executable, "-I", "-X", "utf8", str(script_path)],
                cwd=workdir,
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


class _Handler(BaseHTTPRequestHandler):
    server_version = "SynchroSandbox/1"

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        if self.path == "/health":
            self._send(200, {"status": "ok"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        if self.path != "/run":
            self._send(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_SOURCE_BYTES + 1024:
            self._send(413, {"error": "invalid body size"})
            return
        try:
            payload = json.loads(self.rfile.read(length))
            code = payload.get("code")
            timeout_seconds = int(payload.get("timeout_seconds", DEFAULT_TIMEOUT))
            if not isinstance(code, str) or not code.strip():
                raise ValueError("code is required")
        except (ValueError, TypeError) as exc:
            self._send(400, {"error": str(exc)})
            return
        self._send(200, run_code(code, timeout_seconds))

    def log_message(self, fmt: str, *args: object) -> None:  # keep logs quiet-ish
        sys.stderr.write("runner: " + (fmt % args) + "\n")


def main() -> None:
    port = int(os.environ.get("SANDBOX_PORT", "8090"))
    server = ThreadingHTTPServer(("0.0.0.0", port), _Handler)
    sys.stderr.write(f"synchro sandbox runner on :{port}\n")
    server.serve_forever()


if __name__ == "__main__":
    main()
