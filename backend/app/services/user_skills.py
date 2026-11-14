from __future__ import annotations

import re
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.loader import get_agent
from app.models.user import User
from app.models.user_preset import UserRole
from app.models.user_skill import UserSkill
from app.schemas.user_skills import (
    MAX_USER_SKILLS_PER_USER,
    UserSkillCreate,
    UserSkillRead,
    UserSkillUpdate,
)
from app.services.errors import ConflictError, NotFoundError, ValidationError
from app.services.skill_md import SkillImportError, fetch_skill_md, parse_skill_md
from app.skills.registry import load_skills

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(name: str) -> str:
    slug = _SLUG_RE.sub("_", name.lower()).strip("_")
    return slug[:64] or "skill"


def user_skill_to_read(skill: UserSkill) -> UserSkillRead:
    return UserSkillRead(
        id=skill.id,
        key=skill.key,
        name=skill.name,
        description=skill.description,
        role_key=skill.role_key,
        user_role_key=skill.user_role_key,
        tool_allowlist=list(skill.tool_allowlist or []),
        enabled=skill.enabled,
        created_at=skill.created_at,
        updated_at=skill.updated_at,
    )


def _validate_allowlist(keys: list[str]) -> list[str]:
    known = {skill.key for skill in load_skills()}
    unknown = [key for key in keys if key not in known]
    if unknown:
        raise ValidationError(f"unknown tool key(s) in allowlist: {', '.join(unknown)}")
    return keys


def _validate_targets(role_key: str | None, user_role_key: str | None) -> None:
    if role_key is not None and user_role_key is not None:
        raise ValidationError("only one of role_key or user_role_key may be set")
    if role_key is not None and get_agent(role_key) is None:
        raise ValidationError(f"unknown role key: {role_key}")


async def _validate_user_role_target(
    session: AsyncSession, user_id: uuid.UUID, user_role_key: str | None
) -> None:
    if user_role_key is None:
        return
    owned = await session.scalar(
        select(UserRole.id).where(UserRole.user_id == user_id, UserRole.key == user_role_key)
    )
    if owned is None:
        raise ValidationError(f"user role is not available: {user_role_key}")


async def _next_available_key(session: AsyncSession, user_id: uuid.UUID, base: str) -> str:
    """Return ``base`` or a ``base_user:<n>`` suffix on collision (unique per user)."""
    taken = set(await session.scalars(select(UserSkill.key).where(UserSkill.user_id == user_id)))
    if base not in taken:
        return base
    counter = 1
    while True:
        candidate = f"{base}_user:{counter}"
        if candidate not in taken:
            return candidate
        counter += 1


def _apply_import_overrides(parsed: dict[str, str], explicit_name: str | None) -> dict[str, str]:
    if explicit_name:
        parsed["name"] = explicit_name.strip()
    return parsed


async def _owned_count(session: AsyncSession, user_id: uuid.UUID) -> int:
    return (
        await session.scalar(select(func.count(UserSkill.id)).where(UserSkill.user_id == user_id))
        or 0
    )


# --- CRUD --------------------------------------------------------------------


async def list_user_skills(session: AsyncSession, user: User) -> list[UserSkillRead]:
    skills = (
        await session.scalars(
            select(UserSkill)
            .where(UserSkill.user_id == user.id)
            .order_by(UserSkill.updated_at.desc(), UserSkill.created_at.desc())
        )
    ).all()
    return [user_skill_to_read(skill) for skill in skills]


async def get_owned_user_skill(session: AsyncSession, user: User, skill_id: uuid.UUID) -> UserSkill:
    skill = await session.scalar(
        select(UserSkill).where(UserSkill.id == skill_id, UserSkill.user_id == user.id)
    )
    if skill is None:
        raise NotFoundError("user skill not found")
    return skill


async def get_user_skill(session: AsyncSession, user: User, skill_id: uuid.UUID) -> UserSkillRead:
    skill = await get_owned_user_skill(session, user, skill_id)
    return user_skill_to_read(skill)


async def create_user_skill(
    session: AsyncSession, user: User, payload: UserSkillCreate
) -> UserSkillRead:
    count = await _owned_count(session, user.id)
    if count >= MAX_USER_SKILLS_PER_USER:
        raise ConflictError(f"user skill limit reached ({MAX_USER_SKILLS_PER_USER})")

    validated_allowlist = _validate_allowlist(list(payload.tool_allowlist))
    _validate_targets(payload.role_key, payload.user_role_key)
    await _validate_user_role_target(session, user.id, payload.user_role_key)

    key = payload.key if payload.key is not None else _slugify(payload.name)
    key = await _next_available_key(session, user.id, key)

    skill = UserSkill(
        user_id=user.id,
        key=key,
        name=payload.name,
        description=payload.description,
        instruction_body=payload.instruction_body,
        role_key=payload.role_key,
        user_role_key=payload.user_role_key,
        tool_allowlist=validated_allowlist or None,
        enabled=payload.enabled,
    )
    session.add(skill)
    await session.commit()
    await session.refresh(skill)
    return user_skill_to_read(skill)


async def update_user_skill(
    session: AsyncSession, user: User, skill_id: uuid.UUID, payload: UserSkillUpdate
) -> UserSkillRead:
    skill = await get_owned_user_skill(session, user, skill_id)
    data = payload.model_dump(exclude_unset=True)

    if "tool_allowlist" in data:
        allowlist = data["tool_allowlist"]
        if allowlist is None:
            data["tool_allowlist"] = None
        else:
            data["tool_allowlist"] = _validate_allowlist(list(allowlist)) or None
    if "role_key" in data or "user_role_key" in data:
        _validate_targets(data.get("role_key"), data.get("user_role_key"))
    await _validate_user_role_target(
        session, user.id, data.get("user_role_key", skill.user_role_key)
    )

    for field, value in data.items():
        setattr(skill, field, value)
    await session.commit()
    await session.refresh(skill)
    return user_skill_to_read(skill)


async def delete_user_skill(session: AsyncSession, user: User, skill_id: uuid.UUID) -> None:
    skill = await get_owned_user_skill(session, user, skill_id)
    await session.delete(skill)
    await session.commit()


# --- import ------------------------------------------------------------------


async def import_skill_md(
    session: AsyncSession,
    user: User,
    *,
    source: str,
    text: str | None = None,
    github_url: str | None = None,
    name: str | None = None,
) -> UserSkillRead:
    """Create a user skill from raw ``SKILL.md`` text or a fetched GitHub file."""
    count = await _owned_count(session, user.id)
    if count >= MAX_USER_SKILLS_PER_USER:
        raise ConflictError(f"user skill limit reached ({MAX_USER_SKILLS_PER_USER})")

    if source == "text":
        if not text or not text.strip():
            raise ValidationError("text is required for the text source")
        payload_text = text
    elif source == "github_url":
        if not github_url:
            raise ValidationError("github_url is required for the github_url source")
        try:
            payload_text = await fetch_skill_md(github_url)
        except SkillImportError as exc:
            raise ValidationError(str(exc)) from exc
    else:
        raise ValidationError("source must be 'text' or 'github_url'")

    try:
        parsed = parse_skill_md(payload_text)
    except SkillImportError as exc:
        raise ValidationError(str(exc)) from exc
    parsed = _apply_import_overrides(parsed, name)

    derived_key = await _next_available_key(session, user.id, _slugify(parsed["name"]))

    skill = UserSkill(
        user_id=user.id,
        key=derived_key,
        name=parsed["name"],
        description=parsed["description"] or None,
        instruction_body=parsed["instruction_body"],
        tool_allowlist=None,
        enabled=True,
    )
    session.add(skill)
    await session.commit()
    await session.refresh(skill)
    return user_skill_to_read(skill)


# --- server-side helpers (used by the chat tool loop, S2) --------------------


async def list_user_skills_for_agent(
    session: AsyncSession, user_id: uuid.UUID, agent_key: str | None
) -> list[UserSkill]:
    """The enabled user skills bound to this chat's agent (by catalog or user role)."""
    if not agent_key:
        return []
    rows = (
        await session.scalars(
            select(UserSkill).where(
                UserSkill.user_id == user_id,
                UserSkill.enabled.is_(True),
                or_(
                    UserSkill.role_key == agent_key,
                    UserSkill.user_role_key == agent_key,
                ),
            )
        )
    ).all()
    return list(rows)


async def user_skill_allowlist(
    session: AsyncSession, user_id: uuid.UUID, agent_key: str | None
) -> set[str]:
    """Union of non-empty tool allowlists across the bound user skills.

    Empty when nothing binds (no restriction); a non-empty result means a real
    user-skill allowlist is active for this chat's agent.
    """
    rows = await list_user_skills_for_agent(session, user_id, agent_key)
    result: set[str] = set()
    for row in rows:
        if row.tool_allowlist:
            result.update(row.tool_allowlist)
    return result
