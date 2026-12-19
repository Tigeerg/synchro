"""Isolated parser service for spreadsheets, documents and text extraction.

Runs only inside the ``parser`` container (``uvicorn app.services.parser_service:app``)
but is imported by tests through an ASGI transport. The service accepts file bytes
as base64 JSON, writes them only to ``tempfile`` (``/tmp`` tmpfs in Docker), calls
the existing isolated workers and always removes temporary files. It has no
database, no network clients and no backend secrets.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import os
import tempfile
import weakref
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

import anyio
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.services.document_runner import (
    DocumentProcessError,
    run_edit_document,
    run_read_document,
)
from app.services.document_tools import DocumentTooLargeError, DocumentToolError
from app.services.spreadsheet import (
    SHEET_MAX_CELLS,
    SHEET_MAX_COLS,
    SHEET_MAX_ROWS,
    SHEET_MAX_SHEETS,
    SpreadsheetError,
    SpreadsheetTooLargeError,
)
from app.services.spreadsheet_runner import (
    SpreadsheetProcessError,
    run_edit_sheet,
    run_parse_sheet,
)
from app.services.worker_limits import BUSY_MESSAGE, WorkerBusyError
from app.services.workspace_extract import _run_subprocess

logger = logging.getLogger(__name__)

PARSER_MAX_INPUT_BYTES = 25 * 1024 * 1024  # matches workspace_max_file_bytes
PARSER_DEFAULT_MEM_LIMIT = 512 * 1024 * 1024  # 512 MiB
PARSER_DEFAULT_TIMEOUT = 30.0
PARSER_DEFAULT_FSIZE_LIMIT = 2 * 1024 * 1024 * 1024
PARSER_DEFAULT_MAX_CHARS = 200_000
PARSER_DEFAULT_ARCHIVE_MAX_FILES = 100
PARSER_DEFAULT_ARCHIVE_MAX_BYTES = 104_857_600
PARSER_DEFAULT_ARCHIVE_MAX_RATIO = 100.0

_BUSY_DETAIL = BUSY_MESSAGE or "сервер занят обработкой файлов, повторите позже"
_INPUT_TOO_LARGE = (
    f"файл слишком большой для обработки (лимит {PARSER_MAX_INPUT_BYTES // (1024 * 1024)} МБ)"
)


class SheetRequest(BaseModel):
    filename: str
    data_base64: str
    sheet: str | None = None
    cell_range: str | None = None
    max_sheets: int | None = None
    max_rows: int | None = None
    max_cols: int | None = None
    max_cells: int | None = None


class SpreadsheetRequest(BaseModel):
    mode: str
    filename: str = ""
    data_base64: str = ""
    sheet: str | None = None
    cell_range: str | None = None
    max_sheets: int | None = None
    max_rows: int | None = None
    max_cols: int | None = None
    max_cells: int | None = None
    ops: Any = None


class DocumentRequest(BaseModel):
    mode: str
    filename: str
    data_base64: str = ""
    start: int | None = None
    limit: int | None = None
    page: int | None = None
    ops: Any = None


class ExtractRequest(BaseModel):
    filename: str
    data_base64: str = ""
    max_chars: int | None = None
    archive_max_files: int | None = None
    archive_max_bytes: int | None = None
    archive_max_ratio: float | None = None


@dataclass
class _ParserSettings:
    extract_timeout: float
    extract_max_chars: int
    archive_max_files: int
    archive_max_bytes: int
    archive_max_ratio: float
    extract_mem_limit: int
    extract_fsize_limit: int
    parser_mem_limit: int


def _env_int(name: str, default: int) -> int:
    try:
        return int(str(os.environ.get(name, default)).strip())
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(str(os.environ.get(name, default)).strip())
    except (TypeError, ValueError):
        return default


def _runtime_settings(
    *,
    max_chars: int | None = None,
    archive_max_files: int | None = None,
    archive_max_bytes: int | None = None,
    archive_max_ratio: float | None = None,
) -> _ParserSettings:
    mem_limit = max(1, _env_int("PARSER_MEM_LIMIT", PARSER_DEFAULT_MEM_LIMIT))
    timeout = max(1.0, _env_float("PARSER_TIMEOUT", PARSER_DEFAULT_TIMEOUT))
    fsize_limit = max(1, _env_int("PARSER_FSIZE_LIMIT", PARSER_DEFAULT_FSIZE_LIMIT))
    return _ParserSettings(
        extract_timeout=timeout,
        extract_max_chars=max(1, int(max_chars))
        if max_chars is not None
        else PARSER_DEFAULT_MAX_CHARS,
        archive_max_files=max(1, int(archive_max_files))
        if archive_max_files is not None
        else PARSER_DEFAULT_ARCHIVE_MAX_FILES,
        archive_max_bytes=max(1, int(archive_max_bytes))
        if archive_max_bytes is not None
        else PARSER_DEFAULT_ARCHIVE_MAX_BYTES,
        archive_max_ratio=max(0.01, float(archive_max_ratio))
        if archive_max_ratio is not None
        else PARSER_DEFAULT_ARCHIVE_MAX_RATIO,
        extract_mem_limit=mem_limit,
        extract_fsize_limit=fsize_limit,
        parser_mem_limit=mem_limit,
    )


_semaphores: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]] = (
    weakref.WeakKeyDictionary()
)


def _semaphore_for(loop: asyncio.AbstractEventLoop, limit: int) -> asyncio.Semaphore:
    entry = _semaphores.get(loop)
    if entry is not None and entry[0] == limit:
        return entry[1]
    semaphore = asyncio.Semaphore(limit)
    _semaphores[loop] = (limit, semaphore)
    return semaphore


@asynccontextmanager
async def _internal_slot() -> AsyncIterator[None]:
    """Second line of defence inside the parser container."""
    limit = max(1, _env_int("PARSER_INTERNAL_CONCURRENCY", 2))
    semaphore = _semaphore_for(asyncio.get_running_loop(), limit)
    timeout = max(1.0, _env_float("PARSER_TIMEOUT", PARSER_DEFAULT_TIMEOUT))
    try:
        await asyncio.wait_for(semaphore.acquire(), timeout=timeout)
    except TimeoutError:
        raise HTTPException(status_code=503, detail=_BUSY_DETAIL) from None
    try:
        yield
    finally:
        semaphore.release()


def _safe_filename(filename: str) -> str:
    raw = str(filename or "").strip().replace("\\", "/")
    base = Path(raw).name.strip()
    base = "".join(ch for ch in base if ord(ch) >= 32)
    if not base or base in {".", ".."}:
        raise HTTPException(status_code=400, detail="не указано имя файла")
    return base


def _decode_input(data_base64: str, *, allow_empty: bool = False) -> bytes:
    if not isinstance(data_base64, str):
        raise HTTPException(status_code=400, detail="некорректные данные файла (base64)")
    if not data_base64:
        if allow_empty:
            return b""
        raise HTTPException(status_code=400, detail="файл пуст")
    max_encoded = ((PARSER_MAX_INPUT_BYTES + 2) // 3) * 4 + 4
    if len(data_base64) > max_encoded:
        raise HTTPException(status_code=413, detail=_INPUT_TOO_LARGE)
    try:
        data = base64.b64decode(data_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="некорректные данные файла (base64)") from exc
    if len(data) > PARSER_MAX_INPUT_BYTES:
        raise HTTPException(status_code=413, detail=_INPUT_TOO_LARGE)
    if not data and not allow_empty:
        raise HTTPException(status_code=400, detail="файл пуст")
    return data


def _temp_suffix(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if 1 < len(suffix) <= 16 and all(ch == "." or ch.isalnum() for ch in suffix):
        return suffix
    return ".bin"


@contextmanager
def _temp_input(data: bytes, filename: str) -> Iterator[Path]:
    descriptor, raw_path = tempfile.mkstemp(prefix="synchro-parser-", suffix=_temp_suffix(filename))
    os.close(descriptor)
    path = Path(raw_path)
    try:
        path.write_bytes(data)
        yield path
    finally:
        for candidate in (path, Path(f"{path}.extract.json")):
            try:
                candidate.unlink()
            except OSError:
                pass


def _fail_from_worker(exc: Exception) -> NoReturn:
    if isinstance(exc, HTTPException):
        raise exc
    message = (str(exc) or "не удалось обработать файл").strip()[:1000]
    if isinstance(exc, (SpreadsheetTooLargeError, DocumentTooLargeError)):
        raise HTTPException(status_code=413, detail=message) from exc
    if isinstance(exc, WorkerBusyError):
        raise HTTPException(status_code=503, detail=message or _BUSY_DETAIL) from exc
    if isinstance(
        exc,
        (
            SpreadsheetError,
            SpreadsheetProcessError,
            DocumentToolError,
            DocumentProcessError,
        ),
    ):
        raise HTTPException(status_code=400, detail=message) from exc
    logger.warning("parser_service_error", extra={"error_type": type(exc).__name__})
    raise HTTPException(status_code=400, detail="не удалось обработать файл") from exc


async def _run_in_worker(fn: Any, /, **kwargs: Any) -> Any:
    return await anyio.to_thread.run_sync(lambda: fn(**kwargs))


app = FastAPI(title="Synchro parser service", docs_url=None, redoc_url=None)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/sheet")
async def parse_sheet(request: SheetRequest) -> dict[str, Any]:
    filename = _safe_filename(request.filename)
    data = _decode_input(request.data_base64)
    options: dict[str, Any] = {
        "sheet": request.sheet,
        "cell_range": request.cell_range,
        "max_sheets": request.max_sheets,
        "max_rows": request.max_rows,
        "max_cols": request.max_cols,
        "max_cells": request.max_cells,
    }
    kwargs = {key: value for key, value in options.items() if value is not None}
    for key, default in (
        ("max_sheets", SHEET_MAX_SHEETS),
        ("max_rows", SHEET_MAX_ROWS),
        ("max_cols", SHEET_MAX_COLS),
        ("max_cells", SHEET_MAX_CELLS),
    ):
        kwargs.setdefault(key, default)
    settings = _runtime_settings()
    try:
        with _temp_input(data, filename) as path:
            async with _internal_slot():
                return await _run_in_worker(
                    run_parse_sheet,
                    disk_path=path,
                    filename=filename,
                    settings=settings,
                    **kwargs,
                )
    except Exception as exc:  # noqa: BLE001 - mapped to safe HTTP errors
        _fail_from_worker(exc)


@app.post("/spreadsheet")
async def spreadsheet(request: SpreadsheetRequest) -> dict[str, Any]:
    if request.mode not in {"read", "edit"}:
        raise HTTPException(status_code=400, detail="некорректный режим обработки таблицы")
    filename = _safe_filename(request.filename) if request.filename else ""
    if request.mode == "read":
        filename = _safe_filename(request.filename)
        data = _decode_input(request.data_base64)
        options: dict[str, Any] = {
            "sheet": request.sheet,
            "cell_range": request.cell_range,
            "max_sheets": request.max_sheets,
            "max_rows": request.max_rows,
            "max_cols": request.max_cols,
            "max_cells": request.max_cells,
        }
        kwargs = {key: value for key, value in options.items() if value is not None}
        settings = _runtime_settings()
        try:
            with _temp_input(data, filename) as path:
                async with _internal_slot():
                    return await _run_in_worker(
                        run_parse_sheet,
                        disk_path=path,
                        filename=filename,
                        settings=settings,
                        **kwargs,
                    )
        except Exception as exc:  # noqa: BLE001
            _fail_from_worker(exc)

    data = _decode_input(request.data_base64, allow_empty=True)
    settings = _runtime_settings()
    try:
        async with _internal_slot():
            if data:
                with _temp_input(data, filename) as path:
                    output, summary = await _run_in_worker(
                        run_edit_sheet,
                        source_path=path,
                        source_filename=filename,
                        ops=request.ops,
                        settings=settings,
                    )
            else:
                output, summary = await _run_in_worker(
                    run_edit_sheet,
                    source_path=None,
                    source_filename=None,
                    ops=request.ops,
                    settings=settings,
                )
    except Exception as exc:  # noqa: BLE001
        _fail_from_worker(exc)
    return {
        "summary": summary,
        "data_base64": base64.b64encode(output).decode("ascii"),
    }


@app.post("/document")
async def document(request: DocumentRequest) -> dict[str, Any]:
    if request.mode not in {"read", "edit"}:
        raise HTTPException(status_code=400, detail="некорректный режим обработки документа")
    filename = _safe_filename(request.filename)
    if request.mode == "read":
        data = _decode_input(request.data_base64)
        settings = _runtime_settings()
        read_options: dict[str, Any] = {
            "start": request.start,
            "limit": request.limit,
            "page": request.page,
        }
        kwargs = {key: value for key, value in read_options.items() if value is not None}
        try:
            with _temp_input(data, filename) as path:
                async with _internal_slot():
                    return await _run_in_worker(
                        run_read_document,
                        disk_path=path,
                        filename=filename,
                        settings=settings,
                        **kwargs,
                    )
        except Exception as exc:  # noqa: BLE001
            _fail_from_worker(exc)

    data = _decode_input(request.data_base64)
    settings = _runtime_settings()
    try:
        with _temp_input(data, filename) as path:
            async with _internal_slot():
                output, summary = await _run_in_worker(
                    run_edit_document,
                    source_path=path,
                    source_filename=filename,
                    ops=request.ops,
                    settings=settings,
                )
    except Exception as exc:  # noqa: BLE001
        _fail_from_worker(exc)
    return {
        "summary": summary,
        "data_base64": base64.b64encode(output).decode("ascii"),
    }


@app.post("/extract")
async def extract(request: ExtractRequest) -> dict[str, Any]:
    filename = _safe_filename(request.filename)
    data = _decode_input(request.data_base64, allow_empty=True)
    settings = _runtime_settings(
        max_chars=request.max_chars,
        archive_max_files=request.archive_max_files,
        archive_max_bytes=request.archive_max_bytes,
        archive_max_ratio=request.archive_max_ratio,
    )
    try:
        with _temp_input(data, filename) as path:
            async with _internal_slot():
                result = await _run_in_worker(
                    _run_subprocess,
                    disk_path=path,
                    settings=settings,
                    filename=filename,
                )
    except Exception as exc:  # noqa: BLE001
        _fail_from_worker(exc)
    return {
        "status": result.status,
        "error": result.error,
        "text": result.text,
        "meta": result.meta or {},
    }
