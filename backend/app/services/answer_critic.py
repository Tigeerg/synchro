"""Second-pass answer critic (stage 10b).

One independent review call checks a finished assistant answer for factual
errors, contradictions, unsupported claims, calculation/code mistakes and
incompleteness. The critic returns strict JSON and may propose a revised answer;
the caller applies it fail-open and accounts for the extra usage.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.core.config import Settings
from app.services.ai.base import ChatProvider, ProviderMessage

CRITIC_SYSTEM_PROMPT = (
    "Ты — независимый рецензент ответа ассистента. Проверь фактические ошибки, "
    "противоречия, необоснованные утверждения, ошибки в расчётах и коде, а также "
    "неполноту ответа относительно вопроса пользователя. Не придирайся к стилю и не "
    "переписывай ответ ради переписывания.\n"
    "Верни строго один JSON-объект следующего вида:\n"
    '{"verdict": "ok" | "issues", "issues": ["..."], "revised_answer": "..."}\n'
    'Правила: если существенных проблем нет — verdict="ok", issues=[], '
    'revised_answer="". Если есть проблемы — verdict="issues" и перечисли их в issues. '
    "revised_answer заполняй только при issues и только когда нужны реальные исправления: "
    "сохрани язык, структуру и факты исходного ответа, не добавляй новых фактов; в "
    "сомнительных местах лучше оставь замечание, чем выдумывай."
)


@dataclass(frozen=True)
class CriticOutcome:
    """Parsed critic verdict with an optional proposed replacement."""

    verdict: str
    issues: tuple[str, ...]
    revised_text: str | None
    # Original answer used only for replaces comparison; excluded from equality/repr.
    source_text: str = field(default="", compare=False, repr=False)

    @property
    def replaces(self) -> bool:
        if self.verdict != "issues":
            return False
        revised = (self.revised_text or "").strip()
        if not revised:
            return False
        return revised != self.source_text.strip()


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    """Extract the first parseable JSON object, tolerating fences/prose around it."""
    text = raw or ""
    # Prefer fenced blocks when present, but the brace scanner also handles
    # surrounding prose and code fences.
    for match in re.finditer(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE):
        candidate = match.group(1)
        try:
            parsed = json.loads(candidate)
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(parsed, dict):
            return parsed
    for start, char in enumerate(text):
        if char != "{":
            continue
        depth = 0
        in_string = False
        escaped = False
        for index in range(start, len(text)):
            current = text[index]
            if in_string:
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    in_string = False
                continue
            if current == '"':
                in_string = True
            elif current == "{":
                depth += 1
            elif current == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(text[start : index + 1])
                    except (TypeError, json.JSONDecodeError):
                        break
                    if isinstance(parsed, dict):
                        return parsed
                    break
    return None


def parse_critic_response(
    raw: str,
    original_answer: str | None = None,
) -> CriticOutcome | None:
    """Parse the critic's JSON response; garbage or wrong types -> ``None``."""
    data = _extract_json_object(raw)
    if data is None:
        return None
    verdict = data.get("verdict")
    if verdict not in ("ok", "issues"):
        return None
    raw_issues = data.get("issues", [])
    if raw_issues is None:
        raw_issues = []
    if not isinstance(raw_issues, list) or not all(isinstance(item, str) for item in raw_issues):
        return None
    issues = tuple(raw_issues)
    raw_revised = data.get("revised_answer")
    if raw_revised is None:
        raw_revised = ""
    if not isinstance(raw_revised, str):
        return None
    if verdict == "ok":
        return CriticOutcome(
            verdict="ok",
            issues=issues,
            revised_text=None,
            source_text=original_answer or "",
        )
    revised = raw_revised.strip()
    if not revised:
        return CriticOutcome(
            verdict="issues",
            issues=issues,
            revised_text=None,
            source_text=original_answer or "",
        )
    if original_answer is not None and revised == original_answer.strip():
        return CriticOutcome(
            verdict="issues",
            issues=issues,
            revised_text=None,
            source_text=original_answer,
        )
    return CriticOutcome(
        verdict="issues",
        issues=issues,
        revised_text=revised,
        source_text=original_answer or "",
    )


async def critique_answer(
    provider: ChatProvider,
    settings: Settings | None,
    model: str,
    question: str,
    answer: str,
) -> tuple[CriticOutcome | None, int, int, float]:
    """Run one critic completion call and return its parsed outcome and usage."""
    result = await provider.complete(
        [
            ProviderMessage(role="system", content=CRITIC_SYSTEM_PROMPT),
            ProviderMessage(
                role="user",
                content=(
                    "Вопрос пользователя:\n" + question + "\n\nОтвет для проверки:\n" + answer
                ),
            ),
        ],
        model,
    )
    return (
        parse_critic_response(result.text, answer),
        result.input_tokens,
        result.output_tokens,
        result.cost_rub,
    )
