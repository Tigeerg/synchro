from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

AuthKind = Literal["key", "password"]


class ServerConnectionRead(BaseModel):
    """Public representation: auth material is reduced to a boolean and a hint."""

    id: uuid.UUID
    name: str
    host: str
    port: int
    username: str
    auth_kind: AuthKind
    has_auth: bool
    auth_hint: str | None = None
    note: str | None = None
    created_at: datetime
    updated_at: datetime


class ServerConnectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=120)
    auth_kind: AuthKind = "key"
    # Private key (PEM) or password; at most 32 KB so a stray paste cannot
    # balloon the request. Never echoed back by the API.
    key: str | None = Field(default=None, max_length=32768)
    passphrase: str | None = Field(default=None, max_length=1024)
    password: str | None = Field(default=None, max_length=1024)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("host", "username")
    @classmethod
    def _strip(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be empty")
        return cleaned


class ServerConnectionUpdate(BaseModel):
    """Partial update; auth fields replace the stored secret when given."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    host: str | None = Field(default=None, min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = Field(default=None, min_length=1, max_length=120)
    auth_kind: AuthKind | None = None
    key: str | None = Field(default=None, max_length=32768)
    passphrase: str | None = Field(default=None, max_length=1024)
    password: str | None = Field(default=None, max_length=1024)
    note: str | None = Field(default=None, max_length=500)
