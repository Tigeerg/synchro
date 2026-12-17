"""Lexical search over document chunks for the `search_documents` skill (RAG 5.2).

PostgreSQL uses full-text search (`to_tsvector('simple', ...)` + `ts_rank` with
parameterised sanitised terms); SQLite / unknown binds use case-insensitive
Unicode word matching and scoring in Python. Results are owner-scoped, carry the
file path/name and line range, and are clipped/budgeted before returning.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections import Counter
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.doc_chunk import DocChunk
from app.models.user import User
from app.models.workspace import WorkspaceFile

logger = logging.getLogger(__name__)

DEFAULT_LIMIT = 5
MAX_LIMIT = 10
MAX_TEXT_CHARS = 800
MAX_TOTAL_CHARS = 6_000
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


def extract_terms(query: str) -> list[str]:
    """Unicode words (letters/digits) lowercased, unique, in original order."""
    if not isinstance(query, str):
        return []
    terms: list[str] = []
    seen: set[str] = set()
    for token in _WORD_RE.findall(query.lower()):
        if token in seen:
            continue
        seen.add(token)
        terms.append(token)
    return terms


def _is_postgresql(session: AsyncSession) -> bool:
    try:
        dialect = session.get_bind().dialect.name
    except Exception:  # noqa: BLE001 - unknown bind -> safe fallback branch
        bind = getattr(session, "bind", None)
        dialect = getattr(getattr(bind, "dialect", None), "name", None)
    return dialect == "postgresql"


def _normalize_file_ids(file_ids: Any) -> list[uuid.UUID] | None:
    if file_ids is None:
        return None
    normalized: list[uuid.UUID] = []
    for raw in file_ids:
        normalized.append(raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw)))
    return normalized


def _clip_text(value: str, limit: int = MAX_TEXT_CHARS) -> str:
    if len(value) <= limit:
        return value
    if limit <= 3:
        return value[:limit]
    return value[: limit - 3] + "..."


def _format_items(items: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Clip text to 800 chars and keep the total result text within 6000 chars."""
    results: list[dict[str, Any]] = []
    total_chars = 0
    for item in items:
        if len(results) >= limit:
            break
        value = str(item.get("text") or "")
        clipped = _clip_text(value)
        if total_chars + len(clipped) > MAX_TOTAL_CHARS:
            remaining = MAX_TOTAL_CHARS - total_chars
            if remaining <= 3:
                break
            clipped = value[: remaining - 3] + "..."
        results.append(
            {
                "file_id": str(item["file_id"]),
                "path": item["path"],
                "name": item["name"],
                "start_line": int(item["start_line"]),
                "end_line": int(item["end_line"]),
                "text": clipped,
                "score": float(item["score"]),
                "chunk_no": int(item["chunk_no"]),
            }
        )
        total_chars += len(clipped)
    return results


def _score_text(value: str, terms: list[str]) -> float:
    tokens = _WORD_RE.findall((value or "").lower())
    counts = Counter(tokens)
    return float(sum(counts.get(term, 0) for term in terms))


async def search_chunks(
    session: AsyncSession,
    user: User,
    query: str,
    *,
    file_ids: Any = None,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """Find the best lexical chunk matches for ``query`` within the user's files."""
    terms = extract_terms(query)
    if not terms:
        return []
    try:
        limit_value = max(1, min(int(limit), MAX_LIMIT))
    except (TypeError, ValueError):
        limit_value = DEFAULT_LIMIT
    try:
        normalized_ids = _normalize_file_ids(file_ids)
    except (TypeError, ValueError):
        return []
    if normalized_ids is not None and not normalized_ids:
        return []

    if _is_postgresql(session):
        try:
            return await _search_postgres(session, user, terms, normalized_ids, limit_value)
        except Exception:  # noqa: BLE001 - keep the skill alive if FTS query fails
            logger.exception("doc_search_postgres_failed")
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001
                pass
    return await _search_fallback(session, user, terms, normalized_ids, limit_value)


async def _search_fallback(
    session: AsyncSession,
    user: User,
    terms: list[str],
    file_ids: list[uuid.UUID] | None,
    limit: int,
) -> list[dict[str, Any]]:
    conditions = [DocChunk.user_id == user.id, WorkspaceFile.user_id == user.id]
    if file_ids is not None:
        conditions.append(DocChunk.file_id.in_(file_ids))
    rows = (
        await session.execute(
            select(
                DocChunk.file_id,
                WorkspaceFile.path,
                WorkspaceFile.name,
                DocChunk.start_line,
                DocChunk.end_line,
                DocChunk.text,
                DocChunk.chunk_no,
            )
            .join(WorkspaceFile, WorkspaceFile.id == DocChunk.file_id)
            .where(*conditions)
        )
    ).all()
    scored: list[dict[str, Any]] = []
    for row in rows:
        score = _score_text(row.text or "", terms)
        if score <= 0:
            continue
        scored.append(
            {
                "file_id": row.file_id,
                "path": row.path,
                "name": row.name,
                "start_line": row.start_line,
                "end_line": row.end_line,
                "text": row.text or "",
                "score": score,
                "chunk_no": row.chunk_no,
            }
        )
    scored.sort(key=lambda item: (-item["score"], str(item["file_id"]), item["chunk_no"]))
    return _format_items(scored, limit)


async def _search_postgres(
    session: AsyncSession,
    user: User,
    terms: list[str],
    file_ids: list[uuid.UUID] | None,
    limit: int,
) -> list[dict[str, Any]]:
    # Terms are already sanitised to Unicode letters/digits, so OR-joining them
    # into a tsquery string cannot inject tsquery syntax; the value is still
    # passed as a bind parameter.
    tsquery = " | ".join(terms)
    sql = (
        "SELECT dc.file_id AS file_id, wf.path AS path, wf.name AS name, "
        "dc.start_line AS start_line, dc.end_line AS end_line, dc.text AS text, "
        "ts_rank(to_tsvector('simple', dc.text), to_tsquery('simple', :tsq)) AS score, "
        "dc.chunk_no AS chunk_no "
        "FROM doc_chunks dc JOIN workspace_files wf ON wf.id = dc.file_id "
        "WHERE dc.user_id = :uid AND wf.user_id = :uid "
        "AND to_tsvector('simple', dc.text) @@ to_tsquery('simple', :tsq)"
    )
    params: dict[str, Any] = {"uid": user.id, "tsq": tsquery, "limit": limit}
    if file_ids is not None:
        placeholders = []
        for index, file_id in enumerate(file_ids):
            key = f"fid{index}"
            placeholders.append(f":{key}")
            params[key] = file_id
        sql += f" AND dc.file_id IN ({', '.join(placeholders)})"
    sql += " ORDER BY score DESC, dc.file_id ASC, dc.chunk_no ASC LIMIT :limit"
    rows = (await session.execute(text(sql), params)).mappings().all()
    items = [
        {
            "file_id": row["file_id"],
            "path": row["path"],
            "name": row["name"],
            "start_line": row["start_line"],
            "end_line": row["end_line"],
            "text": row["text"] or "",
            "score": row["score"] or 0,
            "chunk_no": row["chunk_no"],
        }
        for row in rows
    ]
    return _format_items(items, limit)
