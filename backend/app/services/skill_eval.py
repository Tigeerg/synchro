"""Evaluate a user skill on test prompts (with skill vs without skill).

Inspired by Anthropic's ``skill-creator`` eval loop, adapted to Synchro:

* the user supplies a few realistic prompts plus expected/forbidden phrases;
* every prompt is answered twice by the configured model: once with the skill
  body/resources injected and once as a plain assistant (baseline);
* pass/fail is deterministic (all expected phrases present, no forbidden ones),
  so the comparison is reproducible and cheap;
* tokens/cost of both runs are metered through the auxiliary usage ledger.

Nothing is applied automatically: the user reviews the comparison and decides
whether to save the draft (explicit PATCH, rollback via the editor).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.user import User
from app.models.user_skill import UserSkill
from app.schemas.user_skills import (
    SkillEvalCase,
    SkillEvalCaseResult,
    SkillEvalMetrics,
    SkillEvalResult,
    SkillEvalVariant,
)
from app.services.ai.base import ChatProvider, ProviderMessage
from app.services.usage_accrual import add_aux_usage

BASE_SYSTEM = "Ты — полезный ассистент. Выполни запрос пользователя точно и по существу."
MAX_RESOURCE_CONTEXT_CHARS = 6_000


def _skill_system(name: str, body: str, resources: dict[str, str] | None) -> str:
    parts = [BASE_SYSTEM, f"\n\n[Навык: {name}]\n{body.strip()}"]
    if resources:
        lines: list[str] = []
        budget = MAX_RESOURCE_CONTEXT_CHARS
        for path, content in sorted(resources.items()):
            if not isinstance(content, str) or budget <= 0:
                continue
            chunk = content[:budget]
            budget -= len(chunk)
            lines.append(f"--- {path} ---\n{chunk}")
        if lines:
            parts.append("\n\nРесурсы навыка:\n" + "\n\n".join(lines))
    return "".join(parts)


def _check_variant(
    output: str, expect: list[str], avoid: list[str]
) -> tuple[bool, list[str], list[str], list[str]]:
    haystack = (output or "").casefold()
    matched = [marker for marker in expect if marker.casefold() in haystack]
    missing = [marker for marker in expect if marker.casefold() not in haystack]
    avoided = [marker for marker in avoid if marker.casefold() in haystack]
    passed = not missing and not avoided
    return passed, matched, missing, avoided


async def evaluate_user_skill(
    session: AsyncSession,
    provider: ChatProvider,
    settings: Settings,
    user: User,
    skill: UserSkill,
    cases: list[SkillEvalCase],
    *,
    instruction_body: str | None = None,
    resources: dict[str, str] | None = None,
) -> SkillEvalResult:
    body = instruction_body if instruction_body is not None else skill.instruction_body
    resource_map = resources if resources is not None else skill.resources
    model = settings.default_model
    with_system = _skill_system(skill.name or skill.key, body or "", resource_map)

    results: list[SkillEvalCaseResult] = []
    totals = {
        "with_in": 0,
        "with_out": 0,
        "without_in": 0,
        "without_out": 0,
    }
    total_cost = 0.0
    for case in cases:
        without_result = await provider.complete(
            [
                ProviderMessage(role="system", content=BASE_SYSTEM),
                ProviderMessage(role="user", content=case.prompt),
            ],
            model,
        )
        with_result = await provider.complete(
            [
                ProviderMessage(role="system", content=with_system),
                ProviderMessage(role="user", content=case.prompt),
            ],
            model,
        )
        without_passed, without_matched, without_missing, without_avoided = _check_variant(
            without_result.text, case.expect, case.avoid
        )
        with_passed, with_matched, with_missing, with_avoided = _check_variant(
            with_result.text, case.expect, case.avoid
        )
        totals["with_in"] += int(with_result.input_tokens or 0)
        totals["with_out"] += int(with_result.output_tokens or 0)
        totals["without_in"] += int(without_result.input_tokens or 0)
        totals["without_out"] += int(without_result.output_tokens or 0)
        total_cost += float(with_result.cost_rub or 0.0) + float(without_result.cost_rub or 0.0)
        results.append(
            SkillEvalCaseResult(
                prompt=case.prompt,
                expect=list(case.expect),
                avoid=list(case.avoid),
                with_skill=SkillEvalVariant(
                    output=with_result.text,
                    passed=with_passed,
                    matched=with_matched,
                    missing=with_missing,
                    avoided=with_avoided,
                    input_tokens=int(with_result.input_tokens or 0),
                    output_tokens=int(with_result.output_tokens or 0),
                    cost_rub=float(with_result.cost_rub or 0.0),
                ),
                without_skill=SkillEvalVariant(
                    output=without_result.text,
                    passed=without_passed,
                    matched=without_matched,
                    missing=without_missing,
                    avoided=without_avoided,
                    input_tokens=int(without_result.input_tokens or 0),
                    output_tokens=int(without_result.output_tokens or 0),
                    cost_rub=float(without_result.cost_rub or 0.0),
                ),
            )
        )

    total = len(results)
    with_passed = sum(1 for item in results if item.with_skill.passed)
    without_passed = sum(1 for item in results if item.without_skill.passed)
    with_rate = round(with_passed / total, 4) if total else 0.0
    without_rate = round(without_passed / total, 4) if total else 0.0
    total_input = totals["with_in"] + totals["without_in"]
    total_output = totals["with_out"] + totals["without_out"]
    if user is not None and (total_input or total_output or total_cost):
        add_aux_usage(
            session,
            user,
            kind="skill_eval",
            input_tokens=total_input,
            output_tokens=total_output,
            cost_rub=total_cost,
        )
        await session.commit()

    metrics = SkillEvalMetrics(
        total=total,
        with_passed=with_passed,
        without_passed=without_passed,
        with_pass_rate=with_rate,
        without_pass_rate=without_rate,
        delta=round(with_rate - without_rate, 4),
        with_input_tokens=totals["with_in"],
        without_input_tokens=totals["without_in"],
        with_output_tokens=totals["with_out"],
        without_output_tokens=totals["without_out"],
        cost_rub=round(total_cost, 6),
    )
    return SkillEvalResult(
        skill_id=skill.id,
        cases=results,
        metrics=metrics,
        used_draft=instruction_body is not None or resources is not None,
    )
