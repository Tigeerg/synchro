"""Unified tool permission policy: allow / ask / deny (Stage 4).

One server-side evaluator decides what happens before a tool runs, so the model
can never widen its own rights (``confirm: true`` is not consent). Precedence:
an explicit project permission for the tool/resource wins; otherwise the catalog
`danger` plus the owner's global auto-approve decide. Deny always wins.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.project_permission import ProjectToolPermission
from app.models.user import User
from app.services.errors import ValidationError

# Tools whose resource is a folder/path; a permission pattern is a path prefix.
_RESOURCE_KEYS = ("folder", "path", "target_folder", "project_folder")


@dataclass(frozen=True)
class PermissionDecision:
    decision: str  # allow | ask | deny
    source: str  # project | catalog | auto_approve | critical


def resource_for(arguments: dict) -> str:
    """The resource a permission pattern applies to (folder/prefix or "")."""
    for key in _RESOURCE_KEYS:
        value = arguments.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().strip("/")
    return ""


def _matches(pattern: str, resource: str) -> bool:
    if pattern == "":
        return True
    return resource == pattern or resource.startswith(pattern + "/")


async def project_decision(
    session: AsyncSession, project_id: uuid.UUID, skill_key: str, resource: str
) -> ProjectToolPermission | None:
    rows = list(
        await session.scalars(
            select(ProjectToolPermission).where(
                ProjectToolPermission.project_id == project_id,
                ProjectToolPermission.skill_key == skill_key,
                ProjectToolPermission.revoked_at.is_(None),
            )
        )
    )
    matches = [row for row in rows if _matches(row.resource_pattern, resource)]
    if not matches:
        return None
    # Most specific (longest) pattern wins.
    matches.sort(key=lambda row: len(row.resource_pattern), reverse=True)
    return matches[0]


async def evaluate(
    session: AsyncSession,
    conversation,
    skill,
    arguments: dict,
    settings: Settings | None,
) -> PermissionDecision:
    resource = resource_for(arguments)
    # Dangerous tools stay denied even if a project rule says `allow`: a single
    # project cannot widen the platform's hard limit.
    if skill.danger == "critical":
        return PermissionDecision("deny", "critical")
    project_id = conversation.project_id
    if project_id is not None:
        row = await project_decision(session, project_id, skill.key, resource)
        if row is not None:
            return PermissionDecision(row.decision, "project")

    auto_approved = bool(settings is not None and skill.key in (settings.auto_approve_skills or []))
    if auto_approved:
        return PermissionDecision("allow", "auto_approve")
    if skill.danger == "confirm":
        return PermissionDecision("ask", "catalog")
    return PermissionDecision("allow", "catalog")


async def list_permissions(
    session: AsyncSession, project_id: uuid.UUID, *, include_revoked: bool = False
) -> list[ProjectToolPermission]:
    stmt = select(ProjectToolPermission).where(ProjectToolPermission.project_id == project_id)
    if not include_revoked:
        stmt = stmt.where(ProjectToolPermission.revoked_at.is_(None))
    stmt = stmt.order_by(ProjectToolPermission.skill_key, ProjectToolPermission.resource_pattern)
    return list(await session.scalars(stmt))


async def set_permission(
    session: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    *,
    skill_key: str,
    resource_pattern: str,
    decision: str,
) -> ProjectToolPermission:
    if decision not in ("allow", "ask", "deny"):
        raise ValidationError("decision must be allow, ask or deny")
    pattern = (resource_pattern or "").strip().strip("/")
    row = await session.scalar(
        select(ProjectToolPermission).where(
            ProjectToolPermission.project_id == project_id,
            ProjectToolPermission.skill_key == skill_key,
            ProjectToolPermission.resource_pattern == pattern,
        )
    )
    if row is None:
        row = ProjectToolPermission(
            project_id=project_id,
            user_id=user.id,
            skill_key=skill_key,
            resource_pattern=pattern,
            decision=decision,
        )
        session.add(row)
    else:
        row.decision = decision
        row.revoked_at = None
    await session.commit()
    await session.refresh(row)
    return row


async def revoke_permission(
    session: AsyncSession,
    project_id: uuid.UUID,
    *,
    skill_key: str,
    resource_pattern: str = "",
) -> bool:
    pattern = (resource_pattern or "").strip().strip("/")
    row = await session.scalar(
        select(ProjectToolPermission).where(
            ProjectToolPermission.project_id == project_id,
            ProjectToolPermission.skill_key == skill_key,
            ProjectToolPermission.resource_pattern == pattern,
            ProjectToolPermission.revoked_at.is_(None),
        )
    )
    if row is None:
        return False
    row.revoked_at = datetime.now(UTC)
    await session.commit()
    return True
