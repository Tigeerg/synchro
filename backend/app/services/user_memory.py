"""Durable user/project memory shared across chats (outside Flow).

Memories are short, owner-scoped statements ("предпочитает краткие ответы",
"проект использует PostgreSQL 16") injected as a bounded system block. They
can be added/edited/deleted manually via the API/settings UI or extracted in
the background from the last exchange by a cheap model. Secrets are detected
and never stored; extraction is fail-open and never blocks the reply.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.chat import CONVERSATION_MODE_FLOW, Conversation, Message, MessageRole
from app.models.project import Project
from app.models.user import User
from app.models.user_memory import UserMemory
from app.services.ai.base import ChatProvider, ProviderMessage
from app.services.errors import NotFoundError, ValidationError
from app.services.secret_guard import mask_secrets, scan_secrets
from app.services.usage_accrual import add_aux_usage

logger = logging.getLogger(__name__)

MEMORY_KINDS = ("fact", "preference", "decision")
MAX_CONTENT_CHARS = 500
MAX_EXTRACT_PER_TURN = 3
MAX_EXTRACT_INPUT_CHARS = 6000
MEMORY_HEADER = (
    "Что я помню о пользователе и проекте (используй естественно, когда уместно; "
    "не пересказывай весь список без необходимости; если пользователь исправил "
    "факт — уточни его):"
)
_KIND_LABELS = {"fact": "факт", "preference": "предпочтение", "decision": "решение"}

MEMORY_EXTRACT_PROMPT = (
    "Ты — модуль долговременной памяти ассистента. По последнему обмену реплик "
    "извлеки только устойчивые сведения, которые пригодятся в будущих чатах: "
    "факты о пользователе (имя, роль, компания, стек, часовой пояс), устойчивые "
    "предпочтения (стиль, формат, язык, ограничения) и принятые решения по проекту. "
    "Не сохраняй пароли, ключи, токены, персональные документы, разовые просьбы, "
    "пересказ ответа и то, что уже очевидно из вопроса. Если устойчивых сведений "
    "нет — верни пустой список. Верни строго один JSON-объект:\n"
    '{"memories": [{"kind": "fact" | "preference" | "decision", '
    '"content": "кратко, 1 предложение, на языке пользователя"}]}\n'
    f"Не более {MAX_EXTRACT_PER_TURN} пунктов; каждый до {MAX_CONTENT_CHARS} символов."
)


_MEMORY_CUE_RE = re.compile(
    r"(?i)(?:\bзапомни\b|\bзапомните\b|\bне забывай\b|\bremember\b|"
    r"\bпредпочитаю\b|\bмне нравится\b|\bменя зовут\b|\bя работаю\b|"
    r"\bя живу\b|\bмоя компания\b|\bмой проект\b|\bмы используем\b|"
    r"\bдоговорились\b|\bмы решили\b|\bвсегда отвечай\b|\bпиши\s+кратко\b|"
    r"\bmy name is\b|\bi work\b|\bi prefer\b|\bwe use\b|\balways answer\b)"
)


def looks_like_memory_candidate(text: str) -> bool:
    """Cheap gate: extract only when the user likely stated a durable fact/preference."""
    return bool(text and _MEMORY_CUE_RE.search(text))


def _normalize(content: str) -> str:
    return " ".join((content or "").lower().split())[:600]


def _clean_content(content: str) -> str:
    cleaned = " ".join((content or "").split()).strip()
    if len(cleaned) < 3:
        raise ValidationError("запись памяти слишком короткая")
    if len(cleaned) > MAX_CONTENT_CHARS:
        raise ValidationError(f"запись памяти не длиннее {MAX_CONTENT_CHARS} символов")
    if scan_secrets(cleaned):
        raise ValidationError("нельзя сохранять пароли, ключи и токены в памяти")
    return cleaned


def _check_kind(kind: str) -> str:
    if kind not in MEMORY_KINDS:
        raise ValidationError("kind должен быть fact, preference или decision")
    return kind


async def list_memories(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    project_id: uuid.UUID | None = None,
    global_only: bool = False,
) -> list[UserMemory]:
    conditions = [UserMemory.user_id == user_id]
    if global_only:
        conditions.append(UserMemory.project_id.is_(None))
    elif project_id is not None:
        conditions.append(or_(UserMemory.project_id.is_(None), UserMemory.project_id == project_id))
    rows = await session.scalars(
        select(UserMemory)
        .where(*conditions)
        .order_by(UserMemory.created_at.desc(), UserMemory.id.asc())
        .limit(500)
    )
    return list(rows)


async def create_memory(
    session: AsyncSession,
    user: User,
    *,
    content: str,
    kind: str = "fact",
    project_id: uuid.UUID | None = None,
    source: str = "manual",
    source_conversation_id: uuid.UUID | None = None,
    max_items: int = 100,
) -> UserMemory:
    cleaned = _clean_content(content)
    kind = _check_kind(kind)
    if project_id is not None:
        project = await session.get(Project, project_id)
        if project is None or project.user_id != user.id or project.is_system:
            raise NotFoundError("project not found")
    normalized = _normalize(cleaned)
    existing = await session.scalar(
        select(UserMemory).where(
            UserMemory.user_id == user.id,
            UserMemory.normalized == normalized,
        )
    )
    if existing is not None:
        raise ValidationError("такая запись памяти уже есть")
    conditions = [UserMemory.user_id == user.id]
    if project_id is None:
        conditions.append(UserMemory.project_id.is_(None))
    else:
        conditions.append(UserMemory.project_id == project_id)
    count = await session.scalar(select(func.count(UserMemory.id)).where(*conditions)) or 0
    if count >= max_items:
        raise ValidationError(f"достигнут лимит записей памяти ({max_items}); удалите лишние")
    row = UserMemory(
        user_id=user.id,
        project_id=project_id,
        kind=kind,
        content=cleaned,
        normalized=normalized,
        source=source[:16],
        source_conversation_id=source_conversation_id,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def get_owned_memory(
    session: AsyncSession, user_id: uuid.UUID, memory_id: uuid.UUID
) -> UserMemory:
    row = await session.get(UserMemory, memory_id)
    if row is None or row.user_id != user_id:
        raise NotFoundError("memory not found")
    return row


async def update_memory(
    session: AsyncSession,
    user_id: uuid.UUID,
    memory_id: uuid.UUID,
    *,
    content: str | None = None,
    kind: str | None = None,
) -> UserMemory:
    row = await get_owned_memory(session, user_id, memory_id)
    if content is not None:
        cleaned = _clean_content(content)
        normalized = _normalize(cleaned)
        duplicate = await session.scalar(
            select(UserMemory).where(
                UserMemory.user_id == user_id,
                UserMemory.normalized == normalized,
                UserMemory.id != memory_id,
            )
        )
        if duplicate is not None:
            raise ValidationError("такая запись памяти уже есть")
        row.content = cleaned
        row.normalized = normalized
    if kind is not None:
        row.kind = _check_kind(kind)
    await session.commit()
    await session.refresh(row)
    return row


async def delete_memory(session: AsyncSession, user_id: uuid.UUID, memory_id: uuid.UUID) -> None:
    row = await get_owned_memory(session, user_id, memory_id)
    await session.delete(row)
    await session.commit()


async def build_memory_context(
    session: AsyncSession,
    user_id: uuid.UUID,
    project_id: uuid.UUID | None,
    settings: Settings | None,
) -> str:
    """Bounded system block with global + current-project memories."""
    if settings is not None and not settings.memory_context_enabled:
        return ""
    conditions = [UserMemory.user_id == user_id, UserMemory.project_id.is_(None)]
    if project_id is not None:
        conditions = [
            UserMemory.user_id == user_id,
            or_(UserMemory.project_id.is_(None), UserMemory.project_id == project_id),
        ]
    rows = list(
        await session.scalars(
            select(UserMemory).where(*conditions).order_by(UserMemory.created_at.desc()).limit(200)
        )
    )
    if not rows:
        return ""
    limit = settings.memory_context_chars if settings is not None else 1500
    lines: list[str] = []
    used = len(MEMORY_HEADER)
    # Manual notes first (user-authored priorities), then newest automatic ones.
    ordered = sorted(
        rows,
        key=lambda row: (row.source != "manual", -row.created_at.timestamp()),
    )
    for row in ordered:
        label = _KIND_LABELS.get(row.kind, "факт")
        scope = " · проект" if row.project_id is not None else ""
        line = f"- [{label}{scope}] {row.content}"
        if used + len(line) + 1 > limit:
            break
        lines.append(line)
        used += len(line) + 1
    if not lines:
        return ""
    return MEMORY_HEADER + "\n" + "\n".join(lines)


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = raw or ""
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
                    except (TypeError, ValueError):
                        break
                    return parsed if isinstance(parsed, dict) else None
    return None


async def _memory_model(
    session: AsyncSession, settings: Settings, conversation: Conversation
) -> str:
    try:
        from app.services.provider_resolution import resolve_conversation_provider

        resolved = await resolve_conversation_provider(session, settings, conversation)
        allowed = list(getattr(resolved, "allowed_models", None) or [])
        for candidate in (
            getattr(settings, "memory_model", ""),
            getattr(settings, "title_model", ""),
        ):
            if candidate and (not allowed or candidate in allowed):
                return candidate
    except Exception:  # noqa: BLE001 - model choice is best-effort
        pass
    return conversation.model


async def extract_memories_after_reply(
    database: Any,
    provider: ChatProvider,
    settings: Settings,
    conversation_id: uuid.UUID,
) -> int:
    """Extract 0–3 durable facts from the last exchange (background, fail-open)."""
    if not getattr(settings, "memory_auto_extract", True):
        return 0
    async with database.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None or conversation.mode == CONVERSATION_MODE_FLOW:
            return 0
        recent = list(
            await session.scalars(
                select(Message)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.branch_id.is_(None),
                )
                .order_by(Message.sequence.desc())
                .limit(2)
            )
        )
        if not recent:
            return 0
        recent.reverse()
        user_message = next(
            (item for item in reversed(recent) if item.role == MessageRole.user), None
        )
        assistant_message = next(
            (item for item in reversed(recent) if item.role == MessageRole.assistant),
            None,
        )
        if user_message is None or assistant_message is None:
            return 0
        if not looks_like_memory_candidate(user_message.content):
            return 0
        owner = await session.get(User, conversation.user_id)
        if owner is None:
            return 0
        try:
            masked_user, _ = mask_secrets(user_message.content)
            masked_assistant, _ = mask_secrets(assistant_message.content)
        except Exception:  # noqa: BLE001
            masked_user, masked_assistant = user_message.content, assistant_message.content
        exchange = (
            "Реплика пользователя:\n"
            + masked_user[: MAX_EXTRACT_INPUT_CHARS // 2]
            + "\n\nОтвет ассистента:\n"
            + masked_assistant[: MAX_EXTRACT_INPUT_CHARS // 2]
        )
        model = await _memory_model(session, settings, conversation)
        try:
            result = await provider.complete(
                [
                    ProviderMessage(role="system", content=MEMORY_EXTRACT_PROMPT),
                    ProviderMessage(role="user", content=exchange),
                ],
                model,
            )
        except Exception:  # noqa: BLE001 - memory extraction must never break chat
            logger.warning("memory_extract_failed", exc_info=True)
            return 0
        try:
            add_aux_usage(
                session,
                owner,
                kind="memory",
                input_tokens=int(result.input_tokens or 0),
                output_tokens=int(result.output_tokens or 0),
                cost_rub=result.cost_rub or 0,
                conversation_id=conversation.id,
            )
            await session.commit()
        except Exception:  # noqa: BLE001 - usage accounting is best-effort
            await session.rollback()
        data = _extract_json_object(getattr(result, "text", "") or "")
        raw_items = data.get("memories") if isinstance(data, dict) else None
        if not isinstance(raw_items, list):
            return 0
        project_id = conversation.project_id
        created = 0
        max_items = int(getattr(settings, "memory_max_items", 100) or 100)
        for raw in raw_items:
            if created >= MAX_EXTRACT_PER_TURN or not isinstance(raw, dict):
                break
            kind_raw = str(raw.get("kind") or "fact").strip().lower()
            kind = kind_raw if kind_raw in MEMORY_KINDS else "fact"
            content = str(raw.get("content") or "").strip()
            if not content or len(content) < 3 or len(content) > MAX_CONTENT_CHARS:
                continue
            if scan_secrets(content):
                continue
            normalized = _normalize(content)
            existing = await session.scalar(
                select(UserMemory.id).where(
                    UserMemory.user_id == owner.id,
                    UserMemory.normalized == normalized,
                )
            )
            if existing is not None:
                continue
            scope_conditions = [UserMemory.user_id == owner.id]
            if project_id is None:
                scope_conditions.append(UserMemory.project_id.is_(None))
            else:
                scope_conditions.append(UserMemory.project_id == project_id)
            count = (
                await session.scalar(select(func.count(UserMemory.id)).where(*scope_conditions))
                or 0
            )
            if count >= max_items:
                break
            session.add(
                UserMemory(
                    user_id=owner.id,
                    project_id=project_id,
                    kind=kind,
                    content=" ".join(content.split()),
                    normalized=normalized,
                    source="auto",
                    source_conversation_id=conversation.id,
                )
            )
            created += 1
        if created:
            await session.commit()
        return created
