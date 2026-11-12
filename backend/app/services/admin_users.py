from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation, Message
from app.models.platform_provider import PlatformProvider
from app.models.user import User
from app.schemas.admin_users import AdminUserAccessUpdate, AdminUserRead
from app.services.errors import NotFoundError, ValidationError
from app.services.quotas import _month_start, month_usage

TIERS = ("byok", "managed", "trial")


def _to_float(value) -> float | None:
    return float(value) if value is not None else None


def _sort_key(user: User, activity: float | None, created: float | None) -> tuple[float, float]:
    """Order users by last activity (newest first), falling back to created_at.

    Epoch floats avoid comparing timezone-aware against naive datetimes (SQLite
    stores naive, PostgreSQL aware), keeping the sort correct on both backends.
    """
    activity = float("-inf") if activity is None else activity
    created = 0.0 if created is None else created
    return activity, created


async def list_admin_users(session: AsyncSession) -> list[AdminUserRead]:
    """Return every user with their access fields and current-month usage.

    Usage (tokens + RUB) is aggregated in one query over the user's messages for
    the current calendar month (UTC). ``last_activity`` is the newest message
    timestamp per user. The assigned platform provider name is looked up once.
    """
    month_start = _month_start(datetime.now(UTC))

    usage_rows = (
        await session.execute(
            select(
                Conversation.user_id,
                func.coalesce(func.sum(Message.input_tokens + Message.output_tokens), 0),
                func.coalesce(func.sum(Message.cost_rub), 0),
            )
            .select_from(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Message.created_at >= month_start)
            .group_by(Conversation.user_id)
        )
    ).all()
    usage = {str(r[0]): (int(r[1] or 0), float(r[2] or 0)) for r in usage_rows}

    activity_rows = (
        await session.execute(
            select(Conversation.user_id, func.max(Message.created_at))
            .select_from(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .group_by(Conversation.user_id)
        )
    ).all()
    last_activity = {str(r[0]): r[1] for r in activity_rows}
    activity_epoch = {
        uid: float(dt.timestamp()) for uid, dt in last_activity.items() if dt is not None
    }

    users: list[User] = list((await session.execute(select(User))).scalars().all())
    users.sort(
        key=lambda u: _sort_key(
            u,
            activity_epoch.get(str(u.id)),
            u.created_at.timestamp() if u.created_at is not None else 0.0,
        ),
        reverse=True,
    )

    provider_ids = {u.platform_provider_id for u in users if u.platform_provider_id}
    provider_names: dict[uuid.UUID, str] = {}
    if provider_ids:
        providers = (
            await session.scalars(
                select(PlatformProvider).where(PlatformProvider.id.in_(provider_ids))
            )
        ).all()
        provider_names = {p.id: p.name for p in providers}

    return [
        AdminUserRead(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            tier=user.tier,
            is_owner=user.is_owner,
            is_active=user.is_active,
            platform_provider_id=user.platform_provider_id,
            platform_provider_name=(
                provider_names.get(user.platform_provider_id)
                if user.platform_provider_id is not None
                else None
            ),
            trial_until=user.trial_until,
            monthly_token_limit=user.monthly_token_limit,
            monthly_cost_limit=_to_float(user.monthly_cost_limit),
            used_tokens=usage.get(str(user.id), (0, 0.0))[0],
            used_cost_rub=usage.get(str(user.id), (0, 0.0))[1],
            created_at=user.created_at,
            last_activity=last_activity.get(str(user.id)),
        )
        for user in users
    ]


async def update_admin_user_access(
    session: AsyncSession,
    user_id: uuid.UUID,
    payload: AdminUserAccessUpdate,
) -> AdminUserRead:
    """Apply a partial access update (tier, assigned key, trial end, active).

    Unknown users raise ``404``; assigning a missing or disabled platform
    provider raises ``422``. Quotas are managed separately by the existing
    ``/admin/users/{id}/quotas`` endpoint and are not touched here.
    """
    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundError("user not found")
    data = payload.model_dump(exclude_unset=True)

    if "tier" in data:
        tier = data["tier"]
        if tier not in TIERS:
            raise ValidationError(f"invalid tier: {tier}")
        user.tier = tier

    if "platform_provider_id" in data:
        provider_id = data["platform_provider_id"]
        if provider_id is not None:
            provider = await session.get(PlatformProvider, provider_id)
            if provider is None:
                raise ValidationError("platform provider not found")
            if not provider.enabled:
                raise ValidationError("platform provider is disabled")
        user.platform_provider_id = provider_id

    if "trial_until" in data:
        user.trial_until = data["trial_until"]

    if "is_active" in data:
        user.is_active = bool(data["is_active"])

    await session.commit()
    await session.refresh(user)

    provider_name = None
    provider_ids = {user.platform_provider_id} if user.platform_provider_id is not None else set()
    provider_names: dict[uuid.UUID, str] = {}
    if provider_ids:
        providers = (
            await session.scalars(
                select(PlatformProvider).where(PlatformProvider.id.in_(provider_ids))
            )
        ).all()
        provider_names = {p.id: p.name for p in providers}
        provider_name = provider_names.get(user.platform_provider_id)

    tokens, cost = await month_usage(session, user_id)
    return AdminUserRead(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        tier=user.tier,
        is_owner=user.is_owner,
        is_active=user.is_active,
        platform_provider_id=user.platform_provider_id,
        platform_provider_name=provider_name,
        trial_until=user.trial_until,
        monthly_token_limit=user.monthly_token_limit,
        monthly_cost_limit=_to_float(user.monthly_cost_limit),
        used_tokens=tokens,
        used_cost_rub=cost,
        created_at=user.created_at,
        last_activity=(
            await session.scalar(
                select(func.max(Message.created_at))
                .select_from(Message)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .where(Conversation.user_id == user.id)
            )
        ),
    )
