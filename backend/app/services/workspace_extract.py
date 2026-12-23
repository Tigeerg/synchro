"""Orchestrate safe text extraction for workspace files.

Runs the actual parsing in an isolated subprocess (``sys.executable -m
app.services.document_extract``) with a timeout and, on POSIX, resource limits.
The API process never parses untrusted document/archive bytes itself.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from anyio import to_thread
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.database import Database
from app.models.workspace import WorkspaceFile
from app.schemas.workspace import ExtractedText
from app.services.anonymize import DEFAULT_POLICY, anonymize
from app.services.document_extract import is_extractable
from app.services.parser_client import ParserUnavailableError, call_parser
from app.services.worker_limits import WorkerBusyError, run_worker
from app.services.workspace import resolve_file_path

logger = logging.getLogger(__name__)

_FINAL = "ready"

# Extra seconds above the extraction timeout before a stuck "pending" file is
# considered orphaned and eligible for reconciliation (BUG-019). Actual parsing
# fails within `extract_timeout`, so anything older than this is a lost task.
_RECONCILE_GRACE_SECONDS = 60


@dataclass
class ExtractResult:
    status: str
    error: str | None = None
    text: str | None = None
    meta: dict | None = None
    timed_out: bool = False


@dataclass(frozen=True)
class _ExtractFileRef:
    """Detached workspace-file identity used by the worker (no open DB session)."""

    id: uuid.UUID
    user_id: uuid.UUID
    project_id: uuid.UUID
    name: str


def _apply_result(row: WorkspaceFile, result: ExtractResult) -> None:
    """Persist extraction fields on a fetched row (no commit here)."""
    row.extract_status = result.status
    row.extract_error = result.error
    row.extracted_text = result.text
    meta = dict(result.meta or {})
    meta["policy"] = DEFAULT_POLICY
    # Precompute the anonymised view once here (P0.1) so `/text` and the chat
    # attachment context never run the anonymizer on the request path.
    if result.status == _FINAL and result.text:
        anonymized, redactions = anonymize(result.text, DEFAULT_POLICY)
        row.anonymized_text = anonymized
        row.anonymized_redactions = redactions
    else:
        row.anonymized_text = None
        row.anonymized_redactions = 0
    row.extract_meta = meta
    row.extracted_at = datetime.now(UTC)


def _posix_preexec(settings: Settings, mem_limit: int | None = None):
    def _apply() -> None:
        import resource

        cpu = max(int(settings.extract_timeout), 1)
        mem = int(mem_limit if mem_limit is not None else settings.extract_mem_limit)
        fsize = int(settings.extract_fsize_limit)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))

    return _apply


def _extractor_backend_dir() -> Path | None:
    """Repository ``backend/`` directory that holds the ``app`` package.

    The extractor runs as ``python -m app.services.document_extract``, so the
    child must import ``app`` even when the server was started from another
    working directory (BUG-036: local runs failed with "extraction process
    exited unexpectedly").
    """
    candidate = Path(__file__).resolve().parents[2]
    return candidate if (candidate / "app").is_dir() else None


def _run_subprocess(disk_path: Path, settings: Settings, filename: str) -> ExtractResult:
    """Run the extractor module in a child interpreter and parse its output."""
    started = time.monotonic()
    returncode = -1
    try:
        input_bytes = disk_path.stat().st_size if disk_path.is_file() else 0
    except OSError:
        input_bytes = 0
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
    backend_dir = _extractor_backend_dir()
    env = os.environ.copy()
    if backend_dir is not None:
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = (
            str(backend_dir) if not existing else f"{backend_dir}{os.pathsep}{existing}"
        )
    preexec = _posix_preexec(settings) if os.name != "nt" else None
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=settings.extract_timeout,
            preexec_fn=preexec,
            cwd=str(backend_dir) if backend_dir is not None else None,
            env=env,
        )
        returncode = completed.returncode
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
        logger.warning(
            "workspace_extract_subprocess_error", extra={"error_type": type(exc).__name__}
        )
        return ExtractResult("failed", "extraction failed")
    finally:
        duration_ms = int(round((time.monotonic() - started) * 1000))
        try:
            output_bytes = Path(output_path).stat().st_size if Path(output_path).is_file() else 0
        except OSError:
            output_bytes = 0
        logger.info(
            "parser_worker_done",
            extra={
                "kind": "extract",
                "returncode": int(returncode),
                "duration_ms": duration_ms,
                "bytes": int(input_bytes if input_bytes > 0 else output_bytes),
                "input_bytes": int(input_bytes),
                "output_bytes": int(output_bytes),
            },
        )
        try:
            os.remove(output_path)
        except OSError:
            pass


def _run_and_store(row: WorkspaceFile, settings: Settings) -> ExtractResult:
    disk_path = resolve_file_path(settings, row)
    result = _run_subprocess(disk_path, settings, row.name)
    _apply_result(row, result)
    return result


def _extract_local(row: Any, settings: Settings) -> ExtractResult:
    """Run the local extractor worker without touching the database."""
    disk_path = resolve_file_path(settings, row)
    return _run_subprocess(disk_path, settings, row.name)


async def _run_parser_extract(row: Any, settings: Settings) -> ExtractResult:
    """Extract text through the isolated parser container (H2b)."""
    disk_path = resolve_file_path(settings, row)
    try:
        data = await to_thread.run_sync(Path(disk_path).read_bytes)
    except OSError:
        logger.warning("workspace_extract_read_error", extra={"error_type": "OSError"})
        return ExtractResult("failed", "extraction failed")
    payload = {
        "filename": row.name,
        "data_base64": base64.b64encode(data).decode("ascii"),
        "max_chars": int(settings.extract_max_chars),
        "archive_max_files": int(settings.archive_max_files),
        "archive_max_bytes": int(settings.archive_max_bytes),
        "archive_max_ratio": float(settings.archive_max_ratio),
    }
    try:
        response = await call_parser("/extract", payload, settings, retry=True)
    except ParserUnavailableError as exc:
        return ExtractResult("failed", error=str(exc))
    except Exception as exc:  # noqa: BLE001 - extraction must never crash the caller
        logger.warning("workspace_extract_parser_error", extra={"error_type": type(exc).__name__})
        return ExtractResult("failed", "extraction failed")
    meta = response.get("meta")
    return ExtractResult(
        status=str(response.get("status") or "failed"),
        error=response.get("error"),
        text=response.get("text"),
        meta=meta if isinstance(meta, dict) else {},
    )


async def _process_extraction(
    db: Database | _SessionDatabase,
    settings: Settings,
    user_id,
    project_id,
    file_id,
    *,
    reclaim_extracting: bool = False,
) -> str | None:
    """Atomically claim and run extraction for one file (BUG-019).

    Claims the file with a conditional ``UPDATE ... SET extract_status='extracting'
    WHERE extract_status='pending'`` so only the first caller wins; a concurrent
    pass or a duplicate schedule sees ``extracting`` and returns ``None`` instead
    of re-parsing. Returns the final status (``ready``/``failed``) or ``None``
    when the file was not claimed / no longer exists. Never deletes user data.

    No database session/connection is held while the parser or provider network
    calls run: a short session claims the row, then the worker runs detached and
    a fresh short session persists the result. This prevents a slow parser/LLM
    call from exhausting the connection pool for the whole backend.
    """
    claimable = ["pending", "failed"]
    if reclaim_extracting:
        # Reconciliation may reclaim a row left in "extracting" by a lost task
        # (grace window already checked by the caller).
        claimable.append("extracting")
    async with db.session_factory() as session:
        claimed = await session.execute(
            update(WorkspaceFile)
            .where(
                WorkspaceFile.id == file_id,
                # Allow retrying a previous "failed"/stale "extracting" file,
                # while still releasing duplicate concurrent schedules.
                WorkspaceFile.extract_status.in_(claimable),
            )
            .values(extract_status="extracting", extract_error=None)
        )
        await session.commit()
        if claimed.rowcount == 0:
            return None
        row = await session.get(WorkspaceFile, file_id)
        if row is None:
            return None
        ref = _ExtractFileRef(
            id=row.id,
            user_id=row.user_id,
            project_id=row.project_id,
            name=row.name,
        )

    # Session is closed: the worker may wait on the parser/LLM for a long time.
    try:
        if settings.parser_ready:
            result = await run_worker(
                settings,
                kind="extract",
                fn=_run_parser_extract,
                row=ref,
                settings=settings,
            )
        else:
            result = await run_worker(
                settings,
                kind="extract",
                fn=_extract_local,
                row=ref,
                settings=settings,
            )
    except WorkerBusyError as exc:
        result = ExtractResult(status="failed", error=str(exc))
    except Exception:  # noqa: BLE001 - extraction must never leave "extracting" forever
        logger.exception("workspace_extract_worker_failed", extra={"file_id": str(file_id)})
        result = ExtractResult(status="failed", error="extraction failed")

    async with db.session_factory() as session:
        row = await session.get(WorkspaceFile, file_id)
        if row is None:
            return None
        _apply_result(row, result)
        await session.commit()
        await session.refresh(row)
        status = row.extract_status
        owner_id = row.user_id

    # RAG step 5.1: refresh document fragments after extraction (including
    # failed/empty outcomes, which must clear stale chunks). Indexing errors
    # are logged and never break extraction/saving.
    chunk_count = 0
    try:
        from app.services.doc_chunks import reindex_file_chunks

        chunk_count = await reindex_file_chunks(db, owner_id, file_id)
    except Exception:  # noqa: BLE001 - indexing must not break extraction
        logger.exception("doc_chunks_reindex_hook_failed", extra={"file_id": str(file_id)})
    if chunk_count > 0:
        try:
            from app.services.doc_embeddings import schedule_file_embedding

            await schedule_file_embedding(db, settings, owner_id, file_id)
        except Exception:  # noqa: BLE001 - embeddings must not break extraction
            logger.exception("doc_embeddings_schedule_hook_failed", extra={"file_id": str(file_id)})
    return status


@dataclass
class _SessionDatabase:
    """Minimal ``Database``-compatible source backed by one session factory."""

    session_factory: async_sessionmaker[AsyncSession]


def _session_factory(source: object) -> async_sessionmaker[AsyncSession] | None:
    """Resolve a session factory from a ``Database`` or a bound ``AsyncSession``."""
    factory = getattr(source, "session_factory", None)
    if factory is not None:
        return factory
    if isinstance(source, AsyncSession):
        bind = source.bind
        if bind is not None:
            return async_sessionmaker(bind=bind, expire_on_commit=False, class_=AsyncSession)
    return None


# Strong references keep fire-and-forget extraction tasks alive until they finish.
_extraction_tasks: set[asyncio.Task[None]] = set()


async def _run_scheduled_extraction(
    db: _SessionDatabase,
    settings: Settings,
    user_id,
    project_id,
    file_id,
) -> None:
    try:
        await auto_extract(db, settings, user_id, project_id, file_id)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - background extraction must never crash the process
        logger.exception(
            "background_file_extraction_failed",
            extra={"file_id": str(file_id), "project_id": str(project_id)},
        )


async def schedule_file_extraction(
    session: object,
    settings: Settings,
    user_id,
    project_id,
    file_id,
) -> bool:
    """Schedule background extraction + indexing for a newly created file (RAG 5.3).

    ``session`` may be the app ``Database`` or an ``AsyncSession`` whose bind
    provides a separate session factory; the background task never shares the
    caller's session. Returns ``True`` only when a task was actually scheduled:
    non-extractable files and files already ``ready`` are skipped. Any error is
    logged and swallowed so file creation can never be broken by indexing.
    """
    try:
        uid = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
        pid = project_id if isinstance(project_id, uuid.UUID) else uuid.UUID(str(project_id))
        fid = file_id if isinstance(file_id, uuid.UUID) else uuid.UUID(str(file_id))
        factory = _session_factory(session)
        if factory is None:
            return False
        async with factory() as db_session:
            row = (
                await db_session.execute(
                    select(
                        WorkspaceFile.name,
                        WorkspaceFile.extract_status,
                        WorkspaceFile.user_id,
                        WorkspaceFile.project_id,
                    ).where(WorkspaceFile.id == fid)
                )
            ).one_or_none()
        if row is None:
            return False
        name, extract_status, owner_id, owner_project_id = row
        if owner_id != uid or owner_project_id != pid:
            return False
        if not is_extractable(name) or extract_status == _FINAL:
            return False
        db = _SessionDatabase(session_factory=factory)
        task = asyncio.get_running_loop().create_task(
            _run_scheduled_extraction(db, settings, uid, pid, fid),
            name=f"file-extract-{fid}",
        )
        _extraction_tasks.add(task)
        task.add_done_callback(_extraction_tasks.discard)
        return True
    except Exception:  # noqa: BLE001 - scheduling must never break file creation
        logger.exception("file_extraction_schedule_failed", extra={"file_id": str(file_id)})
        return False


async def wait_for_scheduled_extractions() -> None:
    """Await all currently scheduled background extraction tasks (tests/shutdown)."""
    while _extraction_tasks:
        pending = list(_extraction_tasks)
        await asyncio.gather(*pending, return_exceptions=True)


async def cancel_scheduled_extractions() -> None:
    """Cancel and await all scheduled background extraction tasks (app shutdown)."""
    pending = list(_extraction_tasks)
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def auto_extract(
    db: Database | _SessionDatabase,
    settings: Settings,
    user_id,
    project_id,
    file_id,
) -> None:
    """Background auto-extraction launched right after a supported upload.

    Delegates to the atomic claim-and-run path (also used by reconciliation) so a
    duplicated schedule cannot run the same file twice.
    """
    status = await _process_extraction(db, settings, user_id, project_id, file_id)
    if status == _FINAL:
        # Step 3.1: summarise this file (one file at a time) for lean context.
        from app.services.file_summary import summarize_workspace_file

        await summarize_workspace_file(db, settings, user_id, project_id, file_id)


@dataclass
class ReconcileResult:
    claimed: int = 0
    extract_ready: int = 0
    extract_failed: int = 0
    summary_ready: int = 0
    summary_failed: int = 0


async def reconcile_stuck_extractions(
    db: Database,
    settings: Settings,
    *,
    limit: int = 20,
) -> ReconcileResult:
    """Find files stuck in ``pending`` beyond the grace window and reprocess them.

    Covers BOTH ``extract_status`` and ``summary_status`` (BUG-019): a lost
    BackgroundTasks job or a crashed summary must not leave a file stuck in
    "готовится" forever. Each file is claimed atomically by
    :func:`_process_extraction` / :func:`app.services.file_summary.summarize_workspace_file`
    so concurrent passes never double-process. At most ``limit`` files per pass.
    """
    cutoff = datetime.now(UTC) - timedelta(
        seconds=settings.extract_timeout + _RECONCILE_GRACE_SECONDS
    )
    result = ReconcileResult()
    async with db.session_factory() as session:
        rows = (
            await session.execute(
                select(
                    WorkspaceFile.id,
                    WorkspaceFile.user_id,
                    WorkspaceFile.project_id,
                    WorkspaceFile.extract_status,
                    WorkspaceFile.summary_status,
                )
                .where(
                    or_(
                        and_(
                            WorkspaceFile.extract_status.in_(["pending", "extracting"]),
                            WorkspaceFile.updated_at < cutoff,
                        ),
                        and_(
                            WorkspaceFile.summary_status.in_(["pending", "extracting"]),
                            WorkspaceFile.summary_updated_at < cutoff,
                        ),
                    )
                )
                .order_by(WorkspaceFile.updated_at)
                .limit(limit)
            )
        ).all()

    from app.services.file_summary import summarize_workspace_file

    for file_id, user_id, project_id, extract_status, summary_status in rows:
        if extract_status in ("pending", "extracting"):
            status = await _process_extraction(
                db,
                settings,
                user_id,
                project_id,
                file_id,
                reclaim_extracting=extract_status == "extracting",
            )
            if status == _FINAL:
                result.claimed += 1
                result.extract_ready += 1
                # Follow-through on the summary so a stuck file isn't left with a
                # dangling summary job. summarize_workspace_file claims atomically.
                summary_ok = await summarize_workspace_file(
                    db, settings, user_id, project_id, file_id
                )
                _tally_summary(result, summary_ok)
            elif status == "failed":
                result.claimed += 1
                result.extract_failed += 1
        else:
            # extract is already done; only the summary is stuck.
            summary_ok = await summarize_workspace_file(
                db,
                settings,
                user_id,
                project_id,
                file_id,
                reclaim_extracting=summary_status == "extracting",
            )
            _tally_summary(result, summary_ok)
            if summary_ok:
                result.claimed += 1
    return result


def _tally_summary(result: ReconcileResult, summary_ok: str | None) -> None:
    """Accumulate a summary outcome into the result counters."""
    if summary_ok == "ready":
        result.summary_ready += 1
    elif summary_ok == "failed":
        result.summary_failed += 1


# Process-wide guard so at most one reconciliation pass runs (or is queued) at a
# time; the DB-level atomic claims are the real safety net when multiple workers
# run, this only collapses repeated lazy triggers within one process.
_reconcile_lock = asyncio.Lock()
_reconcile_queued = False


async def run_reconcile_guarded(
    db: Database,
    settings: Settings,
    *,
    limit: int = 20,
    reason: str = "trigger",
) -> None:
    """Run one reconciliation pass guarded by a process-wide dedup flag.

    Best-effort and never raises: a failure logs and is swallowed so callers
    (startup or in-request triggers) never crash.
    """
    global _reconcile_queued
    if _reconcile_queued:
        return
    _reconcile_queued = True
    try:
        async with _reconcile_lock:
            result = await reconcile_stuck_extractions(db, settings, limit=limit)
        if result.claimed or result.extract_failed:
            logger.info(
                "reconcile_done",
                extra={
                    "reason": reason,
                    "claimed": result.claimed,
                    "extract_ready": result.extract_ready,
                    "extract_failed": result.extract_failed,
                    "summary_ready": result.summary_ready,
                    "summary_failed": result.summary_failed,
                },
            )
    except Exception:  # noqa: BLE001 - reconciliation must never break the caller
        logger.exception("reconcile_failed", extra={"reason": reason})
    finally:
        _reconcile_queued = False


def schedule_reconcile(
    db: Database,
    settings: Settings,
    *,
    limit: int = 20,
) -> None:
    """Fire-and-forget lazy reconciliation from within a request (BUG-019).

    Spawns a background asyncio task that is deduplicated by
    :func:`run_reconcile_guarded`; the request returns immediately.
    """
    asyncio.get_running_loop().create_task(
        run_reconcile_guarded(db, settings, limit=limit, reason="lazy")
    )


def build_extracted_text(row: WorkspaceFile) -> ExtractedText:
    """Public, always-anonymised view of a file's extracted text.

    Reads the anonymised text precomputed at extraction time (P0.1). Legacy
    rows extracted before that column existed fall back to a one-off
    ``anonymize`` call so their previews keep working.
    """
    raw_meta = row.extract_meta if isinstance(row.extract_meta, dict) else {}
    policy = raw_meta.get("policy", DEFAULT_POLICY)
    text: str | None = None
    redactions = 0
    if row.extract_status == _FINAL:
        if row.anonymized_text:
            text = row.anonymized_text
            redactions = row.anonymized_redactions
        elif row.extracted_text:
            text, redactions = anonymize(row.extracted_text, policy)
    meta = dict(raw_meta)
    meta["redactions"] = redactions
    return ExtractedText(
        status="pending" if row.extract_status == "extracting" else row.extract_status,
        text=text,
        redactions=redactions,
        policy=policy,
        meta=meta,
        error=row.extract_error,
    )


# Text responses change only on (re)extraction, so a weak ETag built from the
# extraction stamp + status + redaction count is stable between requests. This
# enables 304 responses (Viewer-load P0.2) without any server-side state.
TEXT_CACHE_CONTROL = "private, max-age=60"


def extracted_text_etag(
    row: WorkspaceFile,
    data: ExtractedText,
    offset: int = 0,
    limit: int | None = None,
) -> str:
    """Weak ETag for a file's extracted-text response (per page)."""
    stamp = row.extracted_at.isoformat() if row.extracted_at else "none"
    return f'W/"{row.id}-{stamp}-{data.status}-{data.redactions}-{offset}-{limit}"'


def page_extracted_text(data: ExtractedText, offset: int, limit: int | None) -> ExtractedText:
    """Slice the text for pagination (P1.3) and annotate ``meta`` with totals.

    ``limit=None`` and ``offset=0`` returns the full text unchanged. Otherwise
    ``text`` carries the requested window and ``meta`` gains ``text_total``,
    ``offset``, ``limit`` and ``has_more`` so the client can load the next page.
    """
    if offset == 0 and limit is None:
        return data
    if data.text is None:
        return data
    total = len(data.text)
    start = min(offset, total)
    end = total if limit is None else min(start + limit, total)
    meta = dict(data.meta)
    meta.update(
        {
            "text_total": total,
            "offset": start,
            "limit": limit,
            "has_more": end < total,
        }
    )
    return data.model_copy(update={"text": data.text[start:end], "meta": meta})
