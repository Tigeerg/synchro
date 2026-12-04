from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ScheduledPromptCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=20_000)
    run_at: datetime
    # NULL = one-shot; a value = repeat every N seconds (>= 60).
    interval_seconds: int | None = Field(default=None, ge=60)
    model: str | None = Field(default=None, max_length=120)


class ScheduledPromptUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=20_000)
    run_at: datetime | None = None
    interval_seconds: int | None = Field(default=None, ge=60)
    # Explicit switch so a client can turn a repeating prompt into a one-shot.
    clear_interval: bool = False
    enabled: bool | None = None


class ScheduledPromptRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    created_by: str
    title: str
    content: str
    model: str | None
    interval_seconds: int | None
    next_run_at: datetime
    last_run_at: datetime | None
    enabled: bool
    created_at: datetime
    updated_at: datetime
