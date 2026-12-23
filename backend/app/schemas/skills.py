from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class SkillRead(BaseModel):
    key: str
    name: str
    description: str
    danger: str
    input_schema: dict[str, Any]


class SkillList(BaseModel):
    items: list[SkillRead]


class ToolRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    skill_key: str
    arguments: dict[str, Any]
    result: str | None
    summary: str | None = None
    detail: str | None = None
    status: str
    error: str | None
    created_at: datetime
    completed_at: datetime | None


class ToolRunList(BaseModel):
    items: list[ToolRunRead]
    total: int
