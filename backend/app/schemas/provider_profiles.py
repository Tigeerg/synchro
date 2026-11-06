from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

ProviderKind = Literal["mock", "openai_compatible", "gemini_direct", "anthropic_direct"]

PriceTable = dict[str, tuple[float, float]]


class ProviderProfileRead(BaseModel):
    """Public representation: key material is reduced to a boolean and a hint."""

    id: uuid.UUID
    name: str
    kind: ProviderKind
    base_url: str | None
    has_key: bool
    api_key_hint: str | None
    models: list[str]
    default_model: str
    prices: PriceTable
    enabled: bool
    created_at: datetime
    updated_at: datetime


class ProviderProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: ProviderKind
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=4096)
    models: list[str]
    default_model: str = Field(min_length=1, max_length=120)
    prices: PriceTable = Field(default_factory=dict)
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("profile name is empty")
        return stripped


class ProviderProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: ProviderKind | None = None
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=4096)
    models: list[str] | None = None
    default_model: str | None = Field(default=None, min_length=1, max_length=120)
    prices: PriceTable | None = None
    enabled: bool | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("profile name is empty")
        return stripped


class ProviderProfileList(BaseModel):
    items: list[ProviderProfileRead]


class ModelDiscoveryRequest(BaseModel):
    """Input for fetching the model catalog of an OpenAI-compatible endpoint."""

    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=4096)
    profile_id: uuid.UUID | None = None


class ModelDiscoveryResult(BaseModel):
    models: list[str]
