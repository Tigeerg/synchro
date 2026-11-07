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
    agent_models: dict[str, str] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("project name is empty")
        return stripped

    @field_validator("agent_models")
    @classmethod
    def clean_agent_models(cls, value: dict[str, str]) -> dict[str, str]:
        return _clean_agent_models(value)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4_000)
    preset_key: str | None = Field(default=None, min_length=1, max_length=64)
    agent_keys: list[str] | None = None
    default_agent_key: str | None = Field(default=None, max_length=64)
    provider_profile_id: uuid.UUID | None = None
    agent_models: dict[str, str] | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("project name is empty")
        return stripped

    @field_validator("agent_models")
    @classmethod
    def clean_agent_models(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None
        return _clean_agent_models(value)


def _clean_agent_models(agent_models: dict[str, str]) -> dict[str, str]:
    """Strip roles and model ids and reject empty values at the API boundary."""
    cleaned: dict[str, str] = {}
    for key, model in agent_models.items():
        role = key.strip()
        value = model.strip()
        if not role:
            raise ValueError("agent_models role key cannot be empty")
        if not value:
            raise ValueError("agent_models model id cannot be empty")
        cleaned[role] = value
    return cleaned


class ProjectRead(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    preset_key: str
    default_agent_key: str
    agent_keys: list[str]
    provider_profile_id: uuid.UUID | None = None
    agent_models: dict[str, str]
    conversation_count: int
    created_at: datetime
    updated_at: datetime


class ProjectDetail(ProjectRead):
    preset: PresetRead
    agents: list[AgentRead]
    provider: ProviderProfileRead | None = None


class ProjectList(BaseModel):
    items: list[ProjectRead]
