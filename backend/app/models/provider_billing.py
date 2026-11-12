from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ProviderBilling(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A snapshot of actual provider spend taken from AITunnel's own billing API
    (``GET /v1/aitunnel/usage``).

    This is the ground truth side of cost reconciliation: it records what the
    provider really charged for a period (per API key), while our in-house
    ``Message.cost_rub`` / ``image_usage.cost_rub`` / ``tts_usage`` figures are
    estimates. Storing both lets the owner compare "actual vs estimated" and
    explain residual drift. Rows are immutable snapshots appended on each
    refresh; the latest row per period/profile is the comparison baseline.

    Scoped to the owner: only the platform owner may refresh/read these rows
    (the AITunnel key belongs to the owner's account).
    """

    __tablename__ = "provider_billing"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    provider_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("provider_profiles.id", ondelete="SET NULL"), index=True, nullable=True
    )
    # Request parameters echoed back so the snapshot is self-describing.
    period_preset: Mapped[str | None] = mapped_column(String(32), nullable=True)
    group_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    from_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    to_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Totals returned by the provider.
    requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_rub: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False, default=0)
    tool_cost_rub: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False, default=0)
    log_cost_rub: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False, default=0)
    cache_savings_rub: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False, default=0)
    discount_savings_rub: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Raw breakdown rows (per model/day/endpoint) when a group_by was requested.
    data: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (Index("ix_provider_billing_user_created", "user_id", "created_at"),)
