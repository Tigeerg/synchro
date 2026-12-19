"""Run spreadsheet parsing/editing in an isolated child interpreter.

Mirrors ``workspace_extract``: the API process never parses untrusted XLSX zips
itself. The child gets a timeout, POSIX resource limits and a request/result
JSON handshake; temporary files are created by the parent and cleaned up.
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
from app.services.parser_client import ParserUnavailableError, call_parser
from app.services.spreadsheet import (
    SHEET_MACRO_EXTENSIONS,
    SHEET_MAX_CELLS,
    SHEET_MAX_COLS,
    SHEET_MAX_FILE_BYTES,
    SHEET_MAX_OUTPUT_BYTES,
    SHEET_MAX_ROWS,
    SHEET_MAX_SHEETS,
    SHEET_VIEWER_EXTENSIONS,
    SpreadsheetError,
    SpreadsheetTooLargeError,
    sheet_extension,
)
from app.services.worker_limits import WorkerBusyError, run_worker
from app.services.workspace import resolve_file_path
from app.services.workspace_extract import _extractor_backend_dir, _posix_preexec

logger = logging.getLogger(__name__)


class SpreadsheetProcessError(RuntimeError):
    """The worker crashed, timed out or returned an unreadable result."""


def _write_temp_json(payload: dict[str, Any]) -> Path:
    descriptor, raw_path = tempfile.mkstemp(prefix="synchro-sheet-", suffix=".json")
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
    result_descriptor, raw_result_path = tempfile.mkstemp(
        prefix="synchro-sheet-out-", suffix=".json"
    )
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
        worker_script = Path(__file__).with_name("spreadsheet.py")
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
            raise SpreadsheetProcessError("обработка таблицы превысила таймаут") from exc
        except OSError as exc:
            raise SpreadsheetProcessError("не удалось запустить обработку таблицы") from exc
        if completed.returncode != 0:
            logger.warning("spreadsheet_worker_exit", extra={"returncode": completed.returncode})
            raise SpreadsheetProcessError("обработка таблицы завершилась ошибкой")
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SpreadsheetProcessError("не удалось прочитать результат обработки") from exc
        if not isinstance(result, dict):
            raise SpreadsheetProcessError("некорректный результат обработки")
        if result.get("status") != "ok":
            message = str(result.get("error") or "не удалось обработать таблицу")
            kind = result.get("kind")
            if kind == "too_large":
                raise SpreadsheetTooLargeError(message)
            if kind == "invalid":
                raise SpreadsheetError(message)
            raise SpreadsheetProcessError(message)
        data = result.get("data")
        if not isinstance(data, dict):
            raise SpreadsheetProcessError("некорректный результат обработки")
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
                "kind": "spreadsheet",
                "returncode": int(returncode),
                "duration_ms": duration_ms,
                "bytes": int(input_bytes if input_bytes > 0 else result_bytes),
                "input_bytes": int(input_bytes),
                "output_bytes": int(output_bytes if output_bytes > 0 else result_bytes),
            },
        )
        _unlink(request_path)
        _unlink(result_path)


def run_parse_sheet(
    disk_path: Path,
    filename: str,
    settings: Settings,
    *,
    sheet: str | None = None,
    cell_range: str | None = None,
    max_sheets: int = SHEET_MAX_SHEETS,
    max_rows: int = SHEET_MAX_ROWS,
    max_cols: int = SHEET_MAX_COLS,
    max_cells: int = SHEET_MAX_CELLS,
) -> dict[str, Any]:
    """Parse a workbook via the isolated worker and return its JSON structure."""
    request: dict[str, Any] = {
        "mode": "read",
        "input_path": str(disk_path),
        "filename": filename,
        "sheet": sheet,
        "range": cell_range,
        "max_sheets": max_sheets,
        "max_rows": max_rows,
        "max_cols": max_cols,
        "max_cells": max_cells,
    }
    state_path = disk_path if isinstance(disk_path, Path) else Path(disk_path)
    try:
        input_bytes = state_path.stat().st_size if state_path.is_file() else 0
    except OSError:
        input_bytes = 0
    return _run_worker(request, settings, input_bytes=input_bytes)


def run_edit_sheet(
    source_path: Path | None,
    source_filename: str | None,
    ops: Any,
    settings: Settings,
) -> tuple[bytes, dict[str, Any]]:
    """Apply ops in the worker; returns (xlsx bytes, summary)."""
    descriptor, raw_output = tempfile.mkstemp(prefix="synchro-sheet-out-", suffix=".xlsx")
    os.close(descriptor)
    output_path = Path(raw_output)
    request: dict[str, Any] = {
        "mode": "edit",
        "input_path": str(source_path) if source_path is not None else None,
        "source_filename": source_filename,
        "ops": ops,
        "output_path": str(output_path),
    }
    try:
        source_bytes = 0
        if source_path is not None:
            try:
                source_bytes = source_path.stat().st_size if source_path.is_file() else 0
            except OSError:
                source_bytes = 0
        summary = _run_worker(request, settings, input_bytes=source_bytes)
        if not output_path.is_file():
            raise SpreadsheetProcessError("результат правки не записан")
        data = output_path.read_bytes()
        if len(data) > SHEET_MAX_OUTPUT_BYTES:
            raise SpreadsheetTooLargeError("результат таблицы превышает лимит размера")
        return data, summary
    finally:
        _unlink(output_path)


def _map_parser_error(exc: ParserUnavailableError) -> Exception:
    message = str(exc) or "сервис обработки файлов недоступен"
    if exc.status_code == 413:
        return SpreadsheetTooLargeError(message)
    if exc.status_code == 400:
        return SpreadsheetError(message)
    return SpreadsheetProcessError(message)


async def _parse_sheet_remote(
    disk_path: Path,
    filename: str,
    settings: Settings,
    *,
    sheet: str | None,
    cell_range: str | None,
    max_sheets: int,
    max_rows: int,
    max_cols: int,
    max_cells: int,
) -> dict[str, Any]:
    data = await to_thread.run_sync(Path(disk_path).read_bytes)
    payload = {
        "filename": filename,
        "data_base64": base64.b64encode(data).decode("ascii"),
        "sheet": sheet,
        "cell_range": cell_range,
        "max_sheets": max_sheets,
        "max_rows": max_rows,
        "max_cols": max_cols,
        "max_cells": max_cells,
    }
    return await call_parser("/sheet", payload, settings, retry=True)


async def _edit_sheet_remote(
    source_path: Path | None,
    source_filename: str | None,
    ops: Any,
    settings: Settings,
) -> tuple[bytes, dict[str, Any]]:
    data = b""
    if source_path is not None:
        data = await to_thread.run_sync(Path(source_path).read_bytes)
    payload = {
        "mode": "edit",
        "filename": source_filename or "",
        "data_base64": base64.b64encode(data).decode("ascii") if data else "",
        "ops": ops,
    }
    response = await call_parser("/spreadsheet", payload, settings, retry=False)
    encoded = response.get("data_base64")
    summary = response.get("summary")
    if not isinstance(encoded, str) or not isinstance(summary, dict):
        raise ParserUnavailableError("некорректный ответ сервиса обработки файлов")
    try:
        output = base64.b64decode(encoded)
    except (binascii.Error, ValueError) as exc:
        raise ParserUnavailableError("некорректный ответ сервиса обработки файлов") from exc
    if len(output) > SHEET_MAX_OUTPUT_BYTES:
        raise SpreadsheetTooLargeError("результат таблицы превышает лимит размера")
    return output, summary


async def run_parse_sheet_async(
    disk_path: Path,
    filename: str,
    settings: Settings,
    *,
    sheet: str | None = None,
    cell_range: str | None = None,
    max_sheets: int = SHEET_MAX_SHEETS,
    max_rows: int = SHEET_MAX_ROWS,
    max_cols: int = SHEET_MAX_COLS,
    max_cells: int = SHEET_MAX_CELLS,
) -> dict[str, Any]:
    try:
        if settings.parser_ready:
            return await run_worker(
                settings,
                kind="spreadsheet",
                fn=_parse_sheet_remote,
                disk_path=disk_path,
                filename=filename,
                settings=settings,
                sheet=sheet,
                cell_range=cell_range,
                max_sheets=max_sheets,
                max_rows=max_rows,
                max_cols=max_cols,
                max_cells=max_cells,
            )
        return await run_worker(
            settings,
            kind="spreadsheet",
            fn=run_parse_sheet,
            disk_path=disk_path,
            filename=filename,
            settings=settings,
            sheet=sheet,
            cell_range=cell_range,
            max_sheets=max_sheets,
            max_rows=max_rows,
            max_cols=max_cols,
            max_cells=max_cells,
        )
    except WorkerBusyError as exc:
        raise SpreadsheetProcessError(str(exc)) from exc
    except ParserUnavailableError as exc:
        raise _map_parser_error(exc) from exc


async def run_edit_sheet_async(
    source_path: Path | None,
    source_filename: str | None,
    ops: Any,
    settings: Settings,
) -> tuple[bytes, dict[str, Any]]:
    try:
        if settings.parser_ready:
            return await run_worker(
                settings,
                kind="spreadsheet",
                fn=_edit_sheet_remote,
                source_path=source_path,
                source_filename=source_filename,
                ops=ops,
                settings=settings,
            )
        return await run_worker(
            settings,
            kind="spreadsheet",
            fn=run_edit_sheet,
            source_path=source_path,
            source_filename=source_filename,
            ops=ops,
            settings=settings,
        )
    except WorkerBusyError as exc:
        raise SpreadsheetProcessError(str(exc)) from exc
    except ParserUnavailableError as exc:
        raise _map_parser_error(exc) from exc


async def build_sheet_view(file_row: Any, settings: Settings) -> dict[str, Any]:
    """Build the viewer payload for a workspace/attachment file row."""
    filename = str(file_row.name or "")
    ext = sheet_extension(filename)
    if ext in SHEET_MACRO_EXTENSIONS:
        if ext in {".xlsm", ".xlsb"}:
            raise SpreadsheetError("макросы не поддерживаем")
        raise SpreadsheetError("формат .xls не поддерживается вьювером таблиц")
    if ext not in SHEET_VIEWER_EXTENSIONS:
        raise SpreadsheetError("этот формат не поддерживается вьювером таблиц")
    disk_path = resolve_file_path(settings, file_row)
    if not disk_path.is_file():
        raise FileNotFoundError("file not found")
    if disk_path.stat().st_size > SHEET_MAX_FILE_BYTES:
        raise SpreadsheetTooLargeError(
            f"файл слишком большой для просмотра таблицы "
            f"(лимит {SHEET_MAX_FILE_BYTES // (1024 * 1024)} МБ)"
        )
    parsed = await run_parse_sheet_async(disk_path, filename, settings)
    return {
        "filename": filename,
        "format": parsed.get("format") or ext.lstrip("."),
        "sheets": parsed.get("sheets") or [],
        "truncated": bool(parsed.get("truncated")),
    }
