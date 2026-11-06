from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation, Message
from app.models.user import User
from app.schemas.chat import UsageRead


async def usage_summary(session: AsyncSession, user: User) -> UsageRead:
    message_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(Message.input_tokens), 0),
                func.coalesce(func.sum(Message.output_tokens), 0),
                func.coalesce(func.sum(Message.cost_rub), 0),
                func.count(Message.id),
            )
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Conversation.user_id == user.id)
        )
    ).one()
    summary_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(Conversation.summary_input_tokens), 0),
                func.coalesce(func.sum(Conversation.summary_output_tokens), 0),
                func.coalesce(func.sum(Conversation.summary_cost_rub), 0),
            ).where(Conversation.user_id == user.id)
        )
    ).one()
    return UsageRead(
        input_tokens=int(message_row[0]) + int(summary_row[0]),
        output_tokens=int(message_row[1]) + int(summary_row[1]),
        cost_rub=float(message_row[2]) + float(summary_row[2]),
        messages=int(message_row[3]),
    )


async def conversation_usage(session: AsyncSession, conversation: Conversation) -> UsageRead:
    """Usage for a single conversation, including its memory summary tokens.

    `conversation` must be an already-owned (owner-verified) instance; the
    caller is responsible for the ownership check.
    """
    message_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(Message.input_tokens), 0),
                func.coalesce(func.sum(Message.output_tokens), 0),
                func.coalesce(func.sum(Message.cost_rub), 0),
                func.count(Message.id),
            ).where(Message.conversation_id == conversation.id)
        )
    ).one()
    return UsageRead(
        input_tokens=int(message_row[0]) + int(conversation.summary_input_tokens),
        output_tokens=int(message_row[1]) + int(conversation.summary_output_tokens),
        cost_rub=float(message_row[2]) + float(conversation.summary_cost_rub),
        messages=int(message_row[3]),
    )
