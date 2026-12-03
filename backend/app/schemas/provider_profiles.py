from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

ProviderKind = Literal["openai_compatible", "gemini_direct", "anthropic_direct"]

PriceTable = dict[str, tuple[float, float]]


class ProviderProfileRead(BaseModel):
    """Public representation: key material is reduced to a boolean and a hint."""

    id: uuid.UUID
    name: str
    kind: ProviderKind
    base_url: str | None
    has_key: bool
    api_key_hint: str | None
    has_proxy: bool = False
    proxy_url_hint: str | None = None
    rub_per_usd: float | None = None
    models: list[str]
    image_models: list[str] = []
    video_models: list[str] = []
    speech_models: list[str] = []
    model_providers: dict[str, str]
    default_model: str
    default_image_model: str | None = None
    default_video_model: str | None = None
    default_audio_model: str | None = None
    prices: PriceTable
    model_context_windows: dict[str, int] = Field(default_factory=dict)
    enabled: bool
    created_at: datetime
    updated_at: datetime


class ProviderProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: ProviderKind
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=4096)
    proxy_url: str | None = Field(default=None, max_length=500)
    rub_per_usd: float | None = Field(default=None, ge=0)
    models: list[str]
    image_models: list[str] = []
    video_models: list[str] = []
    speech_models: list[str] = []
    model_providers: dict[str, str] = Field(default_factory=dict)
    default_model: str = Field(min_length=1, max_length=120)
    default_image_model: str | None = Field(default=None, max_length=120)
    default_video_model: str | None = Field(default=None, max_length=120)
    default_audio_model: str | None = Field(default=None, max_length=120)
    prices: PriceTable = Field(default_factory=dict)
    model_context_windows: dict[str, int] = Field(default_factory=dict)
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
    proxy_url: str | None = Field(default=None, max_length=500)
    rub_per_usd: float | None = Field(default=None, ge=0)
    models: list[str] | None = None
    image_models: list[str] | None = None
    video_models: list[str] | None = None
    speech_models: list[str] | None = None
    model_providers: dict[str, str] | None = None
    default_model: str | None = Field(default=None, min_length=1, max_length=120)
    default_image_model: str | None = Field(default=None, max_length=120)
    default_video_model: str | None = Field(default=None, max_length=120)
    default_audio_model: str | None = Field(default=None, max_length=120)
    prices: PriceTable | None = None
    model_context_windows: dict[str, int] | None = None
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
    proxy_url: str | None = Field(default=None, max_length=500)
    rub_per_usd: float | None = Field(default=None, ge=0)
    profile_id: uuid.UUID | None = None


class DiscoveredModel(BaseModel):
    id: str
    provider: str | None = None
    category: str | None = None
    selectable: bool = True
    price_unit: str | None = None
    input_price: float | None = None
    output_price: float | None = None
    price_from: float | None = None
    price_to: float | None = None
    context_length: int | None = None
    # Capability markup (BUG-010). ``inputs`` lists the modalities the model
    # accepts (``text``/``image``) and ``outputs`` the ones it produces. The
    # default ``text`` -> ``text`` matches the current behavior and keeps every
    # selectable chat model text-capable. Image-generation models are marked
    # ``outputs=["image"]``; vision/multimodal chat models gain ``"image"`` in
    # inputs. ``model_dump()`` persists these into
    # ``ProviderProfile.discovered_models``.
    inputs: list[str] = Field(default_factory=lambda: ["text"])
    outputs: list[str] = Field(default_factory=lambda: ["text"])


class ModelDiscoveryResult(BaseModel):
    models: list[str]
    items: list[DiscoveredModel] = Field(default_factory=list)
    # Currency the discovered prices are expressed in. AITunnel publishes RUB;
    # OpenRouter publishes USD and is converted with `rub_per_usd`. The dialog
    # uses this to show the exchange-rate field only when it is actually needed.
    price_currency: Literal["RUB", "USD"] | None = None
