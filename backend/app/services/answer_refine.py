"""Explicit per-message answer actions: check with the critic or rewrite.

Unlike the automatic post-answer critic, these run when the user clicks a
button on a finished assistant message. Both validate the proposed text
against explicit question constraints and never mutate the message silently
if the proposal violates them.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings
from app.services.ai.base import ChatProvider, ProviderMessage
from app.services.answer_constraints import check_answer_constraints
from app.services.answer_critic import critique_answer

REWRITE_SYSTEM_PROMPT = (
    "Ты — редактор ответа ассистента. Перепиши ответ на тот же вопрос иначе: "
    "яснее, логичнее и удобнее для чтения. Сохрани все факты, числа, имена, язык "
    "и явные ограничения вопроса (число слов/разделов/пунктов, формат, плейсхолдеры), "
    "не добавляй новых фактов и не меняй смысл. Не добавляй служебных пояснений о "
    "переписывании. Верни только новый текст ответа."
)
REPAIR_SYSTEM_PROMPT = (
    "Ты — корректор ответа ассистента. Исправь только нарушения ограничений "
    "пользователя, перечисленные ниже: число слов/разделов/пунктов, число блоков "
    "кода, примеры assert, плейсхолдеры, формат. Сохрани все факты, числа, ссылки, "
    "язык и смысл исходного ответа; не добавляй новых фактов и служебных пояснений. "
    "Верни только исправленный текст ответа."
)


@dataclass(frozen=True)
class RefineOutcome:
    changed: bool
    content: str
    issues: tuple[str, ...]
    input_tokens: int
    output_tokens: int
    cost_rub: float


@dataclass(frozen=True)
class RepairOutcome:
    changed: bool
    content: str
    remaining_violations: tuple[str, ...]
    input_tokens: int
    output_tokens: int
    cost_rub: float


def _validated_revision(question: str, original: str, revised: str) -> tuple[str, list[str]]:
    text = (revised or "").strip()
    if not text:
        return original, []
    if text == original.strip():
        return original, []
    violations = check_answer_constraints(question, text)
    if violations:
        return original, [
            "Переписанный ответ нарушает ограничения вопроса: " + "; ".join(violations)
        ]
    return text, []


async def refine_answer(
    provider: ChatProvider,
    settings: Settings | None,
    model: str,
    question: str,
    answer: str,
    mode: str,
) -> RefineOutcome:
    if mode == "check":
        outcome, input_tokens, output_tokens, cost_rub = await critique_answer(
            provider, settings, model, question, answer
        )
        if outcome is None:
            return RefineOutcome(
                False,
                answer,
                ("Не удалось разобрать ответ проверки.",),
                input_tokens,
                output_tokens,
                cost_rub,
            )
        issues = list(outcome.issues)
        content, extra_issues = (
            _validated_revision(question, answer, outcome.revised_text or "")
            if outcome.replaces and outcome.revised_text
            else (answer, [])
        )
        issues.extend(extra_issues)
        return RefineOutcome(
            changed=content != answer,
            content=content,
            issues=tuple(issues),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_rub=cost_rub,
        )
    if mode != "rewrite":
        raise ValueError("mode must be check or rewrite")
    result = await provider.complete(
        [
            ProviderMessage(role="system", content=REWRITE_SYSTEM_PROMPT),
            ProviderMessage(
                role="user",
                content=("Вопрос пользователя:\n" + question + "\n\nИсходный ответ:\n" + answer),
            ),
        ],
        model,
    )
    content, issues = _validated_revision(question, answer, result.text)
    if result.finish_reason in {"length", "max_tokens"} and content != answer:
        content, issues = answer, ["Переписанный ответ обрезан по лимиту вывода."]
    return RefineOutcome(
        changed=content != answer,
        content=content,
        issues=tuple(issues),
        input_tokens=int(result.input_tokens or 0),
        output_tokens=int(result.output_tokens or 0),
        cost_rub=float(result.cost_rub or 0),
    )


async def repair_answer(
    provider: ChatProvider,
    settings: Settings | None,
    model: str,
    question: str,
    answer: str,
    violations: list[str],
) -> RepairOutcome:
    """One focused final-repair call for deterministic constraint violations.

    The candidate is accepted only when it is non-empty, not truncated and
    passes ``check_answer_constraints``; otherwise the original answer and its
    violations are returned unchanged. Fail-open for provider errors.
    """
    if not violations:
        return RepairOutcome(False, answer, (), 0, 0, 0.0)
    try:
        result = await provider.complete(
            [
                ProviderMessage(role="system", content=REPAIR_SYSTEM_PROMPT),
                ProviderMessage(
                    role="user",
                    content=(
                        "Вопрос пользователя:\n"
                        + question
                        + "\n\nНарушения:\n- "
                        + "\n- ".join(violations)
                        + "\n\nИсходный ответ:\n"
                        + answer
                    ),
                ),
            ],
            model,
        )
    except Exception:  # noqa: BLE001 - final repair is fail-open
        return RepairOutcome(False, answer, tuple(violations), 0, 0, 0.0)
    in_tokens = int(result.input_tokens or 0)
    out_tokens = int(result.output_tokens or 0)
    cost_rub = float(result.cost_rub or 0)
    candidate = (result.text or "").strip()
    if not candidate or result.finish_reason in {"length", "max_tokens"}:
        return RepairOutcome(False, answer, tuple(violations), in_tokens, out_tokens, cost_rub)
    remaining = check_answer_constraints(question, candidate)
    if remaining:
        return RepairOutcome(False, answer, tuple(remaining), in_tokens, out_tokens, cost_rub)
    return RepairOutcome(True, candidate, (), in_tokens, out_tokens, cost_rub)
