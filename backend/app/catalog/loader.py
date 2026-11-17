from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

PRESETS_PATH = Path(__file__).with_name("presets.yaml")
AGENTS_PATH = Path(__file__).with_name("agents.yaml")

_KEY_PATTERN = re.compile(r"^[a-z0-9_]{1,64}$")
_MODEL_TIERS = frozenset({"reasoning", "code", "fast", "analysis"})


@dataclass(frozen=True, slots=True)
class AgentProfile:
    key: str
    name: str
    description: str
    system_prompt: str
    model_tier: str
    skills: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Preset:
    key: str
    name: str
    description: str
    instructions: str
    default_agent_keys: tuple[str, ...]
    # Example tasks shown on the "preset roles" catalog page (Idea 2.1). Public.
    sample_tasks: tuple[str, ...] = ()


def _read_yaml(path: Path) -> list[dict[str, Any]]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RuntimeError(f"cannot read catalog {path.name}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise RuntimeError(f"invalid YAML in {path.name}: {exc}") from exc

    if not isinstance(raw, list):
        raise RuntimeError(f"catalog {path.name} must contain a list of entries")
    entries: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise RuntimeError(f"catalog {path.name} entry {index} must be a mapping")
        entries.append(item)
    return entries


def _require_text(item: dict[str, Any], field: str, *, context: str) -> str:
    value = item.get(field)
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"{context} field '{field}' must be a non-empty string")
    return value.strip()


def _require_key(item: dict[str, Any], *, context: str) -> str:
    key = _require_text(item, "key", context=context)
    if not _KEY_PATTERN.match(key):
        raise RuntimeError(
            f"{context} key '{key}' must use latin letters, digits and underscores (max 64)"
        )
    return key


def _parse_agents(entries: list[dict[str, Any]]) -> tuple[AgentProfile, ...]:
    agents: list[AgentProfile] = []
    seen: set[str] = set()
    for item in entries:
        key = _require_key(item, context="agent")
        if key in seen:
            raise RuntimeError(f"duplicate agent key '{key}'")
        seen.add(key)

        name = _require_text(item, "name", context=f"agent '{key}'")
        description = _require_text(item, "description", context=f"agent '{key}'")
        system_prompt = _require_text(item, "system_prompt", context=f"agent '{key}'")
        model_tier = _require_text(item, "model_tier", context=f"agent '{key}'")
        if model_tier not in _MODEL_TIERS:
            raise RuntimeError(
                f"agent '{key}' has unknown model_tier '{model_tier}'; "
                f"expected one of {', '.join(sorted(_MODEL_TIERS))}"
            )

        skills = item.get("skills")
        if not isinstance(skills, list) or not all(isinstance(skill, str) for skill in skills):
            raise RuntimeError(f"agent '{key}' field 'skills' must be a list of strings")

        agents.append(
            AgentProfile(
                key=key,
                name=name,
                description=description,
                system_prompt=system_prompt,
                model_tier=model_tier,
                skills=tuple(skills),
            )
        )
    return tuple(agents)


def _parse_presets(entries: list[dict[str, Any]], known_agents: set[str]) -> tuple[Preset, ...]:
    presets: list[Preset] = []
    seen: set[str] = set()
    for item in entries:
        key = _require_key(item, context="preset")
        if key in seen:
            raise RuntimeError(f"duplicate preset key '{key}'")
        seen.add(key)

        name = _require_text(item, "name", context=f"preset '{key}'")
        description = _require_text(item, "description", context=f"preset '{key}'")
        instructions = _require_text(item, "instructions", context=f"preset '{key}'")

        raw_defaults = item.get("default_agent_keys")
        if not isinstance(raw_defaults, list) or not raw_defaults:
            raise RuntimeError(
                f"preset '{key}' field 'default_agent_keys' must be a non-empty list"
            )
        if not all(isinstance(agent_key, str) for agent_key in raw_defaults):
            raise RuntimeError(f"preset '{key}' field 'default_agent_keys' must contain strings")
        if len(set(raw_defaults)) != len(raw_defaults):
            raise RuntimeError(f"preset '{key}' has duplicate default agent keys")

        unknown = [agent_key for agent_key in raw_defaults if agent_key not in known_agents]
        if unknown:
            raise RuntimeError(f"preset '{key}' references unknown agent(s): {', '.join(unknown)}")

        raw_tasks = item.get("sample_tasks", [])
        if not isinstance(raw_tasks, list) or not all(
            isinstance(task, str) and task.strip() for task in raw_tasks
        ):
            raise RuntimeError(f"preset '{key}' field 'sample_tasks' must be a list of strings")

        presets.append(
            Preset(
                key=key,
                name=name,
                description=description,
                instructions=instructions,
                default_agent_keys=tuple(raw_defaults),
                sample_tasks=tuple(task.strip() for task in raw_tasks),
            )
        )
    return tuple(presets)


@lru_cache
def load_agents() -> tuple[AgentProfile, ...]:
    return _parse_agents(_read_yaml(AGENTS_PATH))


@lru_cache
def load_presets() -> tuple[Preset, ...]:
    known_agents = {agent.key for agent in load_agents()}
    return _parse_presets(_read_yaml(PRESETS_PATH), known_agents)


def get_preset(key: str) -> Preset | None:
    return next((preset for preset in load_presets() if preset.key == key), None)


def get_agent(key: str) -> AgentProfile | None:
    return next((agent for agent in load_agents() if agent.key == key), None)


def get_preset_agents(preset: Preset) -> list[AgentProfile]:
    agents = {agent.key: agent for agent in load_agents()}
    missing = [key for key in preset.default_agent_keys if key not in agents]
    if missing:
        raise RuntimeError(
            f"preset '{preset.key}' references unknown agent(s): {', '.join(missing)}"
        )
    return [agents[key] for key in preset.default_agent_keys]


def build_system_prompt(preset: Preset, agent: AgentProfile) -> str:
    return (
        f"{preset.instructions}\n\n{agent.system_prompt}\n\n"
        "Отвечай на языке, на котором пишет пользователь (русский или английский), "
        "даже если инструкции выше написаны по-русски.\n\n"
        "Формат результата: небольшие таблицы и списки показывай ПРЯМО В ОТВЕТЕ "
        "Markdown-таблицей (GFM), а не файлом. Файл (doc_generate и т.п.) создавай только "
        "если пользователь явно просит файл/скачать/документ или данных много "
        "(несколько листов/страниц). Графики по числовым данным — через create_chart.\n\n"
        "Вложения (файлы и изображения) показываются НИЖЕ текста ответа — не пиши «выше». "
        "Не утверждай, что файл прикреплён, если инструмент не вернул вложение. Если нужные "
        "данные или файл уже есть в предыдущих ходах этого чата, переиспользуй их и не "
        "повторяй поиск без необходимости."
    )
