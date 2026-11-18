from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass

from app.core.config import Settings
from app.models.chat import Conversation
from app.services.ai.base import ChatProvider, ProviderMessage

logger = logging.getLogger(__name__)

CLASSIFY_TIMEOUT_SECONDS = 4.0

# Cheap model chain: the same idea as chat titles/compaction. A missing
# `compaction_model` falls back to the title model, then the chat's own model.
_CLASSIFY_SYSTEM = (
    "Ты классификатор входящих сообщений в чате, где уже идёт длинная задача. "
    "Реши, является ли новое сообщение продолжением текущей задачи (уточнение, "
    "дополнение, правка к тому же результату) или новой независимой задачей. "
    "Если это новая задача, дай короткий заголовок ветки (до 60 символов). "
    'Ответь строго JSON: {"intent":"continue"|"branch","branch_title":"…"|null,'
    '"confidence":0..1}. Без пояснений и markdown.'
)


@dataclass(frozen=True)
class ClassifyResult:
    intent: str  # "continue" | "branch"
    branch_title: str | None
    confidence: float
    input_tokens: int = 0
    output_tokens: int = 0
    cost_rub: float = 0.0


def _model(settings: Settings, conversation: Conversation) -> str:
    return settings.compaction_model or settings.title_model or conversation.model


def _parse(raw: str) -> ClassifyResult:
    text = (raw or "").strip()
    # Tolerate models that wrap JSON in a code fence.
    if text.startswith("```"):
        text = text.strip("`")
        if text.lstrip().lower().startswith("json"):
            text = text.lstrip()[4:]
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return ClassifyResult("continue", None, 0.0)
    if not isinstance(data, dict):
        return ClassifyResult("continue", None, 0.0)
    intent = str(data.get("intent") or "").strip().lower()
    if intent not in {"continue", "branch"}:
        return ClassifyResult("continue", None, 0.0)
    try:
        confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = min(max(confidence, 0.0), 1.0)
    title = data.get("branch_title")
    branch_title = str(title).strip()[:60] if isinstance(title, str) and title.strip() else None
    return ClassifyResult(intent, branch_title, confidence)


async def classify_incoming(
    provider: ChatProvider,
    settings: Settings,
    conversation: Conversation,
    message: str,
    *,
    current_task: str = "",
    timeout_seconds: float = CLASSIFY_TIMEOUT_SECONDS,
) -> ClassifyResult:
    """Decide whether a mid-turn message continues the task or starts a branch.

    Always safe: on any error, timeout or unparsable output it returns
    ``continue`` so the message falls back to the existing queue behaviour.
    """
    context = f"Текущая задача: {current_task.strip() or conversation.title}\n\n"
    prompt = f"{context}Новое сообщение:\n{message}"
    try:
        result = await asyncio.wait_for(
            provider.complete(
                [
                    ProviderMessage(role="system", content=_CLASSIFY_SYSTEM),
                    ProviderMessage(role="user", content=prompt),
                ],
                _model(settings, conversation),
            ),
            timeout=timeout_seconds,
        )
    except Exception:  # noqa: BLE001 - classifier is best-effort, never blocks
        logger.warning("message classification failed; defaulting to queue", exc_info=True)
        return ClassifyResult("continue", None, 0.0)
    parsed = _parse(result.text)
    return ClassifyResult(
        intent=parsed.intent,
        branch_title=parsed.branch_title,
        confidence=parsed.confidence,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cost_rub=result.cost_rub,
    )
