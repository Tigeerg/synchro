from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.chat import Conversation, Message
from app.models.image_usage import ImageUsage
from app.models.llm_aux_usage import LLMAuxUsage
from app.models.stt_usage import STTUsage
from app.models.tts_usage import TTSUsage
from app.models.user import User
from app.schemas.quota import QuotaList, QuotaRead, QuotaUpdate
from app.services.errors import NotFoundError, QuotaExceededError


def _month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0, tzinfo=UTC)


def _to_float(value) -> float | None:
    return float(value) if value is not None else None


async def month_usage(
    session: AsyncSession, user_id: uuid.UUID, now: datetime | None = None
) -> tuple[int, float]:
    """Return (input+output tokens, cost_rub) spent by ``user_id`` during the
    current calendar month (UTC).

    Every message of the user's conversations is counted. Branch messages share
    the parent conversation_id, so branching spends model tokens and is included
    automatically rather than gliding past the quota.
    """
    month_start = _month_start(now or datetime.now(UTC))
    row = (
        await session.execute(
            select(
                func.coalesce(func.sum(Message.input_tokens + Message.output_tokens), 0),
                func.coalesce(func.sum(Message.cost_rub), 0),
            )
            .select_from(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Conversation.user_id == user_id, Message.created_at >= month_start)
        )
    ).first()
    tokens = int(row[0] or 0)
    cost = float(row[1] or 0)

    # Images, TTS and STT are paid calls with a timestamp, so they belong to the
    # monthly quota basis too (BUG-025). Compaction summary counters are lifetime
    # totals on the conversation (no per-month split), so they are not added here.
    for model in (ImageUsage, TTSUsage, STTUsage):
        value = await session.scalar(
            select(func.coalesce(func.sum(model.cost_rub), 0)).where(
                model.user_id == user_id, model.created_at >= month_start
            )
        )
        cost += float(value or 0)

    # Auxiliary LLM calls (chat title, file summary) carry tokens and cost and
    # must count toward the monthly quota too (BUG-025 p1).
    aux_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(LLMAuxUsage.input_tokens + LLMAuxUsage.output_tokens), 0),
                func.coalesce(func.sum(LLMAuxUsage.cost_rub), 0),
            ).where(
                LLMAuxUsage.user_id == user_id,
                LLMAuxUsage.created_at >= month_start,
            )
        )
    ).first()
    tokens += int(aux_row[0] or 0)
    cost += float(aux_row[1] or 0)
    return tokens, cost


async def check_quota(session: AsyncSession, user_id: uuid.UUID, settings: Settings) -> None:
    """Raise :class:`QuotaExceededError` when the user's monthly usage meets a
    configured limit. No limit (``None``) or not-exceeded usage passes.

    Quotas are a managed-cloud-box feature; DIY/BYOK editions (community,
    starter) never block on them.
    """
    if not settings.enforce_quota:
        return
    user = await session.get(User, user_id)
    if user is None:
        return
    token_limit = user.monthly_token_limit
    cost_limit = user.monthly_cost_limit
    if token_limit is None and cost_limit is None:
        return
    tokens, cost = await month_usage(session, user_id)
    if token_limit is not None and tokens >= token_limit:
        raise QuotaExceededError("tokens", tokens, token_limit)
    if cost_limit is not None and cost >= float(cost_limit):
        raise QuotaExceededError("cost", cost, float(cost_limit))


async def list_quotas(session: AsyncSession, settings: Settings) -> QuotaList:
    """Return every user with their monthly limits and current-month usage."""
    users = (await session.execute(select(User).order_by(User.created_at))).scalars().all()
    items: list[QuotaRead] = []
    for user in users:
        # One shared basis with `/usage/summary` (messages + images + TTS + STT).
        tokens, cost = await month_usage(session, user.id)
        items.append(
            QuotaRead(
                user_id=user.id,
                email=user.email,
                monthly_token_limit=user.monthly_token_limit,
                monthly_cost_limit=_to_float(user.monthly_cost_limit),
                used_tokens=tokens,
                used_cost_rub=cost,
            )
        )
    return QuotaList(items=items)


async def update_quota(session: AsyncSession, user_id: uuid.UUID, limits: QuotaUpdate) -> QuotaRead:
    """Apply a partial quota update and return the refreshed row. Raises
    :class:`NotFoundError` for an unknown user."""
    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundError("user not found")
    data = limits.model_dump(exclude_unset=True)
    if "monthly_token_limit" in data:
        user.monthly_token_limit = data["monthly_token_limit"]
    if "monthly_cost_limit" in data:
        user.monthly_cost_limit = data["monthly_cost_limit"]
    await session.commit()
    tokens, cost = await month_usage(session, user_id)
    return QuotaRead(
        user_id=user.id,
        email=user.email,
        monthly_token_limit=user.monthly_token_limit,
        monthly_cost_limit=_to_float(user.monthly_cost_limit),
        used_tokens=tokens,
        used_cost_rub=cost,
    )
