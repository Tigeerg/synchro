"""Lexical search over document chunks for the `search_documents` skill (RAG 5.2).

PostgreSQL uses full-text search (`to_tsvector('simple', ...)` + `ts_rank` with
parameterised sanitised terms); SQLite / unknown binds use case-insensitive
Unicode word matching and scoring in Python. Results are owner-scoped, carry the
file path/name and line range, and are clipped/budgeted before returning.
"""

from __future__ import annotations

import logging
import math
import re
import uuid
from collections import Counter
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.doc_chunk import DocChunk
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services import embeddings as embeddings_service
from app.services.embeddings import embed_query, embeddings_ready
from app.services.workspace import current_version_condition

logger = logging.getLogger(__name__)

DEFAULT_LIMIT = 5
MAX_LIMIT = 10
MAX_TEXT_CHARS = 800
MAX_TOTAL_CHARS = 6_000
MAX_VECTOR_CANDIDATES = 5000
VECTOR_MIN_COSINE = 0.2
HYBRID_WEIGHT = 0.5
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_ORIGINAL_EMBED_QUERY = embed_query

# Common Russian endings (longest first) for the lightweight stemmer used to
# match inflected forms ("договора"/"договору" ↔ "договор"). It is intentionally
# conservative: never reduce a word below three characters and only for
# Cyrillic tokens, so identifiers/codes stay exact.
_RU_ENDINGS: tuple[str, ...] = (
    "иями",
    "ями",
    "ами",
    "ией",
    "его",
    "ого",
    "ему",
    "ому",
    "ыми",
    "ими",
    "ых",
    "их",
    "ая",
    "яя",
    "ое",
    "ее",
    "ые",
    "ие",
    "ую",
    "юю",
    "ой",
    "ый",
    "ий",
    "ей",
    "ом",
    "ем",
    "ам",
    "ям",
    "ах",
    "ях",
    "ию",
    "ью",
    "ия",
    "ья",
    "ье",
    "ов",
    "ев",
    "а",
    "я",
    "о",
    "е",
    "и",
    "ы",
    "у",
    "ю",
    "ь",
    "й",
)
_QUERY_STOPWORDS = frozenset(
    {
        "и",
        "в",
        "во",
        "на",
        "с",
        "со",
        "по",
        "для",
        "как",
        "что",
        "это",
        "не",
        "из",
        "или",
        "а",
        "к",
        "о",
        "об",
        "от",
        "до",
        "за",
        "при",
        "же",
        "ли",
        "бы",
        "то",
        "про",
        "чем",
        "где",
        "когда",
        "какой",
        "какая",
        "какие",
        "есть",
        "было",
        "были",
        "будет",
        "сказано",
        "написано",
        "указано",
        "говорится",
    }
)


def normalize_word(value: str) -> str:
    return value.lower().replace("ё", "е")


def stem_term(term: str) -> str:
    """Best-effort Russian suffix stripper for search matching."""
    word = normalize_word(term)
    if len(word) < 4 or not re.search(r"[а-я]", word):
        return word
    for ending in _RU_ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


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


def query_terms(query: str) -> list[str]:
    """Search terms without Russian service words (keeps all if only stopwords)."""
    terms = [normalize_word(item) for item in extract_terms(query)]
    meaningful = [item for item in terms if item not in _QUERY_STOPWORDS]
    return meaningful or terms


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
    tokens = _WORD_RE.findall(normalize_word(value or ""))
    counts = Counter(tokens)
    stem_counts = Counter(stem_term(token) for token in tokens)
    score = 0.0
    for term in terms:
        normalized = normalize_word(term)
        exact = counts.get(normalized, 0)
        stem = stem_term(normalized)
        morphological = max(0, stem_counts.get(stem, 0) - exact)
        score += exact + 0.6 * morphological
    return float(score)


def _rerank_candidates(
    items: list[dict[str, Any]],
    query: str,
    terms: list[str],
    limit: int,
) -> list[dict[str, Any]]:
    """Deterministically rerank top candidates by query coverage and proximity.

    The original hybrid/lexical ``score`` is kept for compatibility; ordering
    uses a small rerank score that rewards exact stem coverage, adjacent query
    terms (phrase proximity) and a file-name match. This is intentionally
    lexical and free of external calls, so retrieval stays fast and offline.
    """
    if not items or limit <= 0:
        return []
    normalized_terms: list[str] = []
    for term in terms:
        value = normalize_word(term)
        if value and value not in normalized_terms:
            normalized_terms.append(value)
    if not normalized_terms:
        return items[:limit]
    raw_scores = [max(0.0, float(item.get("score") or 0.0)) for item in items]
    max_raw = max(raw_scores) or 1.0

    def score_item(item: dict[str, Any], raw_score: float) -> float:
        text = normalize_word(str(item.get("text") or ""))
        tokens = _WORD_RE.findall(text)
        token_set = set(tokens)
        stem_set = {stem_term(token) for token in tokens}
        covered = 0
        for term in normalized_terms:
            stem = stem_term(term)
            if term in token_set or stem in stem_set:
                covered += 1
        coverage = covered / len(normalized_terms)
        adjacency = (
            1.0
            if len(normalized_terms) >= 2
            and any(
                f"{left} {right}" in text
                for left, right in zip(normalized_terms, normalized_terms[1:], strict=False)
            )
            else 0.0
        )
        path = normalize_word(str(item.get("path") or item.get("name") or ""))
        path_hit = (
            1.0
            if any(term in path or stem_term(term) in path for term in normalized_terms)
            else 0.0
        )
        return (raw_score / max_raw) * 0.82 + coverage * 0.12 + adjacency * 0.04 + path_hit * 0.02

    decorated = list(enumerate(items))
    decorated.sort(
        key=lambda pair: (
            -score_item(pair[1], raw_scores[pair[0]]),
            -raw_scores[pair[0]],
            str(pair[1].get("file_id") or ""),
            int(pair[1].get("chunk_no") or 0),
        )
    )
    return [item for _index, item in decorated[:limit]]


async def search_chunks(
    session: AsyncSession,
    user: User,
    query: str,
    *,
    file_ids: Any = None,
    limit: int = DEFAULT_LIMIT,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Find the best lexical (+ optional semantic) chunk matches for ``query``."""
    terms = query_terms(query)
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

    hybrid_possible = settings is not None and embeddings_ready(settings)
    vector_rows: list[dict[str, Any]] = []
    if hybrid_possible:
        try:
            vector_rows = await _vector_candidates(
                session,
                user,
                _settings_model(settings),
                normalized_ids,
            )
        except Exception:  # noqa: BLE001 - keep search alive without vectors
            logger.warning("doc_search_vector_candidates_failed")
            vector_rows = []

    hybrid = bool(vector_rows)
    lexical_limit = MAX_VECTOR_CANDIDATES if hybrid else max(20, limit_value * 4)
    lexical_items = await _lexical_candidates(
        session,
        user,
        terms,
        normalized_ids,
        lexical_limit,
    )
    if not hybrid:
        reranked = _rerank_candidates(lexical_items, query, terms, limit_value)
        return _format_items(reranked, limit_value)

    assert settings is not None  # narrowed by hybrid_possible above
    try:
        query_vector_raw = await _call_embed_query(settings, query)
    except Exception as exc:  # noqa: BLE001 - fallback to lexical on provider errors
        logger.warning(
            "doc_search_embedding_query_failed",
            extra={"error_type": type(exc).__name__},
        )
        reranked = _rerank_candidates(lexical_items, query, terms, limit_value)
        return _format_items(reranked, limit_value)
    dimensions = _settings_dimensions(settings)
    query_vector = _validated_vector(query_vector_raw, dimensions)
    if query_vector is None:
        logger.warning("doc_search_embedding_query_invalid")
        reranked = _rerank_candidates(lexical_items, query, terms, limit_value)
        return _format_items(reranked, limit_value)
    hybrid_items = _hybrid_candidates(
        lexical_items,
        vector_rows,
        query_vector,
        dimensions,
    )
    if hybrid_items is None:
        reranked = _rerank_candidates(lexical_items, query, terms, limit_value)
        return _format_items(reranked, limit_value)
    reranked = _rerank_candidates(hybrid_items, query, terms, limit_value)
    return _format_items(reranked, limit_value)


def _settings_model(settings: Settings) -> str:
    return str(getattr(settings, "embeddings_model", "") or "").strip()


def _settings_dimensions(settings: Settings) -> int:
    try:
        value = int(getattr(settings, "embeddings_dimensions", 1536))
    except (TypeError, ValueError):
        return 1536
    return value if value > 0 else 1536


async def _call_embed_query(settings: Settings, query: str) -> Any:
    # Allow tests/tools to patch either this module or services.embeddings.
    fn = embed_query if embed_query is not _ORIGINAL_EMBED_QUERY else embeddings_service.embed_query
    return await fn(settings, query)


def _validated_vector(value: object, dimensions: int) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != dimensions:
        return None
    vector: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            return None
        number = float(item)
        if not math.isfinite(number):
            return None
        vector.append(number)
    return vector


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for a, b in zip(left, right, strict=True):
        dot += a * b
        left_norm += a * a
        right_norm += b * b
    if left_norm <= 0 or right_norm <= 0:
        return 0.0
    value = dot / math.sqrt(left_norm * right_norm)
    if not math.isfinite(value):
        return 0.0
    return max(-1.0, min(1.0, value))


async def _lexical_candidates(
    session: AsyncSession,
    user: User,
    terms: list[str],
    file_ids: list[uuid.UUID] | None,
    max_candidates: int | None,
) -> list[dict[str, Any]]:
    if _is_postgresql(session):
        try:
            return await _search_postgres(session, user, terms, file_ids, max_candidates)
        except Exception:  # noqa: BLE001 - keep the skill alive if FTS query fails
            logger.exception("doc_search_postgres_failed")
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001
                pass
    return await _search_fallback(session, user, terms, file_ids, max_candidates)


async def _vector_candidates(
    session: AsyncSession,
    user: User,
    model: str,
    file_ids: list[uuid.UUID] | None,
) -> list[dict[str, Any]]:
    conditions = [
        DocChunk.user_id == user.id,
        WorkspaceFile.user_id == user.id,
        current_version_condition(),
        DocChunk.embedding_model == model,
        DocChunk.embedding.is_not(None),
    ]
    if file_ids is not None:
        conditions.append(DocChunk.file_id.in_(file_ids))
    rows = (
        await session.execute(
            select(
                DocChunk.id.label("chunk_id"),
                DocChunk.file_id,
                WorkspaceFile.path,
                WorkspaceFile.name,
                DocChunk.start_line,
                DocChunk.end_line,
                DocChunk.text,
                DocChunk.chunk_no,
                DocChunk.embedding,
            )
            .join(WorkspaceFile, WorkspaceFile.id == DocChunk.file_id)
            .where(*conditions)
            .order_by(DocChunk.file_id, DocChunk.chunk_no)
            .limit(MAX_VECTOR_CANDIDATES)
        )
    ).all()
    return [
        {
            "chunk_id": row.chunk_id,
            "file_id": row.file_id,
            "path": row.path,
            "name": row.name,
            "start_line": row.start_line,
            "end_line": row.end_line,
            "text": row.text or "",
            "chunk_no": row.chunk_no,
            "embedding": row.embedding,
        }
        for row in rows
    ]


def _hybrid_candidates(
    lexical_items: list[dict[str, Any]],
    vector_rows: list[dict[str, Any]],
    query_vector: list[float],
    dimensions: int,
) -> list[dict[str, Any]] | None:
    candidates: dict[Any, dict[str, Any]] = {}
    max_lexical = 0.0
    for item in lexical_items:
        entry = dict(item)
        raw_score = float(entry.get("score") or 0.0)
        max_lexical = max(max_lexical, raw_score)
        entry["_lexical_raw"] = raw_score
        entry["_vector_raw"] = 0.0
        candidates[entry["chunk_id"]] = entry

    valid_vectors = 0
    for row in vector_rows:
        vector = _validated_vector(row.get("embedding"), dimensions)
        if vector is None:
            continue
        valid_vectors += 1
        cosine = _cosine_similarity(query_vector, vector)
        clamped = max(0.0, min(1.0, cosine))
        chunk_id = row["chunk_id"]
        if chunk_id in candidates:
            candidates[chunk_id]["_vector_raw"] = clamped
        elif cosine >= VECTOR_MIN_COSINE:
            candidates[chunk_id] = {
                "chunk_id": chunk_id,
                "file_id": row["file_id"],
                "path": row["path"],
                "name": row["name"],
                "start_line": row["start_line"],
                "end_line": row["end_line"],
                "text": row["text"],
                "chunk_no": row["chunk_no"],
                "_lexical_raw": 0.0,
                "_vector_raw": clamped,
            }
    if valid_vectors == 0:
        return None

    results: list[dict[str, Any]] = []
    for entry in candidates.values():
        raw_lexical = float(entry.get("_lexical_raw", 0.0))
        raw_vector = float(entry.get("_vector_raw", 0.0))
        lexical_norm = raw_lexical / max_lexical if max_lexical > 0 else 0.0
        entry["score"] = HYBRID_WEIGHT * lexical_norm + HYBRID_WEIGHT * raw_vector
        results.append(entry)
    results.sort(
        key=lambda item: (
            -float(item["score"]),
            -float(item.get("_lexical_raw", 0.0)),
            str(item["file_id"]),
            int(item["chunk_no"]),
        )
    )
    return results


async def _search_fallback(
    session: AsyncSession,
    user: User,
    terms: list[str],
    file_ids: list[uuid.UUID] | None,
    max_candidates: int | None,
) -> list[dict[str, Any]]:
    conditions = [
        DocChunk.user_id == user.id,
        WorkspaceFile.user_id == user.id,
        current_version_condition(),
    ]
    if file_ids is not None:
        conditions.append(DocChunk.file_id.in_(file_ids))
    rows = (
        await session.execute(
            select(
                DocChunk.id.label("chunk_id"),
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
                "chunk_id": row.chunk_id,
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
    if max_candidates is not None:
        return scored[: max(0, int(max_candidates))]
    return scored


async def _search_postgres(
    session: AsyncSession,
    user: User,
    terms: list[str],
    file_ids: list[uuid.UUID] | None,
    max_candidates: int | None,
) -> list[dict[str, Any]]:
    # Terms are already sanitised to Unicode letters/digits, so OR-joining them
    # into a tsquery string cannot inject tsquery syntax; the value is still
    # passed as a bind parameter. PostgreSQL ships the built-in `russian`
    # Snowball dictionary: it stems inflected forms much better than `simple`.
    tsquery = " | ".join(terms)
    has_cyrillic = any(re.search(r"[а-яе]", term) for term in terms)
    fts_config = "russian" if has_cyrillic else "simple"
    sql = (
        "SELECT dc.id AS chunk_id, dc.file_id AS file_id, wf.path AS path, wf.name AS name, "
        "dc.start_line AS start_line, dc.end_line AS end_line, dc.text AS text, "
        f"ts_rank(to_tsvector('{fts_config}', dc.text), "
        f"to_tsquery('{fts_config}', :tsq)) AS score, "
        "dc.chunk_no AS chunk_no "
        "FROM doc_chunks dc JOIN workspace_files wf ON wf.id = dc.file_id "
        "WHERE dc.user_id = :uid AND wf.user_id = :uid "
        "AND NOT EXISTS ("
        "SELECT 1 FROM workspace_files newer "
        "WHERE newer.file_group_id = wf.file_group_id AND newer.version > wf.version"
        ") "
        f"AND to_tsvector('{fts_config}', dc.text) @@ "
        f"to_tsquery('{fts_config}', :tsq)"
    )
    params: dict[str, Any] = {"uid": user.id, "tsq": tsquery}
    if file_ids is not None:
        placeholders = []
        for index, file_id in enumerate(file_ids):
            key = f"fid{index}"
            placeholders.append(f":{key}")
            params[key] = file_id
        sql += f" AND dc.file_id IN ({', '.join(placeholders)})"
    sql += " ORDER BY score DESC, dc.file_id ASC, dc.chunk_no ASC"
    if max_candidates is not None:
        params["limit"] = max(0, int(max_candidates))
        sql += " LIMIT :limit"
    rows = (await session.execute(text(sql), params)).mappings().all()
    return [
        {
            "chunk_id": row["chunk_id"],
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
