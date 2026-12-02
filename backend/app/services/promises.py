"""Promise detector (Step 4.5, Э4) — rule-based, no LLM, no network.

It scans a piece of text (a chat message, an email excerpt, a note) for
first-person commitments like «позвоню в среду», «пришлю отчёт завтра»,
«оплачу до пятницы» and turns them into suggested tasks/events with a date when
one can be inferred. The assistant uses this to *offer* creating a task/event
(the actual creation still needs the user's confirmation in the UI).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

# Verbs that signal a commitment someone makes ("I will …" / "we'll …").
_PROMISE_RE = re.compile(
    r"\b(созвон|перезвон|позвон|встрет|пришл|отправл|перешл|скин|вышл|"
    r"оплат|заплач|оплачу|сдела|подготов|напиш|провер|собер|забронир|"
    r"напомн|договор|оформ|подпиш)\w*",
    re.IGNORECASE,
)

# Meeting verbs turn a commitment into a calendar event rather than a task.
_EVENT_RE = re.compile(r"\b(созвон|перезвон|позвон|встрет|договор\w* о встрече)\w*", re.IGNORECASE)

_WEEKDAYS = {
    "понедельник": 0,
    "понедельника": 0,
    "вторник": 1,
    "вторника": 1,
    "среду": 2,
    "среда": 2,
    "среды": 2,
    "четверг": 3,
    "четверга": 3,
    "пятницу": 4,
    "пятница": 4,
    "пятницы": 4,
    "субботу": 5,
    "суббота": 5,
    "субботы": 5,
    "воскресенье": 6,
    "воскресенья": 6,
}

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")


@dataclass(frozen=True)
class PromiseHit:
    text: str
    kind: str  # "event" | "task"
    due_at: str | None  # ISO date (YYYY-MM-DD), if inferable
    due_hint: str | None  # the raw time phrase we matched


def _next_weekday(now: datetime, weekday: int) -> datetime:
    delta = (weekday - now.weekday()) % 7
    if delta == 0:
        delta = 7  # "в среду" said on Wednesday means next Wednesday
    return (now + timedelta(days=delta)).replace(hour=9, minute=0, second=0, microsecond=0)


def _infer_date(text: str, now: datetime) -> tuple[datetime | None, str | None]:
    lowered = text.lower()

    match = re.search(r"через\s+(\d{1,2})\s+(?:день|дня|дней)", lowered)
    if match:
        days = int(match.group(1))
        return (now + timedelta(days=days)).replace(
            hour=9, minute=0, second=0, microsecond=0
        ), match.group(0)

    for word, offset in (("послезавтра", 2), ("завтра", 1), ("сегодня", 0)):
        if re.search(rf"\b{word}\b", lowered):
            return (now + timedelta(days=offset)).replace(
                hour=9, minute=0, second=0, microsecond=0
            ), word

    if re.search(r"\bна следующей неделе\b", lowered):
        return (now + timedelta(days=7)).replace(
            hour=9, minute=0, second=0, microsecond=0
        ), "на следующей неделе"

    for name, weekday in _WEEKDAYS.items():
        if re.search(rf"\b(?:в|во|до|к)\s+{name}\b", lowered):
            return _next_weekday(now, weekday), name

    return None, None


def extract_promises(text: str, now: datetime | None = None) -> list[PromiseHit]:
    """Return up to 10 commitments found in ``text`` (with an inferred date)."""
    if not text or not text.strip():
        return []
    moment = now or datetime.now(UTC)
    hits: list[PromiseHit] = []
    seen: set[str] = set()
    for raw in _SENTENCE_SPLIT.split(text.strip()):
        sentence = raw.strip()
        if not sentence:
            continue
        if not _PROMISE_RE.search(sentence):
            continue
        due, hint = _infer_date(sentence, moment)
        if due is None:
            # A commitment without any timing is too vague to schedule.
            continue
        key = sentence.lower()
        if key in seen:
            continue
        seen.add(key)
        kind = "event" if _EVENT_RE.search(sentence) else "task"
        hits.append(
            PromiseHit(
                text=sentence[:500],
                kind=kind,
                due_at=due.date().isoformat(),
                due_hint=hint,
            )
        )
        if len(hits) >= 10:
            break
    return hits
