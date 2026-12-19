"""Run document reading/editing in an isolated child interpreter.

Mirrors ``spreadsheet_runner``: the API process never parses untrusted DOCX zips
or PDFs itself. The child gets a timeout, POSIX resource limits and a
request/result JSON handshake; temporary files are created by the parent and
cleaned up.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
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
from app.services.parser_client import ParserUnavailableError, call_parser
from app.services.worker_limits import WorkerBusyError, run_worker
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


def _run_worker(
    request: dict[str, Any],
    settings: Settings,
    *,
    input_bytes: int = 0,
    output_bytes: int = 0,
) -> dict[str, Any]:
    started = time.monotonic()
    returncode = -1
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
        preexec = _posix_preexec(settings, settings.parser_mem_limit) if os.name != "nt" else None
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
            returncode = completed.returncode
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
        duration_ms = int(round((time.monotonic() - started) * 1000))
        try:
            result_bytes = result_path.stat().st_size if result_path.is_file() else 0
        except OSError:
            result_bytes = 0
        logger.info(
            "parser_worker_done",
            extra={
                "kind": "document",
                "returncode": int(returncode),
                "duration_ms": duration_ms,
                "bytes": int(input_bytes if input_bytes > 0 else result_bytes),
                "input_bytes": int(input_bytes),
                "output_bytes": int(output_bytes if output_bytes > 0 else result_bytes),
            },
        )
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
    try:
        input_bytes = disk_path.stat().st_size if disk_path.is_file() else 0
    except OSError:
        input_bytes = 0
    return _run_worker(request, settings, input_bytes=input_bytes)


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
        try:
            input_bytes = source_path.stat().st_size if source_path.is_file() else 0
        except OSError:
            input_bytes = 0
        summary = _run_worker(request, settings, input_bytes=input_bytes)
        if not output_path.is_file():
            raise DocumentProcessError("результат правки не записан")
        data = output_path.read_bytes()
        if len(data) > DOC_MAX_OUTPUT_BYTES:
            raise DocumentTooLargeError("результат документа превышает лимит размера")
        return data, summary
    finally:
        _unlink(output_path)


def _map_parser_error(exc: ParserUnavailableError) -> Exception:
    message = str(exc) or "сервис обработки файлов недоступен"
    if exc.status_code == 413:
        return DocumentTooLargeError(message)
    if exc.status_code == 400:
        return DocumentToolError(message)
    return DocumentProcessError(message)


async def _read_document_remote(
    disk_path: Path,
    filename: str,
    settings: Settings,
    *,
    start: int,
    limit: int,
    page: int | None,
) -> dict[str, Any]:
    data = await to_thread.run_sync(Path(disk_path).read_bytes)
    payload = {
        "mode": "read",
        "filename": filename,
        "data_base64": base64.b64encode(data).decode("ascii"),
        "start": start,
        "limit": limit,
        "page": page,
    }
    return await call_parser("/document", payload, settings, retry=True)


async def _edit_document_remote(
    source_path: Path,
    source_filename: str,
    ops: Any,
    settings: Settings,
) -> tuple[bytes, dict[str, Any]]:
    data = await to_thread.run_sync(Path(source_path).read_bytes)
    payload = {
        "mode": "edit",
        "filename": source_filename,
        "data_base64": base64.b64encode(data).decode("ascii"),
        "ops": ops,
    }
    response = await call_parser("/document", payload, settings, retry=False)
    encoded = response.get("data_base64")
    summary = response.get("summary")
    if not isinstance(encoded, str) or not isinstance(summary, dict):
        raise ParserUnavailableError("некорректный ответ сервиса обработки файлов")
    try:
        output = base64.b64decode(encoded)
    except (binascii.Error, ValueError) as exc:
        raise ParserUnavailableError("некорректный ответ сервиса обработки файлов") from exc
    if len(output) > DOC_MAX_OUTPUT_BYTES:
        raise DocumentTooLargeError("результат документа превышает лимит размера")
    return output, summary


async def run_read_document_async(
    disk_path: Path,
    filename: str,
    settings: Settings,
    *,
    start: int = 0,
    limit: int = DOC_READ_DEFAULT_LIMIT,
    page: int | None = None,
) -> dict[str, Any]:
    try:
        if settings.parser_ready:
            return await run_worker(
                settings,
                kind="document",
                fn=_read_document_remote,
                disk_path=disk_path,
                filename=filename,
                settings=settings,
                start=start,
                limit=limit,
                page=page,
            )
        return await run_worker(
            settings,
            kind="document",
            fn=run_read_document,
            disk_path=disk_path,
            filename=filename,
            settings=settings,
            start=start,
            limit=limit,
            page=page,
        )
    except WorkerBusyError as exc:
        raise DocumentProcessError(str(exc)) from exc
    except ParserUnavailableError as exc:
        raise _map_parser_error(exc) from exc


async def run_edit_document_async(
    source_path: Path,
    source_filename: str,
    ops: Any,
    settings: Settings,
) -> tuple[bytes, dict[str, Any]]:
    try:
        if settings.parser_ready:
            return await run_worker(
                settings,
                kind="document",
                fn=_edit_document_remote,
                source_path=source_path,
                source_filename=source_filename,
                ops=ops,
                settings=settings,
            )
        return await run_worker(
            settings,
            kind="document",
            fn=run_edit_document,
            source_path=source_path,
            source_filename=source_filename,
            ops=ops,
            settings=settings,
        )
    except WorkerBusyError as exc:
        raise DocumentProcessError(str(exc)) from exc
    except ParserUnavailableError as exc:
        raise _map_parser_error(exc) from exc
