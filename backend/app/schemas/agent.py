from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AgentTaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_id: uuid.UUID
    kind: str
    argv: list[str]
    cwd: str | None
    tool: str | None
    arguments: dict | None
    timeout_seconds: int
    status: str
    exit_code: int | None
    output: str | None
    error: str | None
    created_at: datetime
    updated_at: datetime


class AgentTaskCreate(BaseModel):
    device_id: uuid.UUID
    kind: str = Field(default="run", pattern="^(run|mcp|skill_run)$")
    argv: list[str] | None = Field(default=None)
    cwd: str | None = Field(default=None, max_length=500)
    tool: str | None = Field(default=None, max_length=120)
    arguments: dict | None = None
    timeout_seconds: int = Field(default=60, ge=1, le=600)

    @field_validator("argv")
    @classmethod
    def validate_argv(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("argv must be a non-empty list of strings")
        return value

    @field_validator("tool")
    @classmethod
    def validate_tool(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("tool must not be empty")
        return stripped

    @model_validator(mode="after")
    def validate_kind_fields(self) -> AgentTaskCreate:
        if self.kind in ("mcp", "skill_run"):
            if not self.tool:
                raise ValueError(f"{self.kind} task requires a tool")
            if not isinstance(self.arguments, dict):
                raise ValueError(f"{self.kind} task requires an arguments object")
            self.argv = []
        else:  # run
            if self.tool is not None:
                raise ValueError("tool is only valid for mcp/skill_run tasks")
            if self.arguments is not None:
                raise ValueError("arguments is only valid for mcp/skill_run tasks")
            normalized = self.argv or []
            if not normalized:
                raise ValueError("argv must not be empty")
            self.argv = normalized
        return self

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
