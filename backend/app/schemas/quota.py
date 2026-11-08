from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class QuotaUpdate(BaseModel):
    """Partial update of a user's monthly limits. Omitted fields are left
    untouched; an explicit ``null`` removes that limit."""

    monthly_token_limit: int | None = Field(default=None, ge=0)
    monthly_cost_limit: float | None = Field(default=None, ge=0)


class QuotaRead(BaseModel):
    user_id: uuid.UUID
    email: str
    monthly_token_limit: int | None
    monthly_cost_limit: float | None
    used_tokens: int
    used_cost_rub: float


class QuotaList(BaseModel):
    items: list[QuotaRead]
