from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.provider_profiles import ProviderProfileRead

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

ProjectMode = Literal["files", "code", "rules"]

# Hard validation limit for project.instructions (Step 2.7.2). Exceeding it is
# rejected with 422 at the API boundary. Matches the default of
# Settings.project_rules_chars that caps the injected context block.
MAX_PROJECT_RULES_CHARS = 8_000


def _clean_color(value: str | None) -> str | None:
    """Normalize a project color: empty -> null, invalid hex -> 422."""
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if not _HEX_COLOR_RE.match(stripped):
        raise ValueError("color must be a hex value like #1a2b3c")
    return stripped


class PresetRead(BaseModel):
    # Public fields only. The base `instructions` (commercial content) never
    # leaves the server: clients get key/name/description/default_agent_keys.
    key: str
    name: str
    description: str
    default_agent_keys: list[str]
    # Example tasks for the "preset roles" catalog page (Idea 2.1). Public.
    sample_tasks: list[str] = []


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
    goal: str | None = Field(default=None, max_length=4_000)
    color: str | None = Field(default=None, max_length=20)
    # A project is a folder of chats; the preset is optional. Without it the
    # project has no roles, so agent_keys/default_agent_key/agent_models are
    # ignored and must be left empty.
    preset_key: str | None = Field(default=None, min_length=1, max_length=64)
    agent_keys: list[str] | None = None
    default_agent_key: str | None = Field(default=None, max_length=64)
    provider_profile_id: uuid.UUID | None = None
    agent_models: dict[str, str] = Field(default_factory=dict)
    mode: ProjectMode = "files"
    instructions: str | None = Field(default=None, max_length=MAX_PROJECT_RULES_CHARS)
    # Optional client-generated token for double-submit protection: the same
    # token within 120 s returns the already created project (2.7.10).
    idempotency_key: str | None = Field(default=None, max_length=100)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("project name is empty")
        return stripped

    @field_validator("idempotency_key")
    @classmethod
    def clean_idempotency_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("color")
    @classmethod
    def clean_color(cls, value: str | None) -> str | None:
        return _clean_color(value)

    @field_validator("agent_models")
    @classmethod
    def clean_agent_models(cls, value: dict[str, str]) -> dict[str, str]:
        return _clean_agent_models(value)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4_000)
    goal: str | None = Field(default=None, max_length=4_000)
    color: str | None = Field(default=None, max_length=20)
    preset_key: str | None = Field(default=None, min_length=1, max_length=64)
    agent_keys: list[str] | None = None
    default_agent_key: str | None = Field(default=None, max_length=64)
    provider_profile_id: uuid.UUID | None = None
    agent_models: dict[str, str] | None = None
    mode: ProjectMode | None = None
    instructions: str | None = Field(default=None, max_length=MAX_PROJECT_RULES_CHARS)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("project name is empty")
        return stripped

    @field_validator("color")
    @classmethod
    def clean_color(cls, value: str | None) -> str | None:
        return _clean_color(value)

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
    goal: str | None = None
    color: str | None = None
    is_system: bool = False
    preset_key: str | None
    default_agent_key: str | None
    agent_keys: list[str]
    provider_profile_id: uuid.UUID | None = None
    agent_models: dict[str, str]
    mode: ProjectMode = "files"
    instructions: str | None = None
    conversation_count: int
    created_at: datetime
    updated_at: datetime


class ProjectDetail(ProjectRead):
    preset: PresetRead | None = None
    agents: list[AgentRead]
    provider: ProviderProfileRead | None = None


class ProjectList(BaseModel):
    items: list[ProjectRead]


class ToolPermissionRead(BaseModel):
    id: uuid.UUID
    skill_key: str
    resource_pattern: str
    decision: Literal["allow", "ask", "deny"]
    created_at: datetime
    expires_at: datetime | None = None
    revoked_at: datetime | None = None


class ToolPermissionSet(BaseModel):
    skill_key: str = Field(min_length=1, max_length=64)
    resource_pattern: str = Field(default="", max_length=200)
    decision: Literal["allow", "ask", "deny"]
    expires_at: datetime | None = None
