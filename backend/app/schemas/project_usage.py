from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProjectUsagePeriod(BaseModel):
    days: int
    from_: datetime = Field(alias="from")
    to: datetime

    model_config = ConfigDict(populate_by_name=True)


class ProjectUsageTotals(BaseModel):
    messages: int
    input_tokens: int
    output_tokens: int
    cost_rub: float


class ProjectUsageByConversation(BaseModel):
    conversation_id: uuid.UUID
    title: str
    messages: int
    input_tokens: int
    output_tokens: int
    cost_rub: float


class ProjectUsage(BaseModel):
    period: ProjectUsagePeriod
    totals: ProjectUsageTotals
    by_conversation: list[ProjectUsageByConversation]
