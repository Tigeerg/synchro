from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, field_validator

# Account tiers (Step 2.10.2): bring-your-own-key, platform-managed key, or a
# time-limited trial of the managed key.
UserTier = Literal["byok", "managed", "trial"]


class AdminUserRead(BaseModel):
    """A user as seen by the platform owner on the admin "Clients" tab.

    Never exposes keys — only the assigned ``platform_provider_id`` and its name.
    ``used_tokens``/``used_cost_rub`` are the current calendar-month spend.
    """

    id: uuid.UUID
    email: str
    display_name: str
    tier: str
    is_owner: bool
    is_active: bool
    platform_provider_id: uuid.UUID | None
    platform_provider_name: str | None
    trial_until: datetime | None
    monthly_token_limit: int | None
    monthly_cost_limit: float | None
    used_tokens: int
    used_cost_rub: float
    created_at: datetime
    last_activity: datetime | None


class AdminUserList(BaseModel):
    items: list[AdminUserRead]


class AdminUserAccessUpdate(BaseModel):
    """Partial update of a user's account access. Omitted fields are left
    untouched; an explicit ``null`` clears the corresponding value."""

    tier: UserTier | None = None
    platform_provider_id: uuid.UUID | None = None
    trial_until: datetime | None = None
    is_active: bool | None = None

    @field_validator("trial_until")
    @classmethod
    def normalize_trial_until(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
