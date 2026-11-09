from __future__ import annotations

from pydantic import BaseModel


class CapabilityRead(BaseModel):
    id: str
    name: str
    description: str
    available: bool
    executors: list[str]
    hint: str


class CapabilityList(BaseModel):
    items: list[CapabilityRead]
