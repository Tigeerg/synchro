from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.chat import ORMModel


class BranchRead(ORMModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    parent_message_id: uuid.UUID
    title: str
    message_count: int
    created_at: datetime
    updated_at: datetime
    run_status: str = "idle"
    started_at: datetime | None = None
    finished_at: datetime | None = None


class BranchList(BaseModel):
    items: list[BranchRead]


class BranchCreate(BaseModel):
    parent_message_id: uuid.UUID


class BranchMergeRequest(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)
