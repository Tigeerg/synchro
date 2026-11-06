from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.schemas.provider_profiles import ProviderProfileRead


class PresetRead(BaseModel):
    key: str
    name: str
    description: str
    instructions: str
    default_agent_keys: list[str]


class AgentRead(BaseModel):
    key: str
    name: str
    description: str
    model_tier: str
    skills: list[str]


class PresetList(BaseModel):
    items: list[PresetRead]


class AgentList(BaseModel):
    items: list[AgentRead]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4_000)
    preset_key: str = Field(min_length=1, max_length=64)
    agent_keys: list[str] | None = None
    default_agent_key: str | None = Field(default=None, max_length=64)
    provider_profile_id: uuid.UUID | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("project name is empty")
        return stripped


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4_000)
    preset_key: str | None = Field(default=None, min_length=1, max_length=64)
    agent_keys: list[str] | None = None
    default_agent_key: str | None = Field(default=None, max_length=64)
    provider_profile_id: uuid.UUID | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("project name is empty")
        return stripped


class ProjectRead(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    preset_key: str
    default_agent_key: str
    agent_keys: list[str]
    provider_profile_id: uuid.UUID | None = None
    conversation_count: int
    created_at: datetime
    updated_at: datetime


class ProjectDetail(ProjectRead):
    preset: PresetRead
    agents: list[AgentRead]
    provider: ProviderProfileRead | None = None


class ProjectList(BaseModel):
    items: list[ProjectRead]
