from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# AITunnel usage periods (docs/api/usage).
VALID_PERIODS = {
    "today",
    "yesterday",
    "7d",
    "30d",
    "90d",
    "month",
    "last_month",
}
# group_by accepts one of day/hour and optionally one of model/endpoint/user,
# comma-joined. We enforce this as documented.
_GROUP_BY_ALLOWED = {"day", "hour", "model", "endpoint", "user"}


def validate_group_by(value: str) -> str:
    cleaned = (value or "").strip().lower()
    if not cleaned:
        return ""
    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    if not parts or len(parts) > 2:
        raise ValueError("group_by must contain 1 or 2 values")
    if len(parts) == 2:
        time_part, dim_part = parts
        if time_part not in {"day", "hour"}:
            raise ValueError("first group_by value must be 'day' or 'hour'")
        if dim_part not in {"model", "endpoint", "user"}:
            raise ValueError("second group_by value must be model/endpoint/user")
        return f"{time_part},{dim_part}"
    if parts[0] not in _GROUP_BY_ALLOWED:
        raise ValueError("invalid group_by value")
    return parts[0]


class ProviderBillingRefreshRequest(BaseModel):
    """Fresh usage snapshot request for the owner's AITunnel key.

    ``period`` (a named preset) and ``from``/``to`` are mutually exclusive, as
    documented by AITunnel ("period и from/to вместе не передаются").
    """

    period: str | None = None
    from_: datetime | None = Field(default=None, alias="from")
    to: datetime | None = Field(default=None)
    timezone: str = Field(default="UTC", max_length=64)
    group_by: str = ""

    model_config = ConfigDict(populate_by_name=True)

    @model_validator(mode="after")
    def _validate_period(self) -> ProviderBillingRefreshRequest:
        if self.period is not None:
            period = self.period.strip().lower()
            if period not in VALID_PERIODS:
                raise ValueError(f"period must be one of {sorted(VALID_PERIODS)}")
            self.period = period
            if self.from_ is not None or self.to is not None:
                raise ValueError("period and from/to cannot be used together")
        elif self.from_ is None and self.to is not None:
            raise ValueError("to requires from")
        try:
            self.group_by = validate_group_by(self.group_by)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        return self


class ProviderBillingSnapshotRead(BaseModel):
    id: uuid.UUID
    provider_profile_id: uuid.UUID | None
    period_preset: str | None
    group_by: str
    timezone: str
    from_date: datetime | None
    to_date: datetime | None
    requests: int
    cost_rub: Decimal
    tool_cost_rub: Decimal
    log_cost_rub: Decimal
    cache_savings_rub: Decimal
    discount_savings_rub: Decimal
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int
    reasoning_tokens: int
    data: list[dict] | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ProviderBillingList(BaseModel):
    items: list[ProviderBillingSnapshotRead]


class BillingReconcileModel(BaseModel):
    """One model's comparison: our estimate vs the provider's actual cost."""

    model: str
    ours_rub: float
    provider_rub: float | None = None
    diff_rub: float | None = None


class BillingReconciliation(BaseModel):
    """Our spend vs the latest provider snapshot for the same window (BUG-025)."""

    snapshot_id: uuid.UUID
    from_date: datetime | None
    to_date: datetime | None
    provider_total_rub: float
    our_total_rub: float
    diff_rub: float
    by_model: list[BillingReconcileModel] = []
    notes: list[str] = []
