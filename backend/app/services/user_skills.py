from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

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
from app.skills.registry import Skill, load_skills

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
        executors=list(skill.executors or []),
        resources=dict(skill.resources or {}),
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
        executors=payload.executors,
        resources=payload.resources,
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
    resources: dict[str, str] | None = None,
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
        resources=resources,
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


# S4 (skills-platform plan, Part J): catalog skills that carry user/community
# code. When a bound user skill marks one of these as device-only, the tool loop
# forwards execution to an online device's ``skill.run`` sandbox instead of the
# server (Platform-unsafe arbitrary code never runs on the server).
_DEVICE_CODE_SKILL_KEYS = frozenset({"run_python", "write_file", "read_file"})


def is_device_code_skill(skill: Skill, user_skill_executors: list[str] | None) -> bool:
    """True when a bound user skill asks the device to run a code-carrying skill.

    Forwards user/community code to the device's ``skill.run`` sandbox only when
    the user skill marks itself device-only (``executors`` contains ``device``
    and not ``server``) AND the catalog skill is a code-carrying one
    (``run_python``/``write_file``/``read_file``). Without such a code marker we
    default to False so unmarked user skills and Platform server skills are never
    routed to a device.
    """
    if not user_skill_executors:
        return False
    if skill.key not in _DEVICE_CODE_SKILL_KEYS:
        return False
    return "device" in user_skill_executors and "server" not in user_skill_executors


async def user_skill_runs_on_device(
    session: AsyncSession, user_id: uuid.UUID, agent_key: str | None, skill: Skill
) -> bool:
    """Whether this chat's bound user skills mark ``skill`` for device execution.

    Resolves the bound user skills' executors alongside ``user_skill_allowlist``
    (S4): any enabled user skill targeting the chat's agent that declares
    ``skill`` as a device-only code skill wins. No bound user skill marks it
    device-only -> False (safer: do not route).
    """
    if not agent_key:
        return False
    for row in await list_user_skills_for_agent(session, user_id, agent_key):
        if is_device_code_skill(skill, row.executors):
            return True
    return False


# --- sync (S3): summary / diff for device and frontend clients ----------------
# Rows are always read WITHOUT ``instruction_body`` (the server keeps the user's
# markdown body internal; it is never part of a diff/summary payload).


async def list_user_skills_summary(session: AsyncSession, user_id: uuid.UUID) -> list[dict]:
    """Lightweight key/updated_at digest of the user's skills, ordered by key.

    The device uses this as its baseline to prune locally-cached keys that are
    no longer present server-side (deleted rows leave no tombstone, so removal
    cannot be derived from a ``since``-delta alone).
    """
    rows = (
        await session.scalars(
            select(UserSkill)
            .where(UserSkill.user_id == uuid.UUID(str(user_id)))
            .order_by(UserSkill.key)
        )
    ).all()
    return [{"key": sk.key, "updated_at": sk.updated_at.isoformat()} for sk in rows]


def _utc_naive(value: datetime) -> datetime:
    """Normalize to a UTC-naive datetime for robust comparisons.

    SQLite returns timezone-aware columns back as naive (already UTC) values
    while PostgreSQL returns them aware; normalizing both sides keeps the
    ``since`` comparison correct regardless of the backend.
    """
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def _parse_diff_since(since: str | None) -> datetime | None:
    """UTC-naive boundary for ``build_skill_diff``; unparseable input → full dump."""
    if not since:
        return None
    try:
        value = datetime.fromisoformat(since.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _utc_naive(value)


def _skill_diff_item(skill: UserSkill) -> dict:
    return {
        "key": skill.key,
        "name": skill.name,
        "description": skill.description,
        "role_key": skill.role_key,
        "user_role_key": skill.user_role_key,
        "tool_allowlist": list(skill.tool_allowlist or []),
        "enabled": skill.enabled,
        "updated_at": skill.updated_at.isoformat(),
    }


async def build_skill_diff(session: AsyncSession, user_id: uuid.UUID, since: str | None) -> dict:
    """Return the user's skills changed since ``since`` as an added/updated diff.

    ``since`` may be absent/empty (full dump → everything lands in ``added``) or
    an ISO8601-UTC string; an unparseable value is treated as a full dump.

    ``removed`` is intentionally left empty: the server is the source of truth
    and ``user_skills`` has no tombstone, so a deletion cannot be derived from a
    row timestamp delta. The device instead keeps its own cache and prunes keys
    that are absent from the ``summary`` (or from a full ``since=None`` refresh),
    which is what makes removal reliably computable from the device side.
    """
    since_dt = _parse_diff_since(since)
    rows = (
        await session.scalars(select(UserSkill).where(UserSkill.user_id == uuid.UUID(str(user_id))))
    ).all()
    added: list[dict] = []
    updated: list[dict] = []
    for skill in rows:
        if since_dt is None or _utc_naive(skill.created_at) > since_dt:
            added.append(_skill_diff_item(skill))
        elif _utc_naive(skill.updated_at) > since_dt:
            updated.append(_skill_diff_item(skill))
    return {
        "added": added,
        "updated": updated,
        "removed": [],
        "server_time": datetime.now(UTC).isoformat(),
    }
