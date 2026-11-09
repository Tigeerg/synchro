"""Orchestrate safe text extraction for workspace files.

Runs the actual parsing in an isolated subprocess (``sys.executable -m
app.services.document_extract``) with a timeout and, on POSIX, resource limits.
The API process never parses untrusted document/archive bytes itself.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from anyio import to_thread
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.workspace import ExtractedText
from app.services.anonymize import DEFAULT_POLICY, anonymize
from app.services.workspace import get_owned_file, resolve_file_path

logger = logging.getLogger(__name__)

_FINAL = "ready"


@dataclass
class ExtractResult:
    status: str
    error: str | None = None
    text: str | None = None
    meta: dict | None = None
    timed_out: bool = False


def _apply_result(row: WorkspaceFile, result: ExtractResult) -> None:
    """Persist extraction fields on a fetched row (no commit here)."""
    row.extract_status = result.status
    row.extract_error = result.error
    row.extracted_text = result.text
    meta = dict(result.meta or {})
    meta["policy"] = DEFAULT_POLICY
    row.extract_meta = meta
    row.extracted_at = datetime.now(UTC)


def _posix_preexec(settings: Settings):
    def _apply() -> None:
        import resource

        cpu = max(int(settings.extract_timeout), 1)
        mem = int(settings.extract_mem_limit)
        fsize = int(settings.extract_fsize_limit)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))

    return _apply


def _run_subprocess(disk_path: Path, settings: Settings, filename: str) -> ExtractResult:
    """Run the extractor module in a child interpreter and parse its output."""
    output_path = f"{disk_path}.extract.json"
    command = [
        sys.executable,
        "-m",
        "app.services.document_extract",
        str(disk_path),
        output_path,
        str(settings.extract_max_chars),
        str(settings.archive_max_files),
        str(settings.archive_max_bytes),
        str(settings.archive_max_ratio),
        filename,
    ]
    preexec = _posix_preexec(settings) if os.name != "nt" else None
    try:
        completed = subprocess.run(
            command, capture_output=True, timeout=settings.extract_timeout, preexec_fn=preexec
        )
        if completed.returncode != 0:
            return ExtractResult("failed", "extraction process exited unexpectedly")
        with open(output_path, encoding="utf-8") as handle:
            data = json.load(handle)
        return ExtractResult(
            status=data["status"],
            error=data.get("error"),
            text=data.get("text"),
            meta=data.get("meta") or {},
        )
    except subprocess.TimeoutExpired:
        return ExtractResult("failed", "extraction timed out", timed_out=True)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("workspace_extract_subprocess_error", extra={"error": str(exc)})
        return ExtractResult("failed", "extraction failed")
    finally:
        try:
            os.remove(output_path)
        except OSError:
            pass


def _run_and_store(row: WorkspaceFile, settings: Settings) -> ExtractResult:
    disk_path = resolve_file_path(settings, row)
    result = _run_subprocess(disk_path, settings, row.name)
    _apply_result(row, result)
    return result


async def run_extraction(
    session: AsyncSession,
    user: User,
    settings: Settings,
    project_id,
    file_id,
) -> ExtractedText:
    """(Re)extract a file now, persist the outcome and return the public view."""
    row = await get_owned_file(session, user, project_id, file_id)
    await to_thread.run_sync(_run_and_store, row, settings)
    await session.commit()
    await session.refresh(row)
    return build_extracted_text(row)


async def auto_extract(
    db: Database,
    settings: Settings,
    user_id,
    project_id,
    file_id,
) -> None:
    """Background auto-extraction launched right after a supported upload."""
    async with db.session_factory() as session:
        row = await session.scalar(
            select(WorkspaceFile).where(
                WorkspaceFile.id == file_id,
                WorkspaceFile.project_id == project_id,
                WorkspaceFile.user_id == user_id,
            )
        )
        if row is None:
            return
        await to_thread.run_sync(_run_and_store, row, settings)
        await session.commit()
        # Step 3.1: summarise this file (one file at a time) for lean context.
        from app.services.file_summary import summarize_workspace_file

        await summarize_workspace_file(db, settings, user_id, project_id, file_id)


def build_extracted_text(row: WorkspaceFile) -> ExtractedText:
    """Public, always-anonymised view of a file's extracted text."""
    raw_meta = row.extract_meta if isinstance(row.extract_meta, dict) else {}
    policy = raw_meta.get("policy", DEFAULT_POLICY)
    if row.extract_status == _FINAL and row.extracted_text:
        text, redactions = anonymize(row.extracted_text, policy)
    else:
        text, redactions = None, 0
    meta = dict(raw_meta)
    meta["redactions"] = redactions
    return ExtractedText(
        status=row.extract_status,
        text=text,
        redactions=redactions,
        policy=policy,
        meta=meta,
        error=row.extract_error,
    )
