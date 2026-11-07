from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Message
from app.schemas.chat import MessageList, MessageRead

MAX_MESSAGE_PAGE = 200


async def list_messages(
    session: AsyncSession,
    conversation_id: uuid.UUID,
    *,
    before_sequence: int | None = None,
    limit: int = 50,
) -> MessageList:
    limit = max(1, min(limit, MAX_MESSAGE_PAGE))
    # The main thread only ever shows messages with branch_id IS NULL; branch
    # messages live under their own listing endpoint.
    statement = select(Message).where(
        Message.conversation_id == conversation_id,
        Message.branch_id.is_(None),
    )
    if before_sequence is not None:
        statement = statement.where(Message.sequence < before_sequence)
    rows = list(await session.scalars(statement.order_by(Message.sequence.desc()).limit(limit + 1)))
    has_more = len(rows) > limit
    rows = rows[:limit]
    rows.reverse()
    return MessageList(
        items=[MessageRead.model_validate(item) for item in rows],
        has_more=has_more,
    )


async def total_message_count(session: AsyncSession, conversation_id: uuid.UUID) -> int:
    return (
        await session.scalar(
            select(func.count(Message.id)).where(Message.conversation_id == conversation_id)
        )
        or 0
    )
