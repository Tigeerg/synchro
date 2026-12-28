from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import Select, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.database import Database
from app.models.chat import (
    CONVERSATION_MODE_FLOW,
    CONVERSATION_MODE_STANDARD,
    Conversation,
    FlowNote,
    Message,
    MessageRole,
)
from app.models.user import User
from app.schemas.chat import ConversationRead
from app.schemas.flow import PromoteRequest
from app.services.ai.base import ChatProvider, ProviderError, ProviderMessage
from app.services.chat import (
    _title_from,
    _title_generation_model,
    generate_title_from_message,
)
from app.services.conversations import (
    compose_project_prompt,
    conversation_to_read,
    get_owned_conversation,
    validate_model,
)
from app.services.errors import NotFoundError, ValidationError
from app.services.memory import run_auto_summary
from app.services.projects import get_owned_project
from app.services.provider_resolution import (
    resolve_conversation_provider,
    resolve_project_profile,
)
from app.services.usage_accrual import add_aux_usage

logger = logging.getLogger(__name__)

FLOW_TITLE = "Флоу"
FLOW_COMPRESS_AFTER = 16
FLOW_KEEP_MESSAGES = 12
MAX_FLOW_NOTES = 40
MAX_FLOW_NOTES_CHARS = 4_000
MAX_FLOW_NOTE_CHARS = 2_000
MAX_FLOW_SUMMARY_CHARS = 4_000
FLOW_FALLBACK_SUMMARY_CHARS = 600

FLOW_SYSTEM_PROMPT = (
    "Ты Флоу — короткий повседневный помощник. Отвечай кратко и по делу, без лишних "
    "вступлений. Помни только устойчивые предпочтения, решения и факты из блока "
    "«Что Флоу помнит». Не выдумывай факты. Если информации не хватает — задай один "
    "короткий уточняющий вопрос. Отвечай на языке пользователя."
)

# Optional per-chat answer style (conversations.style). NULL / "normal" mean
# the default message length and inject nothing into the Flow context.
FLOW_STYLE_INSTRUCTIONS: dict[str, str] = {
    "brief": "Отвечай кратко: 1–3 предложения по существу.",
    "detailed": "Отвечай подробно: структурированно, с пояснениями и примерами.",
}


def flow_style_instruction(conversation: Conversation) -> str:
    """Return the Flow style instruction for a chat.

    Combines the preset length style with the chat's free-form behaviour/style
    prompt. Empty when neither is set (the normal style).
    """
    base = FLOW_STYLE_INSTRUCTIONS.get(conversation.style or "normal", "")
    custom = (conversation.style_prompt or "").strip()
    if not custom:
        return base
    custom_block = "Указания по поведению и стилю изложения:\n" + custom
    return f"{base}\n{custom_block}" if base else custom_block


FLOW_NOTES_MARKER = "[flow-notes]"
FLOW_SUMMARY_MARKER = "[flow-summary]"

FLOW_NOTES_SYSTEM_PROMPT = (
    f"{FLOW_NOTES_MARKER}. Ты ведёшь долговременную память Флоу. "
    "Выдели из фрагмента диалога только устойчивые предпочтения, решения и важные факты. "
    "Не повторяй уже сохранённые тезисы и не пересказывай диалог. "
    "Верни каждый новый тезис отдельной строкой, начиная с «- ». "
    "Если нового нет — верни пустой ответ."
)

FLOW_SUMMARY_SYSTEM_PROMPT = (
    f"{FLOW_SUMMARY_MARKER}. Сожми последний смысловой обмен в компактное резюме. "
    "Сохрани решения, факты, имена, предпочтения и открытые вопросы. "
    "Пиши кратко, без вступлений, на языке диалога."
)

_BULLET_PATTERN = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(.*)$")


def _flow_query(user_id: uuid.UUID) -> Select[tuple[Conversation]]:
    return (
        select(Conversation)
        .where(
            Conversation.user_id == user_id,
            Conversation.mode == CONVERSATION_MODE_FLOW,
        )
        .options(selectinload(Conversation.tags), selectinload(Conversation.project))
    )


async def get_or_create_flow(session: AsyncSession, settings: Settings, user: User) -> Conversation:
    """Return the single Flow chat of the user, creating it on first use."""

    conversation = await session.scalar(_flow_query(user.id))
    if conversation is not None:
        return conversation

    conversation = Conversation(
        user_id=user.id,
        title=FLOW_TITLE,
        mode=CONVERSATION_MODE_FLOW,
        model=settings.default_model,
        system_prompt=FLOW_SYSTEM_PROMPT,
        project_id=None,
        agent_key=None,
        provider_profile_id=None,
    )
    session.add(conversation)
    try:
        await session.commit()
    except IntegrityError:
        # A concurrent request created the Flow chat first; reuse that row.
        logger.info("flow creation raced for user %s; reusing the existing chat", user.id)
        await session.rollback()
        existing = await session.scalar(_flow_query(user.id))
        if existing is not None:
            return existing
        raise
    await session.refresh(conversation)
    return await _reload_flow(session, conversation.id, user.id)


async def _reload_flow(
    session: AsyncSession, conversation_id: uuid.UUID, user_id: uuid.UUID
) -> Conversation:
    conversation = await session.scalar(
        _flow_query(user_id).where(Conversation.id == conversation_id)
    )
    if conversation is None:
        raise NotFoundError("flow conversation not found")
    return conversation


async def get_owned_flow(
    session: AsyncSession, user: User, conversation_id: uuid.UUID
) -> Conversation:
    conversation = await get_owned_conversation(session, user, conversation_id)
    if conversation.mode != CONVERSATION_MODE_FLOW:
        raise NotFoundError("flow conversation not found")
    return conversation


async def reset_flow(session: AsyncSession, conversation: Conversation) -> None:
    """Clear messages and notes but keep the Flow conversation itself."""

    await session.execute(delete(Message).where(Message.conversation_id == conversation.id))
    await session.execute(delete(FlowNote).where(FlowNote.conversation_id == conversation.id))
    conversation.title = FLOW_TITLE
    conversation.system_prompt = FLOW_SYSTEM_PROMPT
    conversation.summary = None
    conversation.summary_through_sequence = 0
    conversation.summary_updated_at = None
    conversation.updated_at = datetime.now(UTC)
    await session.commit()


async def list_notes(
    session: AsyncSession, user: User, conversation_id: uuid.UUID
) -> list[FlowNote]:
    await get_owned_flow(session, user, conversation_id)
    return await _load_notes(session, conversation_id)


async def delete_note(session: AsyncSession, user: User, note_id: uuid.UUID) -> None:
    note = await session.scalar(
        select(FlowNote).where(FlowNote.id == note_id, FlowNote.user_id == user.id)
    )
    if note is None:
        raise NotFoundError("flow note not found")
    await session.delete(note)
    await session.commit()


async def _load_notes(session: AsyncSession, conversation_id: uuid.UUID) -> list[FlowNote]:
    notes = await session.scalars(
        select(FlowNote)
        .where(FlowNote.conversation_id == conversation_id)
        .order_by(FlowNote.created_at.asc(), FlowNote.id.asc())
    )
    return list(notes)


async def build_flow_notes_block(session: AsyncSession, conversation: Conversation) -> str:
    """Render the «Что Флоу помнит» system block for the current notes."""

    notes = await _load_notes(session, conversation.id)
    if not notes:
        return ""

    lines: list[str] = []
    total_chars = 0
    for note in notes[:MAX_FLOW_NOTES]:
        line = f"- {note.content}"
        if total_chars + len(line) > MAX_FLOW_NOTES_CHARS:
            break
        lines.append(line)
        total_chars += len(line) + 1
    if not lines:
        return ""
    return "Что Флоу помнит:\n" + "\n".join(lines)


async def compress_flow_if_needed(
    database: Database,
    settings: Settings,
    conversation_id: uuid.UUID,
    provider: ChatProvider | None = None,
) -> int:
    """Move facts from messages outside the window into ``flow_notes``.

    Returns the number of newly stored notes. Messages are deleted only after the
    provider returned at least one usable bullet, so a failed extraction never
    destroys history.
    """

    async with database.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None or conversation.mode != CONVERSATION_MODE_FLOW:
            return 0

        total_messages = (
            await session.scalar(
                select(func.count(Message.id)).where(Message.conversation_id == conversation_id)
            )
            or 0
        )
        if total_messages <= FLOW_COMPRESS_AFTER:
            return 0

        messages = list(
            await session.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.sequence.asc())
            )
        )
        if len(messages) <= FLOW_KEEP_MESSAGES:
            return 0
        processed = messages[:-FLOW_KEEP_MESSAGES]

        notes = await _load_notes(session, conversation_id)
        active_provider = provider
        if active_provider is None:
            try:
                active_provider = (
                    await resolve_conversation_provider(session, settings, conversation)
                ).provider
            except ProviderError:
                logger.warning(
                    "flow compression: provider is not configured conversation=%s",
                    conversation_id,
                    exc_info=True,
                )
                return 0

        prompt = _build_notes_prompt(notes, processed)
        try:
            result = await active_provider.complete(
                [
                    ProviderMessage(role="system", content=FLOW_NOTES_SYSTEM_PROMPT),
                    ProviderMessage(role="user", content=prompt),
                ],
                conversation.model,
            )
        except ProviderError:
            logger.warning(
                "flow compression: provider failed conversation=%s",
                conversation_id,
                exc_info=True,
            )
            return 0
        except Exception:
            logger.exception("flow compression crashed for conversation %s", conversation_id)
            return 0

        # Flow compression is a real LLM call: record its spend (BUG-025).
        if result.input_tokens or result.output_tokens or result.cost_rub:
            owner = await session.get(User, conversation.user_id)
            if owner is not None:
                add_aux_usage(
                    session,
                    owner,
                    kind="flow_notes",
                    input_tokens=result.input_tokens,
                    output_tokens=result.output_tokens,
                    cost_rub=result.cost_rub,
                    conversation_id=conversation.id,
                )
                await session.commit()

        if result.finish_reason in {"length", "max_tokens"}:
            logger.warning(
                "flow compression was truncated by the provider; keeping history conversation=%s",
                conversation_id,
            )
            return 0

        candidates = _parse_note_bullets(result.text)
        if not candidates:
            logger.info(
                "flow compression: no notes returned, keeping history conversation=%s",
                conversation_id,
            )
            return 0

        created = await _store_notes(session, conversation, notes, candidates)
        await session.execute(
            delete(Message).where(Message.id.in_([message.id for message in processed]))
        )
        await session.commit()
        return created


async def list_flow_conversation_ids(database: Database) -> list[uuid.UUID]:
    """Return the id of every FLOW chat across all users.

    Used by the periodic memory cleanup. FLOW is one per user, but we count them
    generically so the loop is robust whatever the DB guarantees.
    """
    async with database.session_factory() as session:
        rows = await session.scalars(
            select(Conversation.id).where(Conversation.mode == CONVERSATION_MODE_FLOW)
        )
        return list(rows)


async def run_flow_cleanup_once(database: Database, settings: Settings) -> int:
    """Run a single safe cleanup pass over all FLOW chats (BUG-005, variant A).

    Enumerates the FLOW conversations of every user and calls the existing
    ``compress_flow_if_needed`` for each, so chats that accumulated more raw
    messages than the window are squeezed into notes and pruned even when the
    owner has stopped writing.

    Safety is inherited from ``compress_flow_if_needed``: a provider failure, a
    truncated or empty summary never deletes history. On top of that, a failure
    in one conversation is logged and skipped so it neither stops the pass nor
    crashes the caller. Returns the number of chats that produced new notes.
    """
    try:
        conversation_ids = await list_flow_conversation_ids(database)
    except Exception:
        logger.exception("flow cleanup: failed to list flow chats")
        return 0

    cleaned = 0
    for conversation_id in conversation_ids:
        try:
            created = await compress_flow_if_needed(database, settings, conversation_id)
        except Exception:
            logger.exception("flow cleanup failed for conversation %s", conversation_id)
            continue
        if created > 0:
            cleaned += 1
    if conversation_ids:
        logger.info(
            "flow cleanup pass finished", extra={"chats": len(conversation_ids), "cleaned": cleaned}
        )
    return cleaned


async def run_flow_cleanup_loop(database: Database, settings: Settings) -> None:
    """Background loop that periodically runs the safe Flow cleanup.

    Designed to run as a cancellable ``asyncio`` task from the FastAPI lifespan.
    Guards on ``flow_cleanup_enabled``, sleeps through ``asyncio.sleep`` so
    shutdown can interrupt it promptly, and never raises out of the loop on a
    bad pass.
    """
    if not settings.flow_cleanup_enabled:
        return
    if settings.flow_cleanup_initial_delay_seconds > 0:
        await asyncio.sleep(settings.flow_cleanup_initial_delay_seconds)
    while settings.flow_cleanup_enabled:
        try:
            await run_flow_cleanup_once(database, settings)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("flow cleanup loop iteration failed")
        await asyncio.sleep(settings.flow_cleanup_interval_seconds)


def _build_notes_prompt(notes: list[FlowNote], messages: list[Message]) -> str:
    parts: list[str] = []
    if notes:
        parts.append("Уже сохранённые тезисы:\n" + "\n".join(f"- {note.content}" for note in notes))
    else:
        parts.append("Уже сохранённые тезисы: нет")
    parts.append("Новый фрагмент диалога:")
    parts.append("\n".join(_format_message(message) for message in messages))
    return "\n\n".join(parts)


def _format_message(message: Message) -> str:
    role = "User" if message.role is MessageRole.user else "Assistant"
    return f"{role}: {message.content}"


def _parse_note_bullets(text: str) -> list[str]:
    bullets: list[str] = []
    for line in text.splitlines():
        match = _BULLET_PATTERN.match(line)
        if match is None:
            continue
        value = " ".join(match.group(1).split())
        if value:
            bullets.append(value[:MAX_FLOW_NOTE_CHARS])
    return bullets


def _normalize_note(value: str) -> str:
    return " ".join(value.split()).casefold()


async def _store_notes(
    session: AsyncSession,
    conversation: Conversation,
    existing: list[FlowNote],
    candidates: list[str],
) -> int:
    known = {_normalize_note(note.content) for note in existing}
    count = len(existing)
    total_chars = sum(len(note.content) for note in existing)
    created = 0

    for candidate in candidates:
        content = candidate.strip()[:MAX_FLOW_NOTE_CHARS]
        normalized = _normalize_note(content)
        if not normalized or normalized in known:
            continue
        if count >= MAX_FLOW_NOTES or total_chars + len(content) > MAX_FLOW_NOTES_CHARS:
            break
        session.add(
            FlowNote(
                user_id=conversation.user_id,
                conversation_id=conversation.id,
                content=content,
            )
        )
        known.add(normalized)
        count += 1
        total_chars += len(content)
        created += 1
    return created


async def run_post_chat_tasks(
    database: Database,
    provider: ChatProvider,
    settings: Settings,
    conversation_id: uuid.UUID,
) -> None:
    """Background hooks that run after a reply finishes streaming.

    Schedules the rolling summaries, Flow compression and the LLM title
    refinement. These never block the streamed response and never raise
    towards the caller.
    """

    if settings.memory_auto_summary:
        try:
            await run_auto_summary(database, provider, settings, conversation_id)
        except Exception:
            logger.exception("auto summary failed for conversation %s", conversation_id)
    try:
        await compress_flow_if_needed(database, settings, conversation_id, provider)
    except Exception:
        logger.exception("flow compression failed for conversation %s", conversation_id)
    try:
        await refine_title_after_first_reply(database, settings, conversation_id, provider)
    except Exception:
        logger.exception("chat title refinement failed for conversation %s", conversation_id)
    try:
        from app.services.user_memory import extract_memories_after_reply

        await extract_memories_after_reply(database, provider, settings, conversation_id)
    except Exception:
        logger.exception("memory extraction failed for conversation %s", conversation_id)


async def refine_title_after_first_reply(
    database: Database,
    settings: Settings,
    conversation_id: uuid.UUID,
    provider: ChatProvider | None = None,
    *,
    title_fn: Callable[[str], Awaitable[str]] | None = None,
) -> None:
    """Rename a freshly created chat in the background after its first reply.

    The first message already got a plain placeholder title from
    :func:`app.services.chat.prepare_chat` so the response could start
    immediately; this step replaces it with an LLM-generated one a moment
    later. Only standard chats whose title is still a placeholder are touched
    (Flow chats keep their fixed name, and a user-chosen title is never
    overwritten). Every failure is silently swallowed: a title is cosmetic and
    must never break the already-sent response.
    """
    async with database.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None or conversation.mode == CONVERSATION_MODE_FLOW:
            return
        first_user = await session.scalar(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.role == MessageRole.user,
            )
            .order_by(Message.sequence.asc())
            .limit(1)
        )
        if first_user is None:
            return
        content = first_user.content
        placeholder = _title_from(content)
        if conversation.title not in ("New chat", placeholder):
            return
        title_model = await _resolved_title_model(session, settings, conversation)
        owner = await session.get(User, conversation.user_id)
        owner_id = conversation.user_id
        title_usage: list[tuple[int, int, float]] = []

        def _meter_title(in_tokens: int, out_tokens: int, cost_rub: float) -> None:
            # Collect usage now and attach it only after we know the chat still
            # exists: the user may delete the chat while the title call runs.
            # Persisting with a deleted conversation_id violates the FK and was
            # the cause of background "chat title refinement failed" errors.
            title_usage.append((in_tokens, out_tokens, cost_rub))

        generation_failed = False
        try:
            refined = await generate_title_from_message(
                content,
                settings,
                provider=provider,
                model=title_model,
                title_fn=title_fn,
                on_meter=_meter_title,
            )
        except Exception:
            logger.exception("chat title regeneration failed conversation=%s", conversation_id)
            refined = None
            generation_failed = True

        # The conversation may have been deleted during the slow provider call.
        conversation_exists = True
        try:
            await session.refresh(conversation)
        except Exception:
            conversation_exists = False
            await session.rollback()

        if conversation_exists:
            if not generation_failed and refined and refined != conversation.title:
                conversation.title = refined
            if title_usage and owner is not None:
                for in_tokens, out_tokens, cost_rub in title_usage:
                    add_aux_usage(
                        session,
                        owner,
                        kind="title",
                        input_tokens=in_tokens,
                        output_tokens=out_tokens,
                        cost_rub=cost_rub,
                        conversation_id=conversation.id,
                    )
            try:
                await session.commit()
                return
            except IntegrityError:
                logger.info(
                    "chat deleted during title refinement; saving usage without chat link "
                    "conversation=%s",
                    conversation_id,
                )
                await session.rollback()

        if title_usage:
            # Preserve the user's lifetime/monthly spend even if the chat was
            # deleted mid-flight: conversation_id is nullable for this reason.
            async with database.session_factory() as retry_session:
                retry_owner = await retry_session.get(User, owner_id)
                if retry_owner is not None:
                    for in_tokens, out_tokens, cost_rub in title_usage:
                        add_aux_usage(
                            retry_session,
                            retry_owner,
                            kind="title",
                            input_tokens=in_tokens,
                            output_tokens=out_tokens,
                            cost_rub=cost_rub,
                            conversation_id=None,
                        )
                    await retry_session.commit()


async def _resolved_title_model(
    session: AsyncSession, settings: Settings, conversation: Conversation
) -> str:
    """Pick the model used to name the chat: the platform default when the
    conversation's provider supports it, otherwise the chat's own model. Never
    raises; on any failure the conversation model is kept."""
    try:
        resolved = await resolve_conversation_provider(session, settings, conversation)
    except Exception:
        logger.debug("chat title: model selection failed; using conversation model", exc_info=True)
        return conversation.model
    return _title_generation_model(settings, conversation.model, resolved.allowed_models)


async def promote_flow(
    session: AsyncSession,
    settings: Settings,
    user: User,
    conversation: Conversation,
    payload: PromoteRequest,
    provider: ChatProvider | None = None,
) -> ConversationRead:
    """Create a project chat from the last meaningful Flow exchange."""

    if conversation.mode != CONVERSATION_MODE_FLOW:
        raise ValidationError("only a flow conversation can be promoted")

    project = await get_owned_project(session, user, payload.project_id)
    # A project is just a folder now: only inherit its preset when it has one.
    # Projects without a preset produce a plain assistant chat.
    agent_key = payload.agent_key or project.default_agent_key
    if project.preset_key is not None:
        if agent_key is None:
            raise ValidationError("agent is required for a project with a preset")
        if agent_key not in project.agent_keys:
            raise ValidationError(f"agent is not available in this project: {agent_key}")
        system_prompt = compose_project_prompt(project, agent_key)
    else:
        agent_key = None
        system_prompt = None
    profile = await resolve_project_profile(session, user, project)
    allowed_models = list(profile.models) if profile is not None else None
    default_model = profile.default_model if profile is not None else settings.default_model
    model = validate_model(settings, default_model, allowed_models)

    if payload.message_id is not None:
        messages = list(
            await session.scalars(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.sequence.asc())
            )
        )
        transcript = _exchange_for_message(messages, payload.message_id)
    else:
        transcript = await _last_exchange(session, conversation.id)
    if not transcript:
        raise ValidationError("flow has no messages to promote")

    summary = await _summarize_exchange(session, settings, conversation, transcript, provider)
    created = Conversation(
        user_id=user.id,
        project_id=project.id,
        agent_key=agent_key,
        preset_key=project.preset_key,
        provider_profile_id=profile.id if profile is not None else None,
        title=_summary_title(summary),
        mode=CONVERSATION_MODE_STANDARD,
        model=model,
        system_prompt=system_prompt,
        summary=summary,
        summary_updated_at=datetime.now(UTC),
    )
    session.add(created)
    await session.commit()
    await session.refresh(created)
    loaded = await get_owned_conversation(session, user, created.id)
    return conversation_to_read(loaded, 0)


async def _last_exchange(session: AsyncSession, conversation_id: uuid.UUID) -> str:
    last_assistant = await session.scalar(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.role == MessageRole.assistant,
        )
        .order_by(Message.sequence.desc())
        .limit(1)
    )
    last_user = await session.scalar(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.role == MessageRole.user,
            *([Message.sequence < last_assistant.sequence] if last_assistant is not None else []),
        )
        .order_by(Message.sequence.desc())
        .limit(1)
    )
    parts: list[str] = []
    if last_user is not None:
        parts.append(f"User: {last_user.content}")
    if last_assistant is not None:
        parts.append(f"Assistant: {last_assistant.content}")
    return "\n".join(parts)


def _exchange_for_message(messages: list[Message], message_id: uuid.UUID) -> str:
    """Render the exchange that contains the given message as a transcript.

    ``messages`` must be ordered by ``sequence`` ascending. For a ``user``
    message the following ``assistant`` reply is included when present; for an
    ``assistant`` message the preceding ``user`` question is included when
    present; otherwise only the message itself is kept. A message_id that does
    not belong to this flow chat raises ``NotFoundError``.
    """
    for index, message in enumerate(messages):
        if message.id != message_id:
            continue
        exchange: list[Message] = [message]
        if message.role is MessageRole.user:
            for candidate in messages[index + 1 :]:
                if candidate.role is MessageRole.assistant:
                    exchange.append(candidate)
                    break
        elif message.role is MessageRole.assistant:
            for candidate in reversed(messages[:index]):
                if candidate.role is MessageRole.user:
                    exchange.insert(0, candidate)
                    break
        return "\n".join(_format_message(item) for item in exchange)
    raise NotFoundError("message not found in this flow chat")


async def _summarize_exchange(
    session: AsyncSession,
    settings: Settings,
    conversation: Conversation,
    transcript: str,
    provider: ChatProvider | None,
) -> str:
    fallback = _fallback_summary(transcript)
    active_provider = provider
    if active_provider is None:
        try:
            active_provider = (
                await resolve_conversation_provider(session, settings, conversation)
            ).provider
        except ProviderError:
            logger.warning(
                "flow promote: provider is not configured conversation=%s",
                conversation.id,
                exc_info=True,
            )
            return fallback

    try:
        result = await active_provider.complete(
            [
                ProviderMessage(role="system", content=FLOW_SUMMARY_SYSTEM_PROMPT),
                ProviderMessage(role="user", content=f"Последний обмен:\n{transcript}"),
            ],
            conversation.model,
        )
    except ProviderError:
        logger.warning(
            "flow promote: provider failed conversation=%s",
            conversation.id,
            exc_info=True,
        )
        return fallback
    except Exception:
        logger.exception("flow promote crashed for conversation %s", conversation.id)
        return fallback

    # Promote summary is a real LLM call: record its spend (BUG-025).
    if result.input_tokens or result.output_tokens or result.cost_rub:
        owner = await session.get(User, conversation.user_id)
        if owner is not None:
            add_aux_usage(
                session,
                owner,
                kind="flow_summary",
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cost_rub=result.cost_rub,
                conversation_id=conversation.id,
            )
            await session.commit()

    if result.finish_reason in {"length", "max_tokens"}:
        logger.warning(
            "flow promote: summary was truncated; using the plain fallback conversation=%s",
            conversation.id,
        )
        return fallback

    summary = " ".join(result.text.split()).strip()
    if not summary:
        return fallback
    return summary[:MAX_FLOW_SUMMARY_CHARS]


def _fallback_summary(transcript: str) -> str:
    compact = " ".join(transcript.split())
    return compact[:FLOW_FALLBACK_SUMMARY_CHARS]


def _summary_title(summary: str) -> str:
    compact = " ".join(summary.split())
    return compact[:60] if compact else FLOW_TITLE
