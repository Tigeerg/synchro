"""Deterministic quick-add parser for tasks (Step 4.5.2, A.3).

Supports a small, predictable subset so the user can capture fast without an LLM:
``#label``, ``!p1|p2|p3`` (or ``!high``/``!medium``/``!low``), ``@List`` and simple
dates/times (``сегодня``, ``завтра``, ``послезавтра``, ``today``/``tomorrow``,
``HH:MM``). Anything unrecognised stays in the title.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta

_TIME_RE = re.compile(r"^(?:в\s*)?(\d{1,2}):(\d{2})$", re.IGNORECASE)

_DAY_WORDS = {
    "сегодня": 0,
    "today": 0,
    "завтра": 1,
    "tomorrow": 1,
    "послезавтра": 2,
}

_PRIORITIES = {
    "p1": "high",
    "high": "high",
    "высокий": "high",
    "p2": "medium",
    "medium": "medium",
    "средний": "medium",
    "p3": "low",
    "low": "low",
    "низкий": "low",
}


@dataclass
class ParsedTask:
    title: str
    labels: list[str] = field(default_factory=list)
    priority: str = "medium"
    list_name: str | None = None
    due_at: datetime | None = None


def parse_quick_add(text: str, *, now: datetime | None = None) -> ParsedTask:
    base = (now or datetime.now(UTC)).astimezone(UTC)
    day_offset: int | None = None
    hour: int | None = None
    minute: int | None = None
    title_parts: list[str] = []
    labels: list[str] = []
    priority = "medium"
    list_name: str | None = None

    tokens = text.split()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        lowered = token.lower()
        # A standalone "в"/"at" right before HH:MM is part of the time, not the title.
        if (
            lowered in {"в", "at"}
            and index + 1 < len(tokens)
            and _TIME_RE.match(tokens[index + 1].lower())
        ):
            index += 1
            continue
        index += 1
        if token.startswith("#") and len(token) > 1:
            label = token[1:].strip().lower()
            if label and label not in labels:
                labels.append(label[:40])
            continue
        if token.startswith("!") and len(token) > 1:
            mapped = _PRIORITIES.get(token[1:].lower())
            if mapped:
                priority = mapped
                continue
        if token.startswith("@") and len(token) > 1:
            list_name = token[1:].strip()
            continue
        if lowered in _DAY_WORDS:
            day_offset = _DAY_WORDS[lowered]
            continue
        match = _TIME_RE.match(lowered)
        if match:
            hour = int(match.group(1))
            minute = int(match.group(2))
            if hour <= 23 and minute <= 59:
                continue
            hour = minute = None
        title_parts.append(token)

    due_at: datetime | None = None
    if day_offset is not None or hour is not None:
        day = (base + timedelta(days=day_offset or 0)).date()
        due_at = datetime.combine(
            day,
            time(hour if hour is not None else 9, minute if minute is not None else 0),
            tzinfo=UTC,
        )
    title = " ".join(title_parts).strip() or text.strip()
    return ParsedTask(
        title=title[:200],
        labels=labels,
        priority=priority,
        list_name=list_name,
        due_at=due_at,
    )
