from __future__ import annotations

import re
import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

# Resource limits (Idea #16): the base prompts never leave the server, so the
# only user-controlled lengths we must bound are the user's own texts and counts.
MAX_NAME = 120
MAX_DESCRIPTION = 4_000
MAX_OVERRIDE_INSTRUCTIONS = 4_000
MAX_ROLE_PROMPT_CHARS = 8_000
MAX_SKILLS_PER_ROLE = 30
MAX_USER_PRESETS_PER_USER = 50
MAX_USER_ROLES_PER_USER = 100

# A reference to a user-owned preset: "user:<uuid>". Used as a preset_key so the
# chat/project can point at a user preset like at any built-in preset.
USER_PRESET_PREFIX = "user:"

_KEY_PATTERN = re.compile(r"^[a-z0-9_]{1,64}$")


def _dedupe_strings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        cleaned = value.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


class UserPresetRoleInput(BaseModel):
    """One role of a user preset composition. Exactly one of role_key /
    user_role_key is set (validated by the model_validator below)."""

    role_key: str | None = Field(default=None, min_length=1, max_length=64)
    user_role_key: str | None = Field(default=None, min_length=1, max_length=64)
    extra_skills: list[str] = Field(default_factory=list, max_length=MAX_SKILLS_PER_ROLE)
    overrides: list[str] = Field(default_factory=list)
    model: str | None = Field(default=None, max_length=120)
    position: int = Field(default=0, ge=0)
    enabled: bool = True

    @field_validator("role_key")
    @classmethod
    def clean_role_key(cls, value: str | None) -> str | None:
        if value is not None and not _KEY_PATTERN.match(value):
            raise ValueError("role_key must use latin letters, digits and underscores")
        return value

    @field_validator("user_role_key")
    @classmethod
    def clean_user_role_key(cls, value: str | None) -> str | None:
        if value is not None and not _KEY_PATTERN.match(value):
            raise ValueError("user_role_key must use latin letters, digits and underscores")
        return value

    @field_validator("extra_skills")
    @classmethod
    def clean_extra_skills(cls, value: list[str]) -> list[str]:
        return _dedupe_strings(value)

    @field_validator("overrides")
    @classmethod
    def clean_overrides(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item.strip()]

    @model_validator(mode="after")
    def exactly_one_role_source(self) -> UserPresetRoleInput:
        has_base = self.role_key is not None
        has_user = self.user_role_key is not None
        if has_base == has_user:
            raise ValueError("exactly one of role_key or user_role_key must be set")
        return self


class UserPresetCreate(BaseModel):
    # name defaults to the base preset's name when base_preset_key is given.
    name: str | None = Field(default=None, max_length=MAX_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    base_preset_key: str | None = Field(default=None, min_length=1, max_length=64)
    override_instructions: str | None = Field(default=None, max_length=MAX_OVERRIDE_INSTRUCTIONS)
    replace_instructions: bool = False
    enabled: bool = True
    roles: list[UserPresetRoleInput] = Field(default_factory=list, max_length=30)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("name is empty")
        return stripped

    @field_validator("base_preset_key")
    @classmethod
    def clean_base_key(cls, value: str | None) -> str | None:
        if value is not None and not _KEY_PATTERN.match(value):
            raise ValueError("base_preset_key must use latin letters, digits and underscores")
        return value

    @field_validator("override_instructions")
    @classmethod
    def strip_override(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def require_name_source(self) -> UserPresetCreate:
        if not self.name and not self.base_preset_key:
            raise ValueError("name or base_preset_key is required")
        return self


class UserPresetUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=MAX_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    base_preset_key: str | None = Field(default=None, min_length=1, max_length=64)
    override_instructions: str | None = Field(default=None, max_length=MAX_OVERRIDE_INSTRUCTIONS)
    replace_instructions: bool | None = None
    enabled: bool | None = None
    roles: list[UserPresetRoleInput] | None = Field(default=None, max_length=30)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("name is empty")
        return stripped

    @field_validator("base_preset_key")
    @classmethod
    def clean_base_key(cls, value: str | None) -> str | None:
        if value is not None and not _KEY_PATTERN.match(value):
            raise ValueError("base_preset_key must use latin letters, digits and underscores")
        return value

    @field_validator("override_instructions")
    @classmethod
    def strip_override(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None


class UserPresetRoleRead(BaseModel):
    id: uuid.UUID
    role_key: str | None
    user_role_key: str | None
    extra_skills: list[str]
    overrides: list[str]
    model: str | None
    position: int
    enabled: bool


class UserPresetRead(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    # A reference optional base preset. base.instructions is never serialized.
    base_preset_key: str | None
    override_instructions: str | None
    replace_instructions: bool
    enabled: bool
    roles: list[UserPresetRoleRead]
    created_at: datetime
    updated_at: datetime


class UserPresetList(BaseModel):
    items: list[UserPresetRead]


class UserRoleCreate(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=MAX_NAME)
    system_prompt: str = Field(min_length=1, max_length=MAX_ROLE_PROMPT_CHARS)
    skills: list[str] = Field(default_factory=list, max_length=MAX_SKILLS_PER_ROLE)

    @field_validator("key")
    @classmethod
    def clean_key(cls, value: str) -> str:
        if not _KEY_PATTERN.match(value):
            raise ValueError("key must use latin letters, digits and underscores")
        return value

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("name is empty")
        return stripped

    @field_validator("system_prompt")
    @classmethod
    def strip_prompt(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("system_prompt is empty")
        return stripped

    @field_validator("skills")
    @classmethod
    def clean_skills(cls, value: list[str]) -> list[str]:
        return _dedupe_strings(value)


class UserRoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME)
    system_prompt: str | None = Field(default=None, min_length=1, max_length=MAX_ROLE_PROMPT_CHARS)
    skills: list[str] | None = Field(default=None, max_length=MAX_SKILLS_PER_ROLE)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("name is empty")
        return stripped

    @field_validator("system_prompt")
    @classmethod
    def strip_prompt(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("system_prompt is empty")
        return stripped

    @field_validator("skills")
    @classmethod
    def clean_skills(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _dedupe_strings(value)


class UserRoleRead(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    system_prompt: str
    skills: list[str]
    created_at: datetime
    updated_at: datetime


class UserRoleList(BaseModel):
    items: list[UserRoleRead]
