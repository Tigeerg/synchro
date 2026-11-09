from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.catalog.loader import get_agent

SKILLS_PATH = Path(__file__).with_name("catalog.yaml")

_KEY_PATTERN = re.compile(r"^[a-z0-9_]{1,64}$")
_DANGER_LEVELS = frozenset({"safe", "confirm", "critical"})
_SKILL_TIERS = frozenset({"base", "pro"})


@dataclass(frozen=True, slots=True)
class Skill:
    key: str
    name: str
    description: str
    danger: str
    input_schema: dict[str, Any]
    # "base" is always available; "pro" is gated by the product edition.
    tier: str = "base"


def _read_yaml(path: Path) -> list[dict[str, Any]]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RuntimeError(f"cannot read skills catalog {path.name}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise RuntimeError(f"invalid YAML in {path.name}: {exc}") from exc

    if not isinstance(raw, list):
        raise RuntimeError(f"skills catalog {path.name} must contain a list of entries")
    entries: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise RuntimeError(f"skills catalog {path.name} entry {index} must be a mapping")
        entries.append(item)
    return entries


def _require_text(item: dict[str, Any], field: str, *, context: str) -> str:
    value = item.get(field)
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"{context} field '{field}' must be a non-empty string")
    return value.strip()


def _parse_skills(entries: list[dict[str, Any]]) -> tuple[Skill, ...]:
    skills: list[Skill] = []
    seen: set[str] = set()
    for item in entries:
        key = _require_text(item, "key", context="skill")
        if not _KEY_PATTERN.match(key):
            raise RuntimeError(
                f"skill key '{key}' must use latin letters, digits and underscores (max 64)"
            )
        if key in seen:
            raise RuntimeError(f"duplicate skill key '{key}'")
        seen.add(key)

        danger = _require_text(item, "danger", context=f"skill '{key}'")
        if danger not in _DANGER_LEVELS:
            raise RuntimeError(
                f"skill '{key}' has unknown danger '{danger}'; "
                f"expected one of {', '.join(sorted(_DANGER_LEVELS))}"
            )

        schema = item.get("input_schema")
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise RuntimeError(f"skill '{key}' field 'input_schema' must be a JSON Schema object")

        tier = str(item.get("tier") or "base").strip()
        if tier not in _SKILL_TIERS:
            raise RuntimeError(
                f"skill '{key}' has unknown tier '{tier}'; "
                f"expected one of {', '.join(sorted(_SKILL_TIERS))}"
            )

        skills.append(
            Skill(
                key=key,
                name=_require_text(item, "name", context=f"skill '{key}'"),
                description=_require_text(item, "description", context=f"skill '{key}'"),
                danger=danger,
                input_schema=schema,
                tier=tier,
            )
        )
    return tuple(skills)


def filter_skills_by_tier(
    skills: tuple[Skill, ...] | list[Skill], allowed_tiers: frozenset[str]
) -> tuple[Skill, ...]:
    """Keep only skills whose tier is enabled by the product edition."""
    return tuple(skill for skill in skills if skill.tier in allowed_tiers)


@lru_cache
def load_skills() -> tuple[Skill, ...]:
    return _parse_skills(_read_yaml(SKILLS_PATH))


def get_skill(key: str) -> Skill | None:
    return next((skill for skill in load_skills() if skill.key == key), None)


def skills_for_agent(agent_key: str | None) -> tuple[Skill, ...]:
    """Resolve the skills assigned to an agent role.

    Unknown agents simply get no tools (the chat keeps working). An agent that points
    at a skill missing from the catalog raises a loud error instead of silently
    dropping the capability.
    """

    if not agent_key:
        return ()
    agent = get_agent(agent_key)
    if agent is None:
        return ()

    skills = {skill.key: skill for skill in load_skills()}
    missing = [key for key in agent.skills if key not in skills]
    if missing:
        raise RuntimeError(f"agent '{agent_key}' references unknown skill(s): {', '.join(missing)}")
    return tuple(skills[key] for key in agent.skills)
