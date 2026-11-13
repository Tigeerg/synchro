from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

PlatformProviderKind = Literal["openai_compatible", "gemini_direct", "anthropic_direct", "mock"]


class PlatformProviderRead(BaseModel):
    """Public representation of a platform provider.

    ``api_key_encrypted`` is never returned; only ``has_key`` and the last-four
    ``api_key_hint`` are exposed so the owner can recognise the key.
    """

    id: uuid.UUID
    name: str
    kind: PlatformProviderKind
    base_url: str | None
    has_key: bool
    api_key_hint: str | None
    models: list[str]
    image_models: list[str] = Field(default_factory=list)
    video_models: list[str] = Field(default_factory=list)
    speech_models: list[str] = Field(default_factory=list)
    default_model: str
    default_image_model: str | None = None
    default_video_model: str | None = None
    default_audio_model: str | None = None
    prices: dict[str, list[float]]
    enabled: bool
    # Usage overview (Step 2.10.2): how many accounts are assigned to this key
    # and their cumulative spend, so the owner sees the key's load at a glance.
    assigned_users: int = 0
    spent_rub: float = 0
    created_at: datetime
    updated_at: datetime


class PlatformProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: PlatformProviderKind
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str = Field(min_length=1, max_length=4096)
    models: list[str] = Field(default_factory=list)
    image_models: list[str] = Field(default_factory=list)
    video_models: list[str] = Field(default_factory=list)
    speech_models: list[str] = Field(default_factory=list)
    default_model: str = Field(default="", max_length=120)
    default_image_model: str | None = Field(default=None, max_length=120)
    default_video_model: str | None = Field(default=None, max_length=120)
    default_audio_model: str | None = Field(default=None, max_length=120)
    prices: dict[str, list[float]] = Field(default_factory=dict)
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("provider name is empty")
        return stripped

    @field_validator("api_key")
    @classmethod
    def strip_key(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("api_key must not be empty")
        return stripped


class PlatformProviderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: PlatformProviderKind | None = None
    base_url: str | None = Field(default=None, max_length=500)
    # Empty/omitted api_key keeps the previously stored (still-encrypted) key.
    api_key: str | None = Field(default=None, max_length=4096)
    models: list[str] | None = None
    image_models: list[str] | None = None
    video_models: list[str] | None = None
    speech_models: list[str] | None = None
    default_model: str | None = Field(default=None, max_length=120)
    default_image_model: str | None = Field(default=None, max_length=120)
    default_video_model: str | None = Field(default=None, max_length=120)
    default_audio_model: str | None = Field(default=None, max_length=120)
    prices: dict[str, list[float]] | None = None
    enabled: bool | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("provider name is empty")
        return stripped

    @field_validator("api_key")
    @classmethod
    def strip_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        return stripped


class PlatformProviderList(BaseModel):
    items: list[PlatformProviderRead]
