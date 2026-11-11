from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation, Message
from app.models.image_usage import ImageUsage
from app.models.user import User
from app.schemas.chat import UsageRead


async def usage_summary(session: AsyncSession, user: User) -> UsageRead:
    """Overall usage for the user from cumulative counters.

    Counters are incremented on every paid model call and never decremented when
    a chat is deleted, so deleting a chat does not shrink the overall totals.
    The live message count is still reported for convenience. Image generation is
    metered into ``image_usage`` and summed here into the image cost/count fields.
    """
    message_count = int(
        await session.scalar(
            select(func.count(Message.id))
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Conversation.user_id == user.id)
        )
        or 0
    )
    image_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(ImageUsage.cost_rub), 0),
                func.coalesce(func.sum(ImageUsage.images), 0),
            ).where(ImageUsage.user_id == user.id)
        )
    ).one()
    return UsageRead(
        input_tokens=int(user.total_input_tokens),
        output_tokens=int(user.total_output_tokens),
        cost_rub=float(user.total_cost_rub),
        messages=message_count,
        image_cost_rub=float(image_row[0]),
        image_count=int(image_row[1]),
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
    image_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(ImageUsage.cost_rub), 0),
                func.coalesce(func.sum(ImageUsage.images), 0),
            ).where(ImageUsage.conversation_id == conversation.id)
        )
    ).one()
    return UsageRead(
        input_tokens=int(message_row[0]) + int(conversation.summary_input_tokens),
        output_tokens=int(message_row[1]) + int(conversation.summary_output_tokens),
        cost_rub=float(message_row[2]) + float(conversation.summary_cost_rub),
        messages=int(message_row[3]),
        image_cost_rub=float(image_row[0]),
        image_count=int(image_row[1]),
    )
