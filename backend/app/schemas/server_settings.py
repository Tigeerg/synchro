from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool

Tier = Literal["byok", "managed", "trial"]


class ServerSettingsEditable(BaseModel):
    """The seven settings the owner can edit and persist in the DB."""

    invite_only: bool
    default_tier: Tier
    default_quota_tokens: int | None = None
    default_quota_rub: float | None = None
    trial_days: int
    trial_quota_tokens: int | None = None
    trial_quota_rub: float | None = None


class ServerSettingsRead(BaseModel):
    """Editable settings plus non-secret, env-driven read-only values."""

    editable: ServerSettingsEditable
    read_only: dict[str, object]


class ServerSettingsPatch(BaseModel):
    """Partial patch of the editable settings (omitted keys stay unchanged).

    Unknown keys are rejected (extra="forbid") so a typo cannot silently pass;
    ``invite_only`` accepts only a real boolean (``StrictBool``).
    """

    model_config = ConfigDict(extra="forbid")

    invite_only: StrictBool | None = None
    default_tier: Tier | None = None
    # An explicit null clears the default/trial quota dimension (no limit);
    # non-null values must be non-negative.
    default_quota_tokens: int | None = Field(default=None, ge=0)
    default_quota_rub: float | None = Field(default=None, ge=0)
    trial_days: int | None = Field(default=None, ge=0)
    trial_quota_tokens: int | None = Field(default=None, ge=0)
    trial_quota_rub: float | None = Field(default=None, ge=0)
