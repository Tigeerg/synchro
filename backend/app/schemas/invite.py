from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Tier = Literal["byok", "managed"]
InviteStatus = Literal["active", "used_up", "expired", "revoked"]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class InviteCreate(BaseModel):
    """Owner-side payload for creating a new invite key."""

    tier: Tier = "byok"
    # Number of times the code may be redeemed. 0 = unlimited (until expiry).
    max_uses: int = Field(default=1, ge=0)
    # No expiry when None.
    expires_at: datetime | None = None
    default_token_limit: int | None = Field(default=None, ge=0)
    default_cost_limit: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=255)

    @field_validator("note")
    @classmethod
    def strip_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class InviteRead(ORMModel):
    """A stored invite without the plaintext code (only the hint)."""

    id: uuid.UUID
    code_hint: str
    tier: Tier
    max_uses: int
    used_count: int
    revoked: bool
    expires_at: datetime | None
    note: str | None
    created_at: datetime
    status: InviteStatus

    @field_validator("tier", mode="before")
    @classmethod
    def coerce_tier(cls, value: object) -> Tier:
        # The DB stores a plain string; keep the literal type on the boundary.
        return "byok" if value == "byok" else "managed"


class InviteCreated(InviteRead):
    """The create response: adds the plaintext ``code`` (returned once) and the
    ``link`` a registrant can open. Never persisted and never returned by LIST."""

    code: str
    link: str


class InviteList(BaseModel):
    items: list[InviteRead]
