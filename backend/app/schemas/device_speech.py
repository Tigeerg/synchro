from __future__ import annotations

import uuid
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DeviceSpeechPolicy(StrEnum):
    """How a speech request picks its executor (Step 3.1, Д2)."""

    prefer_device_then_cloud = "prefer_device_then_cloud"
    none = "none"


class _RoutingFields(BaseModel):
    policy: DeviceSpeechPolicy = DeviceSpeechPolicy.prefer_device_then_cloud
    device_id: uuid.UUID | None = Field(default=None, description="Explicit online device, if any")


class DeviceSTTRequest(_RoutingFields):
    """Transcribe on an online device or fall back to the server's cloud STT.

    ``path`` is an audio file already inside the chosen device's sandbox root
    (device executor). ``audio_base64`` optionally carries the raw PCM so the
    cloud fallback can recognize without a re-upload when policy prefers it.
    """

    path: str | None = Field(default=None, max_length=500)
    audio_base64: str | None = Field(default=None)
    language: str | None = Field(default=None, max_length=32)
    task: str | None = Field(default=None, max_length=32)
    preprocess: bool | None = None
    sample_rate: int = Field(default=16000)

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped or ".." in stripped.split("/"):
            raise ValueError("path must be a relative agent-root path")
        return stripped


class DeviceTTSRequest(_RoutingFields):
    text: str = Field(min_length=1, max_length=2000)
    voice: str | None = Field(default=None, max_length=120)
    out: str | None = Field(default=None, max_length=500)
    length_scale: float | None = Field(default=None, ge=0.1, le=4.0)


class SpeechDeviceResult(BaseModel):
    """Unified routing response (device vs cloud executor shapes differ)."""

    model_config = ConfigDict(extra="allow")

    executor: str
    device_id: uuid.UUID | None = None
    task_id: uuid.UUID | None = None
    status: str | None = None
    output: str | None = None
    error: str | None = None
    result: dict | None = None
    content_type: str | None = None
    audio_base64: str | None = None
