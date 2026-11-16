from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

NewsSourceKind = Literal["rss", "url", "email", "telegram"]


class NewsSourceCreate(BaseModel):
    kind: NewsSourceKind = "rss"
    name: str = Field(min_length=1, max_length=200)
    url: str | None = Field(default=None, max_length=2000)
    topics: list[str] | None = None
    enabled: bool = True


class NewsSourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    url: str | None = Field(default=None, max_length=2000)
    topics: list[str] | None = None
    enabled: bool | None = None


class NewsSourceRead(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    url: str | None
    topics: list[str] | None
    enabled: bool
    last_fetched_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class NewsSourceList(BaseModel):
    items: list[NewsSourceRead] = Field(default_factory=list)
    total: int = 0


class NewsItemRead(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID | None
    url: str | None
    title: str
    summary: str | None
    published_at: datetime | None
    topics: list[str] | None
    read: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class NewsItemList(BaseModel):
    items: list[NewsItemRead] = Field(default_factory=list)
    total: int = 0


class NewsDigestSection(BaseModel):
    topic: str
    items: list[NewsItemRead] = Field(default_factory=list)


class NewsDigest(BaseModel):
    sections: list[NewsDigestSection] = Field(default_factory=list)
    total: int = 0


class NewsFetchResult(BaseModel):
    """Outcome of a manual/background fetch across the user's sources."""

    fetched: int = 0
    created: int = 0
    duplicates: int = 0
    errors: list[str] = Field(default_factory=list)
