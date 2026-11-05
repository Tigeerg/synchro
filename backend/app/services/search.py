from __future__ import annotations

from datetime import datetime

from sqlalchemy import or_, select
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
