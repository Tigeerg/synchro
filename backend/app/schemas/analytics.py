from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AnalyticsPeriod(BaseModel):
    days: int
    hours: int | None = None
    from_: datetime = Field(alias="from")
    to: datetime

    model_config = ConfigDict(populate_by_name=True)


class AnalyticsTierSplit(BaseModel):
    """Approximate cost split by the users' current account tier.

    ``platform`` groups ``managed`` and ``trial`` accounts (platform keys +
    quotas); ``byok`` is bring-your-own-key. Approximate: a user's whole period
    cost is attributed to their current tier, not the tier at spend time.
    """

    platform_cost_rub: float = 0.0
    byok_cost_rub: float = 0.0


class AnalyticsTotals(BaseModel):
    users: int
    conversations: int
    messages: int
    input_tokens: int
    output_tokens: int
    cost_rub: float
    by_tier: AnalyticsTierSplit = AnalyticsTierSplit()


class AnalyticsUser(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str
    conversations: int
    messages: int
    input_tokens: int
    output_tokens: int
    cost_rub: float
    last_activity: datetime | None


class AnalyticsProject(BaseModel):
    project_id: uuid.UUID | None
    name: str
    preset_key: str | None
    conversations: int
    messages: int
    input_tokens: int
    output_tokens: int
    cost_rub: float


class AnalyticsPreset(BaseModel):
    preset_key: str
    conversations: int
    messages: int
    input_tokens: int
    output_tokens: int
    cost_rub: float
    avg_cost_per_message: float


class AnalyticsModel(BaseModel):
    model: str
    messages: int
    input_tokens: int
    output_tokens: int
    cost_rub: float


class AnalyticsDaily(BaseModel):
    date: str
    messages: int
    cost_rub: float


class AnalyticsResponse(BaseModel):
    period: AnalyticsPeriod
    totals: AnalyticsTotals
    users: list[AnalyticsUser]
    projects: list[AnalyticsProject]
    presets: list[AnalyticsPreset]
    models: list[AnalyticsModel]
    daily: list[AnalyticsDaily]
