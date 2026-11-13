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
    """Owner-side payload for creating a new invite key.

    The account tier is no longer chosen here: every invite is ``byok`` with no
    default quota (the tier is set in the user's settings; public registration
    will bind tariffs automatically later).
    """

    # Number of times the code may be redeemed. 0 = unlimited (until expiry).
    max_uses: int = Field(default=1, ge=0)
    # No expiry when None.
    expires_at: datetime | None = None
    note: str | None = Field(default=None, max_length=255)

    @field_validator("note")
    @classmethod
    def strip_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class InviteUpdate(BaseModel):
    """Owner-side edit of an existing invite: its label (note), expiry and cap.

    Omitted fields are left unchanged. ``expires_at`` is always applied when the
    key is present (send null to clear the expiry); the same for ``note``.
    """

    max_uses: int | None = Field(default=None, ge=0)
    expires_at: datetime | None = None
    note: str | None = Field(default=None, max_length=255)

    @field_validator("note")
    @classmethod
    def strip_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class InviteRead(ORMModel):
    """A stored invite with metadata; ``code``/``link`` are owner-only.

    ``code`` is the decrypted plaintext (Fernet-recovered for later copying) and
    ``link`` is the registration link built from it; both are ``None`` when the
    encrypted copy is unavailable. The account ``tier`` is informational and is
    always ``byok`` for invites.
    """

    id: uuid.UUID
    code_hint: str
    tier: Tier
    code: str | None = None
    link: str | None = None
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


class InviteList(BaseModel):
    items: list[InviteRead]
