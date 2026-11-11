from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation, Message
from app.models.project import Project
from app.models.user import User
from app.schemas.project_usage import (
    ProjectUsage,
    ProjectUsageByConversation,
    ProjectUsagePeriod,
    ProjectUsageTotals,
)
from app.services.projects import get_owned_project

# Sentinel for the "all time" mode: `days == 0` means no lower time bound.
_ALL_TIME_START = datetime(2000, 1, 1, tzinfo=UTC)


def _num(value) -> int:
    return int(value or 0)


def _money(value) -> float:
    return round(float(value or 0), 4)


async def get_project_usage(
    session: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    days: int,
) -> ProjectUsage:
    """Aggregate message token/cost usage for one project over the last `days` days.

    Only main-thread messages count (branch_id IS NULL), matching the hub card
    number. GROUP BY uses plain columns so the SQL compiles identically under
    SQLite and PostgreSQL; sums are coalesced to zero and further merged in
    Python.
    """
    project: Project = await get_owned_project(session, user, project_id)
    now = datetime.now(UTC)
    if days == 0:
        # "all time": no lower bound sentinel
        from_date = _ALL_TIME_START
    else:
        from_date = now - timedelta(days=days)

    rows = (
        await session.execute(
            select(
                Conversation.id,
                Conversation.title,
                func.count(Message.id),
                func.coalesce(func.sum(Message.input_tokens), 0),
                func.coalesce(func.sum(Message.output_tokens), 0),
                func.coalesce(func.sum(Message.cost_rub), 0),
            )
            .select_from(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Conversation.project_id == project.id,
                Conversation.user_id == user.id,
                Message.created_at >= from_date,
                Message.branch_id.is_(None),
            )
            .group_by(Conversation.id, Conversation.title)
        )
    ).all()

    by_conversation = [
        ProjectUsageByConversation(
            conversation_id=conversation_id,
            title=title or "New chat",
            messages=_num(messages),
            input_tokens=_num(inp),
            output_tokens=_num(out),
            cost_rub=_money(cost),
        )
        for conversation_id, title, messages, inp, out, cost in rows
    ]
    by_conversation.sort(key=lambda item: (-item.cost_rub, item.title, str(item.conversation_id)))

    totals = ProjectUsageTotals(
        messages=sum(item.messages for item in by_conversation),
        input_tokens=sum(item.input_tokens for item in by_conversation),
        output_tokens=sum(item.output_tokens for item in by_conversation),
        cost_rub=round(sum(item.cost_rub for item in by_conversation), 4),
    )

    return ProjectUsage(
        period=ProjectUsagePeriod(days=days, from_=from_date, to=now),
        totals=totals,
        by_conversation=by_conversation,
    )
