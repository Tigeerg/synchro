"""Token/cost accrual helpers shared by chat, memory and compaction.

Extracted so the cumulative-counter arithmetic lives in one place (code audit
2026-11-15): the same three-field update was duplicated across three services.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation
from app.models.user import User


def _decimal(value: float | Decimal | str) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def accrue_user_totals(
    user: User,
    input_tokens: int,
    output_tokens: int,
    cost_rub: float | Decimal | str,
) -> None:
    """Add one round's usage to the user's cumulative lifetime totals."""
    user.total_input_tokens += input_tokens
    user.total_output_tokens += output_tokens
    user.total_cost_rub += _decimal(cost_rub)


async def accrue_summary_usage(
    session: AsyncSession,
    conversation: Conversation,
    result,
) -> None:
    """Record a summary/compaction round on the conversation and its owner."""
    conversation.summary_input_tokens += result.input_tokens
    conversation.summary_output_tokens += result.output_tokens
    conversation.summary_cost_rub += _decimal(result.cost_rub)
    owner = await session.get(User, conversation.user_id)
    if owner is not None:
        accrue_user_totals(owner, result.input_tokens, result.output_tokens, result.cost_rub)
