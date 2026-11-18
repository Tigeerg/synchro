"""Reconcile our spend estimates with the provider's actual billing snapshot.

BUG-025 p6: ``ProviderBilling`` stores what AITunnel really charged, while our
``Message.cost_rub`` / image / TTS / STT / auxiliary-LLM ledgers are estimates.
This compares the two for the snapshot's window and reports the difference, so
drift is visible instead of silent.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation, Message
from app.models.image_usage import ImageUsage
from app.models.llm_aux_usage import LLMAuxUsage
from app.models.provider_billing import ProviderBilling
from app.models.stt_usage import STTUsage
from app.models.tts_usage import TTSUsage
from app.models.user import User
from app.schemas.provider_billing import BillingReconcileModel, BillingReconciliation
from app.services.errors import NotFoundError

logger = logging.getLogger(__name__)


def _window(snapshot: ProviderBilling) -> tuple[datetime, datetime, list[str]]:
    """The comparison window: explicit ``from/to`` when present, else derived
    from the period preset relative to the snapshot time."""
    if snapshot.from_date is not None:
        return snapshot.from_date, snapshot.to_date or snapshot.created_at, []
    created = snapshot.created_at
    preset = (snapshot.period_preset or "").lower()
    notes = ["в снимке нет from/to — период оценён по пресету и времени снимка"]
    if preset == "today":
        start = created.replace(hour=0, minute=0, second=0, microsecond=0)
    elif preset == "yesterday":
        end_day = created.replace(hour=0, minute=0, second=0, microsecond=0)
        return end_day - timedelta(days=1), end_day, notes
    elif preset == "7d":
        start = created - timedelta(days=7)
    elif preset == "90d":
        start = created - timedelta(days=90)
    elif preset == "month":
        start = created.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif preset == "last_month":
        first_this = created.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        start = (first_this - timedelta(days=1)).replace(day=1)
        return start, first_this, notes
    else:
        start = created - timedelta(days=30)
    return start, created, notes


def _provider_by_model(snapshot: ProviderBilling) -> dict[str, float]:
    """Best-effort per-model provider spend from the raw grouped snapshot rows."""
    out: dict[str, float] = {}
    if not snapshot.data or "model" not in (snapshot.group_by or ""):
        return out
    for row in snapshot.data:
        if not isinstance(row, dict):
            continue
        model = row.get("model") or row.get("name")
        cost = row.get("cost_rub")
        if cost is None:
            cost = row.get("cost")
        if model is None or not isinstance(cost, (int, float)):
            continue
        out[str(model)] = out.get(str(model), 0.0) + float(cost)
    return out


async def reconcile_billing(session: AsyncSession, user: User) -> BillingReconciliation:
    """Compare our estimated spend with the latest provider snapshot (BUG-025)."""
    snapshot = await session.scalar(
        select(ProviderBilling)
        .where(ProviderBilling.user_id == user.id)
        .order_by(ProviderBilling.created_at.desc())
        .limit(1)
    )
    if snapshot is None:
        raise NotFoundError("provider billing snapshot not found")
    start, end, notes = _window(snapshot)

    rows = (
        await session.execute(
            select(Message.model, func.coalesce(func.sum(Message.cost_rub), 0))
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Conversation.user_id == user.id,
                Message.created_at >= start,
                Message.created_at <= end,
            )
            .group_by(Message.model)
        )
    ).all()
    ours_by_model = {str(model or "unknown"): float(cost or 0) for model, cost in rows}

    extras = 0.0
    for cls in (ImageUsage, TTSUsage, STTUsage, LLMAuxUsage):
        value = await session.scalar(
            select(func.coalesce(func.sum(cls.cost_rub), 0)).where(
                cls.user_id == user.id,
                cls.created_at >= start,
                cls.created_at <= end,
            )
        )
        extras += float(value or 0)
    if extras:
        ours_by_model["other"] = ours_by_model.get("other", 0.0) + extras
        notes.append("изображения/TTS/STT/вспомогательные LLM включены в отдельную строку 'other'")

    our_total = sum(ours_by_model.values())
    prov_by_model = _provider_by_model(snapshot)
    by_model = []
    for model in sorted(set(ours_by_model) | set(prov_by_model)):
        ours = ours_by_model.get(model, 0.0)
        prov = prov_by_model.get(model)
        by_model.append(
            BillingReconcileModel(
                model=model,
                ours_rub=round(ours, 6),
                provider_rub=None if prov is None else round(prov, 6),
                diff_rub=None if prov is None else round(prov - ours, 6),
            )
        )

    provider_total = float(snapshot.cost_rub or 0)
    return BillingReconciliation(
        snapshot_id=snapshot.id,
        from_date=start,
        to_date=end,
        provider_total_rub=round(provider_total, 6),
        our_total_rub=round(our_total, 6),
        diff_rub=round(provider_total - our_total, 6),
        by_model=by_model,
        notes=notes,
    )
