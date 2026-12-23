from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Message
from app.models.tool_run import ToolRun
from app.schemas.chat import MessageList, MessageRead, MessageStepRead

MAX_MESSAGE_PAGE = 200


def _step_status(status: str) -> str:
    if status in {"running", "ok", "error", "pending"}:
        return status
    return "error"


async def attach_message_steps(
    session: AsyncSession, items: list[MessageRead]
) -> list[MessageRead]:
    """Attach persisted tool steps (message parts) to assistant messages."""
    message_ids = [item.id for item in items if item.role == "assistant"]
    if not message_ids:
        return items
    rows = list(
        await session.scalars(
            select(ToolRun)
            .where(ToolRun.message_id.in_(message_ids))
            .order_by(ToolRun.created_at.asc(), ToolRun.id.asc())
        )
    )
    by_message: dict[uuid.UUID, list[MessageStepRead]] = {}
    for row in rows:
        if row.message_id is None:
            continue
        by_message.setdefault(row.message_id, []).append(
            MessageStepRead(
                id=row.id,
                skill=row.skill_key,
                status=_step_status(row.status),  # type: ignore[arg-type]
                summary=row.summary,
                detail=row.detail,
            )
        )
    if not by_message:
        return items
    return [
        item.model_copy(update={"steps": by_message.get(item.id, [])})
        if item.role == "assistant" and item.id in by_message
        else item
        for item in items
    ]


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
    items = [MessageRead.model_validate(item) for item in rows]
    return MessageList(items=await attach_message_steps(session, items), has_more=has_more)


async def total_message_count(session: AsyncSession, conversation_id: uuid.UUID) -> int:
    return (
        await session.scalar(
            select(func.count(Message.id)).where(Message.conversation_id == conversation_id)
        )
        or 0
    )
