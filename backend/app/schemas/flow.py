from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.schemas.chat import ORMModel


class FlowNoteRead(ORMModel):
    id: uuid.UUID
    content: str
    created_at: datetime
    updated_at: datetime


class FlowNoteList(BaseModel):
    items: list[FlowNoteRead]


class PromoteRequest(BaseModel):
    project_id: uuid.UUID
    agent_key: str | None = Field(default=None, max_length=64)
    # Optional: promote a specific exchange instead of the last one.
    message_id: uuid.UUID | None = None

    @field_validator("agent_key")
    @classmethod
    def strip_agent_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("agent_key is empty")
        return stripped
