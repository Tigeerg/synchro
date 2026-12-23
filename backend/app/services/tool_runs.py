from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tool_run import ToolRun
from app.schemas.skills import ToolRunList, ToolRunRead

MAX_RESULT_CHARS = 4_000
MAX_ERROR_CHARS = 2_000
MAX_SUMMARY_CHARS = 500
MAX_DETAIL_CHARS = 4_000


def _bound(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    if len(value) <= limit:
        return value
    return value[: limit - 3] + "..."


async def record_tool_run(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    skill_key: str,
    arguments: dict[str, Any],
    status: str,
    result: str | None = None,
    error: str | None = None,
    summary: str | None = None,
    detail: str | None = None,
) -> ToolRun:
    run = ToolRun(
        user_id=user_id,
        conversation_id=conversation_id,
        skill_key=skill_key,
        arguments=arguments,
        result=_bound(result, MAX_RESULT_CHARS),
        summary=_bound(summary, MAX_SUMMARY_CHARS),
        detail=_bound(detail, MAX_DETAIL_CHARS),
        status=status,
        error=_bound(error, MAX_ERROR_CHARS),
        completed_at=datetime.now(UTC) if status in {"ok", "error"} else None,
    )
    session.add(run)
    await session.commit()
    await session.refresh(run)
    return run


async def list_tool_runs(
    session: AsyncSession,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    limit: int = 50,
    offset: int = 0,
) -> ToolRunList:
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    conditions = [
        ToolRun.conversation_id == conversation_id,
        ToolRun.user_id == user_id,
    ]
    total = await session.scalar(select(func.count(ToolRun.id)).where(*conditions)) or 0
    rows = list(
        await session.scalars(
            select(ToolRun)
            .where(*conditions)
            .order_by(ToolRun.created_at.desc(), ToolRun.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    return ToolRunList(
        items=[ToolRunRead.model_validate(run) for run in rows],
        total=total,
    )
