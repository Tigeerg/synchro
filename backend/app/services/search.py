from __future__ import annotations

from datetime import datetime

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation, Message
from app.models.user import User
from app.schemas.chat import SearchHit, SearchResponse
from app.services.like import contains_pattern

MAX_SEARCH_RESULTS = 100


async def search_messages(
    session: AsyncSession,
    user: User,
    *,
    query: str,
    model: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
) -> SearchResponse:
    cleaned_query = query.strip()
    if not cleaned_query:
        return SearchResponse(items=[])
    limit = max(1, min(limit, MAX_SEARCH_RESULTS))
    try:
        is_postgres = session.get_bind().dialect.name == "postgresql"
    except Exception:  # noqa: BLE001 - fall back to ILIKE if the bind is unknown
        is_postgres = False
    if is_postgres:
        return await _search_postgres(
            session,
            user,
            cleaned_query,
            model=model,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
        )
    pattern = contains_pattern(cleaned_query)
    conditions = [
        Conversation.user_id == user.id,
        Message.content.ilike(pattern, escape="\\"),
    ]
    if model:
        conditions.append(or_(Conversation.model == model, Message.model == model))
    if date_from is not None:
        conditions.append(Message.created_at >= date_from)
    if date_to is not None:
        conditions.append(Message.created_at <= date_to)

    rows = (
        await session.execute(
            select(Message, Conversation.title)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(*conditions)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
    ).all()

    return SearchResponse(
        items=[
            SearchHit(
                conversation_id=message.conversation_id,
                conversation_title=title,
                message_id=message.id,
                role=message.role.value,
                snippet=_snippet(message.content, query),
                created_at=message.created_at,
            )
            for message, title in rows
        ]
    )


async def _search_postgres(
    session: AsyncSession,
    user: User,
    query: str,
    *,
    model: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
    limit: int,
) -> SearchResponse:
    """Ranked full-text search using the messages.content_tsv generated column."""
    sql = (
        "SELECT m.id, m.conversation_id, c.title AS title, m.role AS role, "
        "m.content AS content, m.created_at AS created_at "
        "FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.user_id = :uid AND m.content_tsv @@ plainto_tsquery('simple', :q)"
    )
    params: dict[str, object] = {"uid": user.id, "q": query, "limit": limit}
    if model:
        sql += " AND (c.model = :model OR m.model = :model)"
        params["model"] = model
    if date_from is not None:
        sql += " AND m.created_at >= :date_from"
        params["date_from"] = date_from
    if date_to is not None:
        sql += " AND m.created_at <= :date_to"
        params["date_to"] = date_to
    sql += (
        " ORDER BY ts_rank(m.content_tsv, plainto_tsquery('simple', :q)) DESC, "
        "m.created_at DESC LIMIT :limit"
    )
    rows = (await session.execute(text(sql), params)).mappings().all()
    items: list[SearchHit] = []
    for row in rows:
        role = row["role"]
        role_value = role.value if hasattr(role, "value") else str(role)
        items.append(
            SearchHit(
                conversation_id=row["conversation_id"],
                conversation_title=row["title"],
                message_id=row["id"],
                role=role_value,
                snippet=_snippet(row["content"] or "", query),
                created_at=row["created_at"],
            )
        )
    return SearchResponse(items=items)


def _snippet(text: str, query: str, radius: int = 90) -> str:
    position = text.lower().find(query.lower())
    if position < 0:
        compact = " ".join(text.split())
        return compact[: radius * 2] + ("..." if len(compact) > radius * 2 else "")
    start = max(0, position - radius)
    end = min(len(text), position + len(query) + radius)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    return f"{prefix}{' '.join(text[start:end].split())}{suffix}"
