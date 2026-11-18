"""Token/cost accrual helpers shared by chat, memory and compaction.

Extracted so the cumulative-counter arithmetic lives in one place (code audit
2026-11-15): the same three-field update was duplicated across three services.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation
from app.models.llm_aux_usage import LLMAuxUsage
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
        # Also lands in the timestamped aux ledger so monthly quotas include it
        # (BUG-025 p1/p2); accrue_user_totals is called once inside.
        add_aux_usage(
            session,
            owner,
            kind="summary",
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cost_rub=result.cost_rub,
            conversation_id=conversation.id,
        )


def add_aux_usage(
    session: AsyncSession,
    user: User,
    *,
    kind: str,
    input_tokens: int,
    output_tokens: int,
    cost_rub: float | Decimal | str,
    conversation_id=None,
) -> None:
    """Record an auxiliary LLM call (title/summary) in the timestamped ledger and
    the user's lifetime totals. Persisted by the caller's commit (BUG-025 p1)."""
    session.add(
        LLMAuxUsage(
            user_id=user.id,
            conversation_id=conversation_id,
            kind=kind,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_rub=_decimal(cost_rub),
        )
    )
    accrue_user_totals(user, input_tokens, output_tokens, cost_rub)
