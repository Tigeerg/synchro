from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AgentTaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_id: uuid.UUID
    kind: str
    argv: list[str]
    cwd: str | None
    timeout_seconds: int
    status: str
    exit_code: int | None
    output: str | None
    error: str | None
    created_at: datetime
    updated_at: datetime


class AgentTaskCreate(BaseModel):
    device_id: uuid.UUID
    argv: list[str]
    cwd: str | None = Field(default=None, max_length=500)
    timeout_seconds: int = Field(default=60, ge=1, le=600)

    @field_validator("argv")
    @classmethod
    def validate_argv(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("argv must not be empty")
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("argv must be a non-empty list of strings")
        return value

    @field_validator("cwd")
    @classmethod
    def validate_cwd(cls, value: str | None) -> str | None:
        if value is None:
            return None
        path = value.strip()
        if not path:
            raise ValueError("cwd must not be empty")
        # Reject absolute paths on POSIX ("/" or "\\") and on Windows (drive "C:").
        if path.startswith("/") or path.startswith("\\") or (len(path) > 1 and path[1] == ":"):
            raise ValueError("cwd must be a relative path")
        for part in path.replace("\\", "/").split("/"):
            if part == "..":
                raise ValueError("cwd must not escape the agent root")
        return path


class AgentTaskList(BaseModel):
    items: list[AgentTaskRead]
