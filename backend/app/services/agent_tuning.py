"""User-approved, rollbackable agent improvements learned from recent traces.

The analysis is explicit (button/endpoint), never runs while a project turn is
active, uses only the owner's recent messages/tool runs with secrets masked, and
produces textual instructions for one of two scopes:
- ``answer`` — response quality/structure preferences;
- ``skills`` — tool/subagent selection and economy rules.

Stock behaviour is the absence of an active row; rollback deactivates it.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.agent_tuning import AgentTuning
from app.models.chat import Conversation, Message
from app.models.tool_run import ToolRun
from app.models.user import User
from app.services.ai.base import ChatProvider
from app.services.anonymize import anonymize
from app.services.errors import ValidationError
from app.services.secret_guard import mask_secrets
from app.services.usage_accrual import add_aux_usage

logger = logging.getLogger(__name__)

TUNING_KINDS = ("answer", "skills")
MAX_INSTRUCTIONS_CHARS = 4000
MAX_TRACE_CHARS = 12_000

SYSTEM_PROMPTS = {
    "answer": (
        "Ты аналитик качества ответов ИИ-ассистента. По фрагментам недавних диалогов "
        "пользователя и истории инструментов предложи короткие правила, как улучшить "
        "будущие ответы именно для этого пользователя: структура, тон, формат, чего "
        "избегать. Не выдумывай факты, не упоминай персональные данные. Верни строгий "
        'JSON: {"summary": "1-2 предложения, что улучшится", "instructions": '
        '"5-10 коротких правил списком"}.'
    ),
    "skills": (
        "Ты аналитик работы ИИ-агента с инструментами. По фрагментам недавних диалогов "
        "и истории вызовов инструментов найди, где инструменты выбирались неэффективно, "
        "где не хватало проверки или субагента, где были лишние/повторные вызовы. "
        "Предложи короткие правила выбора инструментов, субагентов и экономии ресурсов "
        "для этого пользователя. Не упоминай персональные данные. Верни строгий JSON: "
        '{"summary": "1-2 предложения, что улучшится", "instructions": "5-10 коротких '
        'правил списком"}.'
    ),
}


def _check_kind(kind: str) -> str:
    if kind not in TUNING_KINDS:
        raise ValidationError("kind must be 'answer' or 'skills'")
    return kind


async def list_active_tunings(session: AsyncSession, user_id: uuid.UUID) -> dict[str, AgentTuning]:
    rows = list(
        await session.scalars(
            select(AgentTuning)
            .where(AgentTuning.user_id == user_id, AgentTuning.is_active.is_(True))
            .order_by(AgentTuning.updated_at.desc())
        )
    )
    active: dict[str, AgentTuning] = {}
    for row in rows:
        active.setdefault(row.kind, row)
    return active


async def tuning_context(session: AsyncSession, user_id: uuid.UUID) -> str:
    """System block with the user's active approved tuning instructions."""
    active = await list_active_tunings(session, user_id)
    if not active:
        return ""
    lines = ["Индивидуальные настройки пользователя (одобрены владельцем, можно откатить):"]
    for kind, title in (("answer", "Качество ответов"), ("skills", "Инструменты и экономия")):
        row = active.get(kind)
        if row is not None and row.instructions.strip():
            lines.append(f"[{title}]\n{row.instructions.strip()[:MAX_INSTRUCTIONS_CHARS]}")
    return "\n\n".join(lines)


async def apply_tuning(
    session: AsyncSession,
    user: User,
    *,
    kind: str,
    instructions: str,
    summary: str | None = None,
) -> AgentTuning:
    kind = _check_kind(kind)
    cleaned = (instructions or "").strip()
    if not cleaned:
        raise ValidationError("instructions must not be empty")
    if len(cleaned) > MAX_INSTRUCTIONS_CHARS:
        raise ValidationError(f"instructions must be at most {MAX_INSTRUCTIONS_CHARS} characters")
    await session.execute(
        update(AgentTuning)
        .where(
            AgentTuning.user_id == user.id,
            AgentTuning.kind == kind,
            AgentTuning.is_active.is_(True),
        )
        .values(is_active=False)
    )
    row = AgentTuning(
        user_id=user.id,
        kind=kind,
        instructions=cleaned,
        summary=(summary or "").strip()[:1000] or None,
        is_active=True,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def rollback_tuning(session: AsyncSession, user: User, kind: str) -> bool:
    kind = _check_kind(kind)
    result = await session.execute(
        update(AgentTuning)
        .where(
            AgentTuning.user_id == user.id,
            AgentTuning.kind == kind,
            AgentTuning.is_active.is_(True),
        )
        .values(is_active=False)
    )
    await session.commit()
    return bool(result.rowcount)


def _sanitize_trace(text: str, limit: int = 500) -> str:
    masked, _ = mask_secrets(text or "")
    sanitized, _ = anonymize(masked, "strict")
    return " ".join(sanitized.split())[:limit]


async def _trace_digest(session: AsyncSession, user_id: uuid.UUID) -> tuple[str, int]:
    messages = list(
        await session.scalars(
            select(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Conversation.user_id == user_id)
            .order_by(Message.created_at.desc())
            .limit(120)
        )
    )
    runs = list(
        await session.scalars(
            select(ToolRun)
            .where(ToolRun.user_id == user_id)
            .order_by(ToolRun.created_at.desc())
            .limit(100)
        )
    )
    blocks: list[str] = []
    for item in reversed(messages):
        blocks.append(f"[{item.role}] {_sanitize_trace(item.content)}")
    for run in reversed(runs):
        args = json.dumps(run.arguments, ensure_ascii=False, default=str)
        blocks.append(
            f"[tool:{run.skill_key}] status={run.status} args={_sanitize_trace(args, 220)} "
            f"summary={_sanitize_trace(run.summary or '', 180)}"
        )
    digest = ""
    for block in blocks:
        candidate = f"{digest}\n{block}".strip()
        if len(candidate) > MAX_TRACE_CHARS:
            break
        digest = candidate
    return digest or "(нет недавних трасс)", len(messages) + len(runs)


def _parse_proposal(text: str) -> tuple[str, str]:
    raw = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
    candidate = fenced.group(1).strip() if fenced else raw
    try:
        data = json.loads(candidate)
        if isinstance(data, dict):
            summary = str(data.get("summary") or "").strip()
            instructions = str(data.get("instructions") or "").strip()
            if instructions:
                return summary or "Предложение по улучшению готово.", instructions
    except (ValueError, TypeError):
        pass
    if raw:
        first = raw.splitlines()[0][:300]
        return first or "Предложение по улучшению готово.", raw[:MAX_INSTRUCTIONS_CHARS]
    raise ValidationError("модель вернула пустое предложение")


async def analyze_traces(
    session: AsyncSession,
    provider: ChatProvider,
    settings: Settings,
    user: User,
    kind: str,
) -> dict[str, Any]:
    kind = _check_kind(kind)
    digest, trace_count = await _trace_digest(session, user.id)
    model = settings.agent_tuning_model or settings.default_model
    from app.services.ai.base import ProviderMessage

    result = await provider.complete(
        [
            ProviderMessage(role="system", content=SYSTEM_PROMPTS[kind]),
            ProviderMessage(role="user", content=f"Трассы (обезличены):\n{digest}"),
        ],
        model,
    )
    summary, instructions = _parse_proposal(result.text)
    if user is not None and (result.input_tokens or result.output_tokens or result.cost_rub):
        add_aux_usage(
            session,
            user,
            kind=f"tuning_{kind}"[:16],
            input_tokens=int(result.input_tokens or 0),
            output_tokens=int(result.output_tokens or 0),
            cost_rub=float(result.cost_rub or 0.0),
        )
        await session.commit()
    return {
        "kind": kind,
        "summary": summary,
        "instructions": instructions,
        "traces": trace_count,
        "conditions": [
            "Используются только ваши недавние сообщения и вызовы инструментов; "
            "секреты замаскированы.",
            "Изменения применяются только к вашим чатам и не меняют платформенный каталог.",
            "В любой момент можно вернуть стандартные значения кнопкой «Вернуть стандартные».",
        ],
        "usage": {
            "input_tokens": int(result.input_tokens or 0),
            "output_tokens": int(result.output_tokens or 0),
            "cost_rub": float(result.cost_rub or 0.0),
        },
    }
