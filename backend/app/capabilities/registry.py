from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

CATALOG_PATH = Path(__file__).with_name("catalog.yaml")
_EXECUTORS = frozenset({"server", "cloud", "device"})


@dataclass(frozen=True, slots=True)
class Capability:
    id: str
    name: str
    description: str
    executors: tuple[str, ...]


def _read(entries: object) -> tuple[Capability, ...]:
    if not isinstance(entries, list):
        raise RuntimeError("capability catalog must be a list")
    items: list[Capability] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise RuntimeError(f"capability catalog entry {index} must be a mapping")
        cap_id = entry.get("id")
        if not isinstance(cap_id, str) or not cap_id.strip():
            raise RuntimeError(f"capability catalog entry {index} needs a non-empty id")
        if cap_id in seen:
            raise RuntimeError(f"duplicate capability id '{cap_id}'")
        seen.add(cap_id)
        executors = entry.get("executors")
        if not isinstance(executors, list) or not executors:
            raise RuntimeError(f"capability '{cap_id}' needs a non-empty executors list")
        for executor in executors:
            if executor not in _EXECUTORS:
                raise RuntimeError(f"capability '{cap_id}' has unknown executor '{executor}'")
        items.append(
            Capability(
                id=cap_id,
                name=str(entry.get("name") or cap_id),
                description=str(entry.get("description") or ""),
                executors=tuple(dict.fromkeys(executors)),
            )
        )
    return tuple(items)


@lru_cache
def load_capabilities() -> tuple[Capability, ...]:
    raw: Any = yaml.safe_load(CATALOG_PATH.read_text(encoding="utf-8"))
    return _read(raw)


def get_capability(cap_id: str) -> Capability | None:
    return next((cap for cap in load_capabilities() if cap.id == cap_id), None)


def known_capability_ids() -> frozenset[str]:
    return frozenset(cap.id for cap in load_capabilities())
