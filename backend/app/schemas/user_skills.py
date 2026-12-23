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
MAX_RESOURCES = 20
MAX_RESOURCE_PATH = 120
MAX_RESOURCE_BYTES = 100_000
_RESOURCE_PREFIXES = ("references/", "scripts/", "assets/")


def _clean_resources(value: dict[str, str] | None) -> dict[str, str] | None:
    """Validate/normalize progressive-disclosure files for a user skill."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("resources must be an object {path: text}")
    cleaned: dict[str, str] = {}
    total = 0
    for raw_path, raw_text in value.items():
        if not isinstance(raw_path, str) or not isinstance(raw_text, str):
            raise ValueError("resource paths and contents must be strings")
        path = raw_path.replace("\\", "/").strip().lstrip("/")
        if not path or ".." in path.split("/") or len(path) > MAX_RESOURCE_PATH:
            raise ValueError(f"invalid resource path: {raw_path!r}")
        if not path.startswith(_RESOURCE_PREFIXES):
            raise ValueError("resource path must start with references/, scripts/ or assets/")
        size = len(raw_text.encode("utf-8"))
        if size > MAX_RESOURCE_BYTES:
            raise ValueError(f"resource {path} is larger than {MAX_RESOURCE_BYTES} bytes")
        cleaned[path] = raw_text
        total += size
        if len(cleaned) > MAX_RESOURCES:
            raise ValueError(f"at most {MAX_RESOURCES} resources are allowed")
    if total > MAX_RESOURCE_BYTES * 4:
        raise ValueError("total resources size is too large")
    return cleaned or None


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
    resources: dict[str, str] | None = None

    @field_validator("resources")
    @classmethod
    def clean_resources(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        return _clean_resources(value)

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
    resources: dict[str, str] | None = None

    @field_validator("resources")
    @classmethod
    def clean_resources(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        return _clean_resources(value)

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
    resources: dict[str, str] | None = None

    @field_validator("resources")
    @classmethod
    def clean_resources(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        return _clean_resources(value)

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
    resources: dict[str, str] = Field(default_factory=dict)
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


# --- skill evaluation (skill-creator style with/without comparison) ----------

MAX_EVAL_CASES = 10
MAX_EVAL_PROMPT = 2_000
MAX_EVAL_MARKERS = 10
MAX_EVAL_MARKER = 200


class SkillEvalCase(BaseModel):
    prompt: str = Field(min_length=1, max_length=MAX_EVAL_PROMPT)
    expect: list[str] = Field(default_factory=list, max_length=MAX_EVAL_MARKERS)
    avoid: list[str] = Field(default_factory=list, max_length=MAX_EVAL_MARKERS)

    @field_validator("prompt")
    @classmethod
    def strip_prompt(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("prompt is empty")
        return stripped

    @field_validator("expect", "avoid")
    @classmethod
    def clean_markers(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for marker in value:
            text = marker.strip()[:MAX_EVAL_MARKER]
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned


class SkillEvalRequest(BaseModel):
    cases: list[SkillEvalCase] = Field(min_length=1, max_length=MAX_EVAL_CASES)
    # Optional draft overrides so a user can evaluate a proposed version before
    # applying it (stored body/resources are used when omitted).
    instruction_body: str | None = Field(default=None, max_length=MAX_INSTRUCTION_BODY)
    resources: dict[str, str] | None = None

    @field_validator("resources")
    @classmethod
    def clean_resources(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        return _clean_resources(value)

    @field_validator("instruction_body")
    @classmethod
    def strip_body(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("instruction_body is empty")
        return stripped


class SkillEvalVariant(BaseModel):
    output: str
    passed: bool
    matched: list[str]
    missing: list[str]
    avoided: list[str]
    input_tokens: int
    output_tokens: int
    cost_rub: float


class SkillEvalCaseResult(BaseModel):
    prompt: str
    expect: list[str]
    avoid: list[str]
    with_skill: SkillEvalVariant
    without_skill: SkillEvalVariant


class SkillEvalMetrics(BaseModel):
    total: int
    with_passed: int
    without_passed: int
    with_pass_rate: float
    without_pass_rate: float
    delta: float
    with_input_tokens: int
    without_input_tokens: int
    with_output_tokens: int
    without_output_tokens: int
    cost_rub: float


class SkillEvalResult(BaseModel):
    skill_id: uuid.UUID
    cases: list[SkillEvalCaseResult]
    metrics: SkillEvalMetrics
    used_draft: bool
