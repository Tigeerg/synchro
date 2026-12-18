"""Embedding backfill for document chunks (RAG step 5.4b).

Stores vectors produced by the OpenAI-compatible embeddings client in
``doc_chunks.embedding`` (JSON list of floats) together with the model name and
timestamp. Missing/outdated chunks are selected in a stable order, sent in
batches and committed batch-by-batch so a provider failure never loses already
computed vectors. Texts and credentials are never logged.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.doc_chunk import DocChunk
from app.services import embeddings as embeddings_service
from app.services.embeddings import EmbeddingError, embed_texts, embeddings_ready

logger = logging.getLogger(__name__)

_ORIGINAL_EMBED_TEXTS = embed_texts


@dataclass
class EmbedResult:
    chunks_found: int = 0
    embedded: int = 0
    failed: int = 0
    batches: int = 0
    errors: list[str] = field(default_factory=list)


async def _call_embed_texts(settings: Settings, texts: list[str]) -> list[list[float]]:
    # Allow tests/tools to patch either this module or services.embeddings.
    fn = embed_texts if embed_texts is not _ORIGINAL_EMBED_TEXTS else embeddings_service.embed_texts
    return await fn(settings, texts)


def _normalize_uuid(value: object) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def _normalize_file_ids(file_ids: object) -> list[uuid.UUID]:
    return [_normalize_uuid(item) for item in file_ids]  # type: ignore[union-attr]


def _session_factory(source: object) -> async_sessionmaker[AsyncSession] | None:
    factory = getattr(source, "session_factory", None)
    if factory is not None:
        return factory
    if isinstance(source, AsyncSession):
        bind = source.bind
        if bind is not None:
            return async_sessionmaker(bind=bind, expire_on_commit=False, class_=AsyncSession)
    return None


def _model_name(settings: Settings) -> str:
    return str(getattr(settings, "embeddings_model", "") or "").strip()


def _batch_size(settings: Settings) -> int:
    try:
        value = int(getattr(settings, "embeddings_batch_size", 32))
    except (TypeError, ValueError):
        value = 32
    return max(1, min(value, 128))


async def _embed_pending_in_session(
    session: AsyncSession,
    settings: Settings,
    *,
    file_ids: object = None,
    user_id: object = None,
    limit: int | None = None,
) -> EmbedResult:
    result = EmbedResult()
    model = _model_name(settings)
    conditions = [
        or_(
            DocChunk.embedding.is_(None),
            DocChunk.embedding_model.is_(None),
            DocChunk.embedding_model != model,
        )
    ]
    if file_ids is not None:
        normalized_files = _normalize_file_ids(file_ids)
        if not normalized_files:
            return result
        conditions.append(DocChunk.file_id.in_(normalized_files))
    if user_id is not None:
        conditions.append(DocChunk.user_id == _normalize_uuid(user_id))

    statement = select(DocChunk).where(*conditions).order_by(DocChunk.file_id, DocChunk.chunk_no)
    if limit is not None:
        try:
            limit_value = max(0, int(limit))
        except (TypeError, ValueError):
            limit_value = 0
        statement = statement.limit(limit_value)

    rows = list((await session.scalars(statement)).all())
    result.chunks_found = len(rows)
    if not rows:
        return result

    # Capture ids/texts before any batch commit so expiring sessions are safe.
    work = [(row.id, row.text) for row in rows]
    batch_size = _batch_size(settings)

    for offset in range(0, len(work), batch_size):
        batch = work[offset : offset + batch_size]
        result.batches += 1
        try:
            vectors = await _call_embed_texts(settings, [text for _id, text in batch])
            if len(vectors) != len(batch):
                raise EmbeddingError(
                    "провайдер эмбеддингов вернул неверное число векторов: "
                    f"ожидалось {len(batch)}, получено {len(vectors)}"
                )
        except EmbeddingError as exc:
            message = str(exc) or "ошибка эмбеддингов"
            result.failed += len(batch)
            result.errors.append(message)
            logger.warning(
                "doc_embeddings_batch_failed",
                extra={
                    "batch": result.batches,
                    "failed": len(batch),
                    "error": message,
                },
            )
            break

        ids = [chunk_id for chunk_id, _text in batch]
        batch_rows = list(
            (await session.scalars(select(DocChunk).where(DocChunk.id.in_(ids)))).all()
        )
        by_id = {row.id: row for row in batch_rows}
        now = datetime.now(UTC)
        updated = 0
        for (chunk_id, _text), vector in zip(batch, vectors, strict=True):
            row = by_id.get(chunk_id)
            if row is None:
                continue
            row.embedding = [float(value) for value in vector]
            row.embedding_model = model
            row.embedded_at = now
            updated += 1
        await session.commit()
        result.embedded += updated

    return result


async def embed_pending_chunks(
    db_or_session: object,
    settings: Settings,
    *,
    file_ids: object = None,
    user_id: object = None,
    limit: int | None = None,
) -> EmbedResult:
    """Embed chunks without a current embedding/model; commits after each batch."""
    if not embeddings_ready(settings):
        raise EmbeddingError("эмбеддинги не настроены")

    if isinstance(db_or_session, AsyncSession):
        return await _embed_pending_in_session(
            db_or_session,
            settings,
            file_ids=file_ids,
            user_id=user_id,
            limit=limit,
        )

    factory = _session_factory(db_or_session)
    if factory is None:
        raise TypeError("embed_pending_chunks requires a Database or AsyncSession")
    async with factory() as session:
        return await _embed_pending_in_session(
            session,
            settings,
            file_ids=file_ids,
            user_id=user_id,
            limit=limit,
        )


async def embed_file_chunks(
    db_or_session: object,
    settings: Settings,
    file_id: object,
) -> int:
    """Convenience wrapper: embed pending chunks of one file and return count."""
    result = await embed_pending_chunks(
        db_or_session,
        settings,
        file_ids=[file_id],
    )
    return result.embedded


@dataclass
class _SessionDatabase:
    """Minimal ``Database``-compatible source backed by one session factory."""

    session_factory: async_sessionmaker[AsyncSession]


# Strong references keep fire-and-forget embedding tasks alive until they finish.
_embedding_tasks: set[asyncio.Task[None]] = set()


async def _run_scheduled_embedding(
    db: _SessionDatabase,
    settings: Settings,
    file_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    try:
        await embed_file_chunks(db, settings, file_id)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - background embedding must never crash the process
        logger.exception(
            "background_file_embedding_failed",
            extra={"file_id": str(file_id), "user_id": str(user_id)},
        )


async def schedule_file_embedding(
    db_or_session: object,
    settings: Settings,
    user_id: object,
    file_id: object,
) -> bool:
    """Schedule background embedding for a file's pending chunks (RAG 5.4c).

    Returns ``True`` only when a task was scheduled; with embeddings disabled it
    returns ``False`` without error. The task uses a separate session derived
    from the bind/session factory and never breaks the caller on failure.
    """
    try:
        if not embeddings_ready(settings):
            return False
        uid = _normalize_uuid(user_id)
        fid = _normalize_uuid(file_id)
        factory = _session_factory(db_or_session)
        if factory is None:
            return False
        db = _SessionDatabase(session_factory=factory)
        task = asyncio.get_running_loop().create_task(
            _run_scheduled_embedding(db, settings, fid, uid),
            name=f"file-embed-{fid}",
        )
        _embedding_tasks.add(task)
        task.add_done_callback(_embedding_tasks.discard)
        return True
    except Exception:  # noqa: BLE001 - scheduling must never break indexing/editing
        logger.exception("file_embedding_schedule_failed", extra={"file_id": str(file_id)})
        return False


async def wait_for_scheduled_embeddings() -> None:
    """Await all currently scheduled background embedding tasks (tests/shutdown)."""
    while _embedding_tasks:
        pending = list(_embedding_tasks)
        await asyncio.gather(*pending, return_exceptions=True)


async def cancel_scheduled_embeddings() -> None:
    """Cancel and await all scheduled background embedding tasks (app shutdown)."""
    pending = list(_embedding_tasks)
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
