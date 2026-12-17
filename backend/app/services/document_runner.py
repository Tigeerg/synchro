"""Run document reading/editing in an isolated child interpreter.

Mirrors ``spreadsheet_runner``: the API process never parses untrusted DOCX zips
or PDFs itself. The child gets a timeout, POSIX resource limits and a
request/result JSON handshake; temporary files are created by the parent and
cleaned up.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from anyio import to_thread

from app.core.config import Settings
from app.services.document_tools import (
    DOC_MAX_OUTPUT_BYTES,
    DOC_READ_DEFAULT_LIMIT,
    DocumentTooLargeError,
    DocumentToolError,
)
from app.services.workspace_extract import _extractor_backend_dir, _posix_preexec

logger = logging.getLogger(__name__)


class DocumentProcessError(RuntimeError):
    """The worker crashed, timed out or returned an unreadable result."""


def _write_temp_json(payload: dict[str, Any]) -> Path:
    descriptor, raw_path = tempfile.mkstemp(prefix="synchro-doc-", suffix=".json")
    os.close(descriptor)
    path = Path(raw_path)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _unlink(path: Path | None) -> None:
    if path is None:
        return
    try:
        path.unlink()
    except OSError:
        pass


def _run_worker(request: dict[str, Any], settings: Settings) -> dict[str, Any]:
    request_path = _write_temp_json(request)
    result_descriptor, raw_result_path = tempfile.mkstemp(prefix="synchro-doc-out-", suffix=".json")
    os.close(result_descriptor)
    result_path = Path(raw_result_path)
    try:
        env = os.environ.copy()
        backend_dir = _extractor_backend_dir()
        if backend_dir is not None:
            existing = env.get("PYTHONPATH")
            env["PYTHONPATH"] = (
                str(backend_dir) if not existing else f"{backend_dir}{os.pathsep}{existing}"
            )
        preexec = _posix_preexec(settings) if os.name != "nt" else None
        worker_script = Path(__file__).with_name("document_tools.py")
        try:
            completed = subprocess.run(
                [
                    sys.executable,
                    str(worker_script),
                    str(request_path),
                    str(result_path),
                ],
                capture_output=True,
                timeout=settings.extract_timeout,
                preexec_fn=preexec,
                cwd=str(backend_dir) if backend_dir is not None else None,
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise DocumentProcessError("обработка документа превысила таймаут") from exc
        except OSError as exc:
            raise DocumentProcessError("не удалось запустить обработку документа") from exc
        if completed.returncode != 0:
            logger.warning("document_worker_exit", extra={"returncode": completed.returncode})
            raise DocumentProcessError("обработка документа завершилась ошибкой")
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DocumentProcessError("не удалось прочитать результат обработки") from exc
        if not isinstance(result, dict):
            raise DocumentProcessError("некорректный результат обработки")
        if result.get("status") != "ok":
            message = str(result.get("error") or "не удалось обработать документ")
            kind = result.get("kind")
            if kind == "too_large":
                raise DocumentTooLargeError(message)
            if kind == "invalid":
                raise DocumentToolError(message)
            raise DocumentProcessError(message)
        data = result.get("data")
        if not isinstance(data, dict):
            raise DocumentProcessError("некорректный результат обработки")
        return data
    finally:
        _unlink(request_path)
        _unlink(result_path)


def run_read_document(
    disk_path: Path,
    filename: str,
    settings: Settings,
    *,
    start: int = 0,
    limit: int = DOC_READ_DEFAULT_LIMIT,
    page: int | None = None,
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "mode": "read",
        "input_path": str(disk_path),
        "filename": filename,
        "start": start,
        "limit": limit,
        "page": page,
    }
    return _run_worker(request, settings)


def run_edit_document(
    source_path: Path,
    source_filename: str,
    ops: Any,
    settings: Settings,
) -> tuple[bytes, dict[str, Any]]:
    descriptor, raw_output = tempfile.mkstemp(
        prefix="synchro-doc-out-", suffix=Path(source_filename).suffix or ".bin"
    )
    os.close(descriptor)
    output_path = Path(raw_output)
    request: dict[str, Any] = {
        "mode": "edit",
        "input_path": str(source_path),
        "source_filename": source_filename,
        "ops": ops,
        "output_path": str(output_path),
    }
    try:
        summary = _run_worker(request, settings)
        if not output_path.is_file():
            raise DocumentProcessError("результат правки не записан")
        data = output_path.read_bytes()
        if len(data) > DOC_MAX_OUTPUT_BYTES:
            raise DocumentTooLargeError("результат документа превышает лимит размера")
        return data, summary
    finally:
        _unlink(output_path)


async def run_read_document_async(
    disk_path: Path,
    filename: str,
    settings: Settings,
    *,
    start: int = 0,
    limit: int = DOC_READ_DEFAULT_LIMIT,
    page: int | None = None,
) -> dict[str, Any]:
    return await to_thread.run_sync(
        lambda: run_read_document(
            disk_path, filename, settings, start=start, limit=limit, page=page
        )
    )
