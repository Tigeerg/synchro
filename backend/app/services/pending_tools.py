"""State lifecycle for confirm-gated tool actions.

The model asks to run a ``danger: confirm`` skill; the server stores a
:class:`PendingTool` and the user decides. This module owns the shared reading
side of that lifecycle:

* ``reconcile_stale`` turns an abandoned ``executing`` row into ``unknown`` —
  the action may already have happened, so it is never retried automatically;
* ``list_actions`` / ``get_action`` are owner/conversation scoped;
* ``action_payload`` is the single API shape used by list, get and resolve.

Consent itself (``ToolApproval``, argument digest, auto-approve policy) stays in
``services.tool_approval`` / ``services.chat`` and is not duplicated here.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.pending_tool import PendingTool
from app.services.tool_approval import action_arguments

UNKNOWN_RESULT = (
    "Результат неизвестен: выполнение было начато, но сервер не сохранил итог "
    "(перезапуск или потеря связи). Действие не повторяется автоматически — "
    "проверьте внешний эффект."
)

REJECTED_RESULT = "Отклонено пользователем."

ACTIONABLE_STATUSES = ("pending", "executing", "unknown")
TERMINAL_STATUSES = ("approved", "rejected", "failed", "unknown")
ALL_STATUSES = ("pending", "executing", "approved", "rejected", "failed", "unknown")


def _now() -> datetime:
    return datetime.now(UTC)


async def reconcile_stale(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    settings: Settings,
) -> int:
    """Mark abandoned ``executing`` rows as ``unknown`` (never retry them).

    ``started_at IS NULL`` is a legacy row claimed before migration 0075; it has
    no trustworthy start time, so it is treated as abandoned as well.
    """
    cutoff = _now() - timedelta(seconds=settings.pending_tool_stale_seconds)
    result = await session.execute(
        update(PendingTool)
        .where(
            PendingTool.user_id == user_id,
            PendingTool.conversation_id == conversation_id,
            PendingTool.status == "executing",
            or_(
                PendingTool.started_at.is_(None),
                and_(PendingTool.started_at < cutoff, PendingTool.started_at.is_not(None)),
            ),
        )
        .values(status="unknown", result=UNKNOWN_RESULT, resolved_at=_now())
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


async def mark_orphaned_executing(session: AsyncSession) -> int:
    """Mark every ``executing`` row as ``unknown`` on server startup.

    The deployment runs a single backend process (see ``docker-entrypoint.sh``),
    so no action can still be running in this process when it starts. A row in
    ``executing`` therefore belongs to a previous process that died mid-action;
    its outcome is unknown and must not be retried automatically.
    """
    result = await session.execute(
        update(PendingTool)
        .where(PendingTool.status == "executing")
        .values(status="unknown", result=UNKNOWN_RESULT, resolved_at=_now())
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


async def list_actions(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    statuses: tuple[str, ...] | None,
    limit: int,
) -> list[PendingTool]:
    stmt = select(PendingTool).where(
        PendingTool.user_id == user_id,
        PendingTool.conversation_id == conversation_id,
    )
    if statuses:
        stmt = stmt.where(PendingTool.status.in_(statuses))
    stmt = stmt.order_by(PendingTool.created_at.desc()).limit(limit)
    rows = await session.scalars(stmt)
    return list(rows)


async def get_action(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    action_id: uuid.UUID,
) -> PendingTool | None:
    row = await session.get(PendingTool, action_id)
    if row is None or row.user_id != user_id or row.conversation_id != conversation_id:
        return None
    return row


def action_payload(
    row: PendingTool,
    *,
    already_resolved: bool = False,
    conflict: bool = False,
) -> dict[str, Any]:
    """The one public shape for a confirmation action."""
    arguments = action_arguments(dict(row.arguments or {}))
    return {
        "id": str(row.id),
        "skill_key": row.skill_key,
        "summary": row.summary,
        "arguments": arguments,
        "status": row.status,
        "result": row.result,
        "detail": row.detail,
        "created_at": row.created_at,
        "started_at": row.started_at,
        "resolved_at": row.resolved_at,
        "already_resolved": already_resolved,
        "conflict": conflict,
    }
