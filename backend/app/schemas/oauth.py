from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OAuthProviderStatus(BaseModel):
    provider: str
    enabled: bool


class OAuthProvidersRead(BaseModel):
    items: list[OAuthProviderStatus]


class OAuthStartRead(BaseModel):
    url: str


class OAuthLink(ORMModel):
    provider: str
    email: str | None
    display_name: str | None
    created_at: datetime


class OAuthLinksRead(BaseModel):
    items: list[OAuthLink]
