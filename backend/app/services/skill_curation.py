"""Skill pool curation (skills-platform-plan, Part B S5).

Provides the infrastructure to run a trusted, curated skill pool:
  * catalog-integrity check (every catalog skill has a handler, and vice
    versa), surfacing drift that a golden-test suite should catch;
  * a production-failure signal aggregated from the `tool_runs` journal
    (per skill_key failure rate), feeding review priorities.

None of this executes user code; it is read-only analytics + integrity.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tool_run import ToolRun

# Terminal failure statuses recorded by the tool loop / handler journal.
_FAILURE_STATUSES = frozenset({"error", "failed"})


async def check_catalog_integrity() -> list[str]:
    """Return problems linking the skill catalog to their handlers.

    A curated pool must not silently drift: every catalog skill should have a
    handler, and no handler should be orphaned from the catalog. Tests also
    assert this per-skill; this is a runtime view for the owner.
    """
    # Imported lazily: app.skills.handlers imports app.services.* which imports
    # this module (via chat) — deferring keeps the graph acyclic.
    from app.skills.handlers import HANDLERS, get_handler
    from app.skills.registry import load_skills

    problems: list[str] = []
    catalog = {skill.key: skill for skill in load_skills()}
    for key in catalog:
        if get_handler(key) is None:
            problems.append(f"skill '{key}' has no handler")
    for handler_key in HANDLERS:
        if handler_key not in catalog:
            problems.append(f"handler '{handler_key}' is missing from the skill catalog")
    return problems


async def skill_failure_rates(
    session: AsyncSession,
    *,
    since: datetime | None = None,
    owner_user_id: uuid.UUID | None = None,
) -> list[dict]:
    """Aggregate `tool_runs` into per-skill failure rates for curation.

    Returns rows ordered by error_rate descending: each has skill_key, total,
    failed, error_rate (0..1) and the most recent error string. Optionally
    filter by `since` (created_at) and/or restrict to a single owner.
    """
    where = []
    if since is not None:
        where.append(ToolRun.created_at >= since)
    if owner_user_id is not None:
        where.append(ToolRun.user_id == owner_user_id)

    # Total runs per key and failed runs per key (two grouped queries).
    total_rows = (
        await session.execute(
            select(ToolRun.skill_key, func.count(ToolRun.id).label("total_"))
            .where(*where)
            .group_by(ToolRun.skill_key)
        )
    ).all()
    failed_rows = (
        await session.execute(
            select(
                ToolRun.skill_key,
                func.count(ToolRun.id).label("failed_"),
            )
            .where(*where, ToolRun.status.in_(_FAILURE_STATUSES))
            .group_by(ToolRun.skill_key)
        )
    ).all()
    failed_by_key = {row.skill_key: int(row.failed_ or 0) for row in failed_rows}

    # Most recent non-empty error per key (first per key from a desc-ordered scan).
    errors: dict[str, str | None] = {}
    if total_rows:
        latest = (
            await session.execute(
                select(ToolRun.skill_key, ToolRun.error)
                .where(ToolRun.error.is_not(None), ToolRun.error != "", *where)
                .order_by(ToolRun.created_at.desc())
            )
        ).all()
        for skill_key, error in latest:
            if skill_key not in errors:
                errors[skill_key] = error

    result: list[dict] = []
    for row in total_rows:
        total = int(row.total_ or 0)
        failed = int(failed_by_key.get(row.skill_key, 0))
        result.append(
            {
                "skill_key": row.skill_key,
                "total": total,
                "failed": failed,
                "error_rate": round(failed / total, 4) if total else 0.0,
                "last_error": errors.get(row.skill_key),
            }
        )
    result.sort(key=lambda item: item["error_rate"], reverse=True)
    return result


def now_utc_iso() -> str:
    return datetime.now(UTC).isoformat()
