"""Document fragments storage for RAG (step 5.1).

Stores chunked extracted text in ``doc_chunks`` for the future retrieval layer
(5.2+). Chunks are built from the anonymised text the model sees (fallback:
raw extracted text), replaced atomically on re-index and scoped by user/file.
"""

from __future__ import annotations

import bisect
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.doc_chunk import DocChunk
from app.models.workspace import WorkspaceFile

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200
MAX_CHUNKS_PER_FILE = 2000


@dataclass(frozen=True)
class Chunk:
    text: str
    start_line: int
    end_line: int


def split_into_chunks(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
    max_chunks: int = MAX_CHUNKS_PER_FILE,
    *,
    size: int | None = None,
) -> list[Chunk]:
    """Split ``text`` into deterministic chunks with line numbers and overlap.

    Boundaries prefer the last newline (then whitespace) near the limit; a very
    long line is hard-sliced. ``start_line``/``end_line`` are 1-based line
    numbers in the original text. Empty/whitespace-only text yields ``[]``.
    ``size`` is an optional alias for ``chunk_size``.
    """
    if size is not None:
        chunk_size = size
    if not isinstance(text, str) or not text.strip():
        return []
    if chunk_size < 1:
        raise ValueError("chunk_size must be >= 1")
    if overlap < 0:
        raise ValueError("overlap must be >= 0")
    if max_chunks < 1:
        return []
    if overlap >= chunk_size:
        overlap = max(0, chunk_size // 4)

    length = len(text)
    newlines = [index for index, char in enumerate(text) if char == "\n"]

    def line_at(offset: int) -> int:
        return bisect.bisect_right(newlines, offset - 1) + 1

    chunks: list[Chunk] = []
    start = 0
    while start < length and len(chunks) < max_chunks:
        while start < length and text[start].isspace():
            start += 1
        if start >= length:
            break

        hard_end = min(start + chunk_size, length)
        if hard_end >= length:
            end = length
        else:
            min_boundary = start + max(1, chunk_size // 2)
            newline_at = text.rfind("\n", min_boundary, hard_end)
            if newline_at != -1:
                end = newline_at
            else:
                space_at = max(
                    text.rfind(" ", min_boundary, hard_end),
                    text.rfind("\t", min_boundary, hard_end),
                )
                end = space_at if space_at != -1 else hard_end
            if end <= start:
                end = hard_end

        raw = text[start:end]
        stripped_left = len(raw) - len(raw.lstrip())
        stripped_right = len(raw.rstrip())
        if stripped_right > stripped_left:
            effective_start = start + stripped_left
            effective_end = start + stripped_right
            chunk_text = text[effective_start:effective_end]
            chunks.append(
                Chunk(
                    text=chunk_text,
                    start_line=line_at(effective_start),
                    end_line=line_at(effective_end - 1),
                )
            )

        if end >= length:
            break
        next_start = end - overlap
        if next_start <= start:
            next_start = end
        start = next_start
    return chunks


async def delete_file_chunks(session: AsyncSession, file_id: uuid.UUID) -> None:
    """Delete stored chunks for a file inside the caller's transaction."""
    normalized_id = file_id if isinstance(file_id, uuid.UUID) else uuid.UUID(str(file_id))
    await session.execute(delete(DocChunk).where(DocChunk.file_id == normalized_id))


async def _reindex_in_session(session: AsyncSession, user_id: uuid.UUID, file_id: uuid.UUID) -> int:
    row = await session.get(WorkspaceFile, file_id)
    text = ""
    if row is not None:
        text = row.anonymized_text or row.extracted_text or ""
    chunks = split_into_chunks(text)
    await session.execute(delete(DocChunk).where(DocChunk.file_id == file_id))
    for chunk_no, chunk in enumerate(chunks):
        session.add(
            DocChunk(
                user_id=user_id,
                file_id=file_id,
                chunk_no=chunk_no,
                text=chunk.text,
                start_line=chunk.start_line,
                end_line=chunk.end_line,
            )
        )
    await session.commit()
    return len(chunks)


def _session_factory(source: object) -> async_sessionmaker[AsyncSession] | None:
    factory = getattr(source, "session_factory", None)
    if factory is not None:
        return factory
    if isinstance(source, AsyncSession):
        bind = source.bind
        if bind is not None:
            return async_sessionmaker(bind=bind, expire_on_commit=False, class_=AsyncSession)
    return None


async def reindex_file_chunks(source: object, user_id: uuid.UUID, file_id: uuid.UUID) -> int:
    """Replace all chunks of a file in a separate session; never raises.

    ``source`` may be the app ``Database`` (uses ``session_factory``) or an
    ``AsyncSession`` whose bind provides a session factory (used by ``edit_file``).
    Errors are logged and reported as 0 chunks so extraction/saving is not broken.
    """
    try:
        normalized_user_id = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
        normalized_file_id = file_id if isinstance(file_id, uuid.UUID) else uuid.UUID(str(file_id))
        factory = _session_factory(source)
        if factory is not None:
            async with factory() as session:
                return await _reindex_in_session(session, normalized_user_id, normalized_file_id)
        if isinstance(source, AsyncSession):
            # Fallback for a session without a bind (e.g. weird test doubles).
            return await _reindex_in_session(source, normalized_user_id, normalized_file_id)
        raise TypeError("reindex_file_chunks requires a Database or AsyncSession")
    except Exception:  # noqa: BLE001 - indexing must never break extraction/saving
        logger.exception("doc_chunks_reindex_failed", extra={"file_id": str(file_id)})
        return 0
