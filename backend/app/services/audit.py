from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.user import User


async def record(
    session: AsyncSession,
    actor_id: uuid.UUID | None,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict | None = None,
) -> None:
    """Append an audit entry, best-effort.

    Intended for owner-only admin actions: an audit write must never break the
    primary action it documents. Any failure (e.g. a transient DB error) is
    swallowed and rolled back, so the caller's already-committed primary change
    stands even if the log cannot be written.
    """
    try:
        session.add(
            AuditLog(
                actor_id=actor_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                details=details,
            )
        )
        await session.commit()
    except Exception:
        await session.rollback()


async def list_entries(
    session: AsyncSession,
    *,
    action: str | None = None,
    actor_id: uuid.UUID | None = None,
    dt_from: datetime | None = None,
    dt_to: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AuditLog], dict[uuid.UUID, str], int]:
    """Return (entries, actor_email_by_id, total) for the audit log.

    Filtering is optional per column; entries are returned newest-first. The
    matching users' emails are fetched in one query for display (a missing or
    deleted actor yields ``None`` in the response).
    """
    conditions = []
    if action:
        conditions.append(AuditLog.action == action)
    if actor_id is not None:
        conditions.append(AuditLog.actor_id == actor_id)
    if dt_from is not None:
        conditions.append(AuditLog.created_at >= dt_from)
    if dt_to is not None:
        conditions.append(AuditLog.created_at <= dt_to)

    count_stmt = select(func.count()).select_from(AuditLog)
    if conditions:
        count_stmt = count_stmt.where(*conditions)
    total = int(await session.scalar(count_stmt) or 0)

    stmt = select(AuditLog)
    if conditions:
        stmt = stmt.where(*conditions)
    stmt = stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).offset(offset)
    entries = list((await session.execute(stmt)).scalars().all())

    actor_ids = {e.actor_id for e in entries if e.actor_id is not None}
    emails: dict[uuid.UUID, str] = {}
    if actor_ids:
        rows = await session.execute(select(User.id, User.email).where(User.id.in_(actor_ids)))
        emails = {row[0]: row[1] for row in rows}

    return entries, emails, total
