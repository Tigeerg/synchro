from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class PresetAccessRead(BaseModel):
    """The user's current preset allow-list (empty = unrestricted)."""

    user_id: uuid.UUID
    preset_keys: list[str]


class PresetAccessUpdate(BaseModel):
    """Replace the user's preset allow-list. Empty list = unrestricted again."""

    preset_keys: list[str] = Field(default_factory=list, max_length=64)
