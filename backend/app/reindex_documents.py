"""CLI: backfill document chunks for existing workspace files (RAG step 5.3).

Run from ``backend/``:

    python -m app.reindex_documents [--limit N]

For each extractable file of every user:
- ``pending``/``failed`` -> extract text via ``auto_extract`` and then re-index;
- ``ready`` -> re-index the stored chunks as-is;
- unsupported/non-extractable files and files currently ``extracting`` are skipped.

The pass is idempotent: re-indexing replaces a file's chunks and never duplicates
them. ``--limit`` caps the number of eligible files processed per pass (skipped
files do not consume the limit), so large databases can be backfilled in batches.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from dataclasses import dataclass

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.database import Database
from app.models.workspace import WorkspaceFile
from app.services import doc_chunks, workspace_extract
from app.services.doc_chunks import reindex_file_chunks
from app.services.document_extract import is_extractable
from app.services.workspace import current_version_condition
from app.services.workspace_extract import auto_extract

logger = logging.getLogger(__name__)

_SKIP_STATUSES = frozenset({"unsupported", "extracting"})
_ORIGINAL_AUTO_EXTRACT = auto_extract
_ORIGINAL_REINDEX = reindex_file_chunks


async def _extract(db: Database, settings: Settings, user_id, project_id, file_id) -> None:
    # Honour overrides on either this module or the service module (tests/tools).
    fn = (
        auto_extract
        if auto_extract is not _ORIGINAL_AUTO_EXTRACT
        else workspace_extract.auto_extract
    )
    await fn(db, settings, user_id, project_id, file_id)


async def _reindex(db: Database, user_id, file_id) -> int:
    fn = (
        reindex_file_chunks
        if reindex_file_chunks is not _ORIGINAL_REINDEX
        else doc_chunks.reindex_file_chunks
    )
    return await fn(db, user_id, file_id)


@dataclass
class BackfillResult:
    scanned: int = 0
    skipped: int = 0
    processed: int = 0
    extracted: int = 0
    extract_failed: int = 0
    reindexed: int = 0
    failed: int = 0
    chunks: int = 0


async def _read_status(db: Database, file_id) -> str | None:
    async with db.session_factory() as session:
        return await session.scalar(
            select(WorkspaceFile.extract_status).where(WorkspaceFile.id == file_id)
        )


async def backfill_documents(
    db: Database,
    settings: Settings,
    limit: int | None = None,
) -> BackfillResult:
    """Re-index existing workspace documents for all users (idempotent)."""
    result = BackfillResult()
    limit_value = None if limit is None else max(0, int(limit))

    async with db.session_factory() as session:
        rows = (
            await session.execute(
                select(
                    WorkspaceFile.id,
                    WorkspaceFile.user_id,
                    WorkspaceFile.project_id,
                    WorkspaceFile.name,
                    WorkspaceFile.extract_status,
                )
                .where(current_version_condition())
                .order_by(WorkspaceFile.created_at, WorkspaceFile.id)
            )
        ).all()

    for file_id, user_id, project_id, name, status in rows:
        if limit_value is not None and result.processed >= limit_value:
            break
        result.scanned += 1
        if (
            not name
            or not is_extractable(name)
            or status in _SKIP_STATUSES
            or status not in ("pending", "failed", "ready")
        ):
            result.skipped += 1
            continue
        result.processed += 1
        try:
            if status in ("pending", "failed"):
                await _extract(db, settings, user_id, project_id, file_id)
                final_status = await _read_status(db, file_id)
                if final_status == "ready":
                    result.extracted += 1
                elif final_status == "failed":
                    result.extract_failed += 1
            chunks = await _reindex(db, user_id, file_id)
            result.reindexed += 1
            result.chunks += chunks
        except Exception:  # noqa: BLE001 - one bad file must not abort the backfill
            result.failed += 1
            logger.exception(
                "reindex_documents_file_failed",
                extra={
                    "file_id": str(file_id),
                    "user_id": str(user_id),
                    "project_id": str(project_id),
                },
            )

    logger.info(
        "reindex_documents_done",
        extra={
            "scanned": result.scanned,
            "skipped": result.skipped,
            "processed": result.processed,
            "extracted": result.extracted,
            "extract_failed": result.extract_failed,
            "reindexed": result.reindexed,
            "failed": result.failed,
            "chunks": result.chunks,
        },
    )
    return result


async def _run(limit: int | None) -> BackfillResult:
    settings = get_settings()
    database = Database(settings)
    try:
        if settings.database_url.startswith("sqlite"):
            await database.create_all()
        result = await backfill_documents(database, settings, limit=limit)
        print(
            " ".join(
                [
                    f"scanned={result.scanned}",
                    f"skipped={result.skipped}",
                    f"processed={result.processed}",
                    f"extracted={result.extracted}",
                    f"extract_failed={result.extract_failed}",
                    f"reindexed={result.reindexed}",
                    f"failed={result.failed}",
                    f"chunks={result.chunks}",
                ]
            )
        )
        return result
    finally:
        await database.dispose()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(
        description="Backfill document chunks for existing workspace files."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="maximum number of eligible files to process in this pass (default: all)",
    )
    args = parser.parse_args()
    asyncio.run(_run(args.limit))


if __name__ == "__main__":
    main()
