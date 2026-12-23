from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_provider, get_session
from app.core.config import Settings
from app.models.user import User
from app.services import agent_tuning
from app.services.ai.base import ChatProvider
from app.services.quotas import check_quota

router = APIRouter(prefix="/agent/tuning", tags=["agent-tuning"])

STOCK_NOTES = {
    "answer": "Стандартные правила качества ответов платформы.",
    "skills": "Стандартные правила выбора инструментов и экономии платформы.",
}


class TuningItem(BaseModel):
    kind: Literal["answer", "skills"]
    instructions: str
    summary: str | None
    applied_at: str


class TuningState(BaseModel):
    items: list[TuningItem]
    stock: dict[str, str]


class TuningAnalyzeRequest(BaseModel):
    kind: Literal["answer", "skills"]


class TuningProposal(BaseModel):
    kind: Literal["answer", "skills"]
    summary: str
    instructions: str
    traces: int
    conditions: list[str]
    usage: dict[str, Any]


class TuningApplyRequest(BaseModel):
    kind: Literal["answer", "skills"]
    instructions: str = Field(min_length=1, max_length=4000)
    summary: str | None = Field(default=None, max_length=1000)


@router.get("", response_model=TuningState)
async def get_tuning_state(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TuningState:
    active = await agent_tuning.list_active_tunings(session, user.id)
    items: list[TuningItem] = []
    for kind in agent_tuning.TUNING_KINDS:
        row = active.get(kind)
        if row is not None:
            items.append(
                TuningItem(
                    kind=kind,
                    instructions=row.instructions,
                    summary=row.summary,
                    applied_at=row.updated_at.isoformat() if row.updated_at else "",
                )
            )
    return TuningState(items=items, stock=STOCK_NOTES)


@router.post("/analyze", response_model=TuningProposal)
async def analyze_tuning(
    payload: TuningAnalyzeRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    provider: ChatProvider = Depends(get_provider),
) -> TuningProposal:
    """Analyze recent traces and return a proposal (does not apply it)."""
    await check_quota(session, user.id, settings)
    result = await agent_tuning.analyze_traces(session, provider, settings, user, payload.kind)
    return TuningProposal(**result)


@router.post("/apply", response_model=TuningItem)
async def apply_tuning(
    payload: TuningApplyRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TuningItem:
    row = await agent_tuning.apply_tuning(
        session,
        user,
        kind=payload.kind,
        instructions=payload.instructions,
        summary=payload.summary,
    )
    return TuningItem(
        kind=row.kind,
        instructions=row.instructions,
        summary=row.summary,
        applied_at=row.updated_at.isoformat() if row.updated_at else "",
    )


@router.delete("/{kind}", status_code=204)
async def rollback_tuning(
    kind: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Rollback to stock behaviour (deactivates the active tuning for scope)."""
    await agent_tuning.rollback_tuning(session, user, kind)
