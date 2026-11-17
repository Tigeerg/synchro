from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

BugSeverity = Literal["low", "medium", "high", "critical"]
BugStatus = Literal["new", "triaged", "in_progress", "fixed", "rejected"]


class BugReportCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=20_000)
    steps: str | None = Field(default=None, max_length=5_000)
    expected: str | None = Field(default=None, max_length=5_000)
    actual: str | None = Field(default=None, max_length=5_000)
    severity: BugSeverity | None = None
    # Client-collected context (version, browser, url, chat/project, request id,
    # recent client errors). Only shown to the author and the owner.
    context: dict[str, Any] | None = None
    # Explicit consent to attach masked server logs.
    include_logs: bool = False


class BugReportRead(BaseModel):
    id: uuid.UUID
    public_id: str
    title: str
    description: str
    steps: str | None
    expected: str | None
    actual: str | None
    severity: str | None
    status: str
    context: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None

    model_config = {"from_attributes": True}


class BugReportList(BaseModel):
    items: list[BugReportRead] = Field(default_factory=list)
    total: int = 0


class BugReportUpdate(BaseModel):
    status: BugStatus | None = None
    severity: BugSeverity | None = None
