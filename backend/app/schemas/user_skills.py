from __future__ import annotations

import re
import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

# A user skill is entirely the user's own text (an ``SKILL.md`` overlay), so the
# only lengths we must bound are the user's own texts and counts (S2).
MAX_SKILL_NAME = 80
MAX_INSTRUCTION_BODY = 16_000
MAX_TOOL_ALLOWLIST = 30
MAX_USER_SKILLS_PER_USER = 50
MAX_DESCRIPTION = 4_000

_KEY_PATTERN = re.compile(r"^[a-z0-9_]{1,64}$")

_EXECUTORS_LABELS = frozenset({"server", "cloud", "device"})


def _dedupe_strings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        cleaned = value.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _clean_executors(values: list[str] | None) -> list[str] | None:
    """Normalize a user-skill executors list; ``None``/empty stays ``None``."""
    if not values:
        return None
    cleaned = _dedupe_strings(values)
    unknown = [value for value in cleaned if value not in _EXECUTORS_LABELS]
    if unknown:
        raise ValueError(f"unknown executor(s): {', '.join(unknown)}")
    return cleaned or None


class UserSkillCreate(BaseModel):
    # Optional; when omitted, the service derives a snake/latin key from `name`.
    key: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=MAX_SKILL_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    instruction_body: str = Field(min_length=1, max_length=MAX_INSTRUCTION_BODY)
    role_key: str | None = Field(default=None, min_length=1, max_length=64)
    user_role_key: str | None = Field(default=None, min_length=1, max_length=64)
    tool_allowlist: list[str] = Field(default_factory=list, max_length=MAX_TOOL_ALLOWLIST)
    enabled: bool = True
    executors: list[str] | None = Field(default=None, max_length=3)

    @field_validator("key")
    @classmethod
    def clean_key(cls, value: str | None) -> str | None:
        if value is not None and not _KEY_PATTERN.match(value):
            raise ValueError("key must use latin letters, digits and underscores")
        return value

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("name is empty")
        return stripped

    @field_validator("instruction_body")
    @classmethod
    def strip_body(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("instruction_body is empty")
        return stripped

    @field_validator("description")
    @classmethod
    def strip_description(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("tool_allowlist")
    @classmethod
    def clean_allowlist(cls, value: list[str]) -> list[str]:
        return _dedupe_strings(value)

    @field_validator("executors")
    @classmethod
    def clean_executors(cls, value: list[str] | None) -> list[str] | None:
        return _clean_executors(value)

    @model_validator(mode="after")
    def at_most_one_target(self) -> UserSkillCreate:
        if self.role_key is not None and self.user_role_key is not None:
            raise ValueError("only one of role_key or user_role_key may be set")
        return self


class UserSkillUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=MAX_SKILL_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    instruction_body: str | None = Field(
        default=None, min_length=1, max_length=MAX_INSTRUCTION_BODY
    )
    role_key: str | None = Field(default=None, min_length=1, max_length=64)
    user_role_key: str | None = Field(default=None, min_length=1, max_length=64)
    tool_allowlist: list[str] | None = Field(default=None, max_length=MAX_TOOL_ALLOWLIST)
    enabled: bool | None = None
    executors: list[str] | None = Field(default=None, max_length=3)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("name is empty")
        return stripped

    @field_validator("instruction_body")
    @classmethod
    def strip_body(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("instruction_body is empty")
        return stripped

    @field_validator("description")
    @classmethod
    def strip_description(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("tool_allowlist")
    @classmethod
    def clean_allowlist(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _dedupe_strings(value)

    @field_validator("executors")
    @classmethod
    def clean_executors(cls, value: list[str] | None) -> list[str] | None:
        return _clean_executors(value)

    @model_validator(mode="after")
    def at_most_one_target(self) -> UserSkillUpdate:
        if self.role_key is not None and self.user_role_key is not None:
            raise ValueError("only one of role_key or user_role_key may be set")
        return self


class UserSkillImport(BaseModel):
    # "text" uses `text`; "github_url" fetches and parses a SKILL.md (SSRF-safe).
    source: str = "text"
    text: str | None = Field(default=None, max_length=MAX_INSTRUCTION_BODY)
    github_url: str | None = Field(default=None, max_length=2048)
    # Optional explicit name override; otherwise the parser's inferred name.
    name: str | None = Field(default=None, min_length=1, max_length=MAX_SKILL_NAME)

    @model_validator(mode="after")
    def require_source(self) -> UserSkillImport:
        if self.source == "text":
            if not self.text or not self.text.strip():
                raise ValueError("text is required for the text source")
            if self.github_url:
                raise ValueError("github_url is not used for the text source")
        elif self.source == "github_url":
            if not self.github_url:
                raise ValueError("github_url is required for the github_url source")
            if self.text:
                raise ValueError("text is not used for the github_url source")
        else:
            raise ValueError("source must be 'text' or 'github_url'")
        return self


class UserSkillRead(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    description: str | None
    role_key: str | None
    user_role_key: str | None
    tool_allowlist: list[str]
    executors: list[str]
    enabled: bool
    created_at: datetime
    updated_at: datetime


class UserSkillList(BaseModel):
    items: list[UserSkillRead]


class UserSkillSummaryItem(BaseModel):
    key: str
    updated_at: datetime


class UserSkillSummaryList(BaseModel):
    items: list[UserSkillSummaryItem]
