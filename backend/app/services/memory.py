from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.models.chat import CONVERSATION_MODE_FLOW, Conversation, Message, MessageRole
from app.services.ai.base import ChatProvider, ProviderError, ProviderMessage
from app.services.ai.mock import SUMMARY_MARKER
from app.services.usage_accrual import accrue_summary_usage

logger = logging.getLogger(__name__)

DEFAULT_SYSTEM_PROMPT = (
    "You are Synchro, an interactive AI assistant that helps the user with questions and tasks. "
    "Answer in the user's language. Be direct and to the point, with no unnecessary preamble or "
    "postamble. Use the available tools when they help you get accurate results; do not repeat "
    "the same call without a reason. For complex, open-ended or engineering questions, give a "
    "complete, well-structured answer with concrete details, examples and key limitations; for "
    "simple questions, keep it short. If you are unsure or lack data, say so; never invent facts, "
    "numbers or links."
)
SUMMARY_SYSTEM_PROMPT = (
    f"{SUMMARY_MARKER}. Preserve decisions, facts, names, preferences and open questions. "
    "Write a compact summary that another assistant can use as context."
)
MAX_CONTEXT_CHARS = 80_000
MAX_SUMMARY_INPUT_CHARS = 40_000
MAX_SUMMARY_CALLS_PER_RUN = 10
SUMMARY_PROMPT_RESERVE_CHARS = 1_000


async def build_context(
    session: AsyncSession,
    conversation: Conversation,
    settings: Settings,
) -> list[ProviderMessage]:
    recent = list(
        await session.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.sequence > conversation.summary_through_sequence,
                Message.branch_id.is_(None),
            )
            .order_by(Message.sequence.desc())
            .limit(settings.memory_recent_messages)
        )
    )
    recent.reverse()

    messages: list[ProviderMessage] = [
        ProviderMessage(
            role="system",
            content=conversation.system_prompt or DEFAULT_SYSTEM_PROMPT,
        )
    ]
    if conversation.mode == CONVERSATION_MODE_FLOW:
        # Flow keeps only distilled notes in context; raw old messages are gone.
        from app.services.flow import build_flow_notes_block, flow_style_instruction

        notes_block = await build_flow_notes_block(session, conversation)
        if notes_block:
            messages.append(ProviderMessage(role="system", content=notes_block))
        style_instruction = flow_style_instruction(conversation)
        if style_instruction:
            messages.append(ProviderMessage(role="system", content=style_instruction))
    elif conversation.summary:
        messages.append(
            ProviderMessage(
                role="system",
                content=f"Conversation summary so far:\n{conversation.summary}",
            )
        )
    messages.extend(
        ProviderMessage(role=item.role.value, content=item.content[: settings.max_message_chars])
        for item in recent
    )
    return _trim_context(messages)


def _trim_context(messages: list[ProviderMessage]) -> list[ProviderMessage]:
    system = [item for item in messages if item.role == "system"]
    conversational = [item for item in messages if item.role != "system"]
    budget = MAX_CONTEXT_CHARS - sum(len(item.content) for item in system)
    kept: list[ProviderMessage] = []
    for item in reversed(conversational):
        if len(item.content) > budget:
            break
        kept.append(item)
        budget -= len(item.content)
    kept.reverse()
    return system + kept


async def run_auto_summary(
    database: Database,
    provider: ChatProvider,
    settings: Settings,
    conversation_id: uuid.UUID,
) -> None:
    """Summarize using the provider already resolved for this conversation.

    The streaming route resolves the conversation/profile provider and passes it
    here; background summarization must never silently fall back to the global
    provider for a chat that uses a stored profile.
    """

    try:
        await summarize_if_needed(database, provider, settings, conversation_id)
    except Exception:
        logger.exception("auto summary failed for conversation %s", conversation_id)


async def summarize_if_needed(
    database: Database,
    provider: ChatProvider,
    settings: Settings,
    conversation_id: uuid.UUID,
) -> None:
    """Compress older messages into a rolling summary.

    The cutoff is advanced only after *every* message up to it has been included in a
    successful provider call. A partial or empty summary never hides history.
    """

    async with database.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None:
            return
        if conversation.mode == CONVERSATION_MODE_FLOW:
            # Flow compression owns its history; a rolling summary must never
            # resurrect raw messages into the Flow context.
            return

        total_messages = (
            await session.scalar(
                select(func.count(Message.id)).where(
                    Message.conversation_id == conversation_id,
                    Message.branch_id.is_(None),
                )
            )
            or 0
        )
        cutoff = total_messages - settings.memory_recent_messages
        if cutoff <= conversation.summary_through_sequence:
            return

        older = list(
            await session.scalars(
                select(Message)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.sequence > conversation.summary_through_sequence,
                    Message.sequence <= cutoff,
                    Message.branch_id.is_(None),
                )
                .order_by(Message.sequence.asc())
            )
        )
        if len(older) < settings.memory_summarize_after:
            return

        await _compress_batches(session, provider, settings, conversation, older, cutoff)


async def force_summarize(
    database: Database,
    provider: ChatProvider,
    settings: Settings,
    conversation_id: uuid.UUID,
) -> None:
    """Manually compress a conversation's main thread on user request.

    Unlike the automatic path it runs even when fewer than
    ``settings.memory_summarize_after`` old messages exist, so a user can always
    collapse the history now. Flow chats are skipped (their compression is owned
    by the Flow pipeline) and branch (branch_id IS NOT NULL) messages are never
    summarized. Provider failures are swallowed exactly like the automatic path,
    so the caller gets a clear ``200`` with whatever summary already exists instead
    of a ``500``.
    """

    async with database.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None:
            return
        if conversation.mode == CONVERSATION_MODE_FLOW:
            return

        total_messages = (
            await session.scalar(
                select(func.count(Message.id)).where(
                    Message.conversation_id == conversation_id,
                    Message.branch_id.is_(None),
                )
            )
            or 0
        )
        cutoff = total_messages - settings.memory_recent_messages

        older = list(
            await session.scalars(
                select(Message)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.sequence > conversation.summary_through_sequence,
                    Message.sequence <= cutoff,
                    Message.branch_id.is_(None),
                )
                .order_by(Message.sequence.asc())
            )
        )
        if not older:
            return

        await _compress_batches(session, provider, settings, conversation, older, cutoff)


async def _compress_batches(
    session: AsyncSession,
    provider: ChatProvider,
    settings: Settings,
    conversation: Conversation,
    older: Sequence[Message],
    cutoff: int,
) -> None:
    """Roll older messages into a summary over the configured batch loop.

    Shared by the automatic and the forced path. Advances the summary cutoff
    only after every message up to it has been included in a successful provider
    call; a partial or empty summary never hides history.
    """

    summary = conversation.summary or ""
    through = conversation.summary_through_sequence
    remaining = list(older)

    for _ in range(MAX_SUMMARY_CALLS_PER_RUN):
        selected = _select_messages_for_budget(remaining, summary)
        if not selected:
            logger.warning(
                "summary skipped: a single message does not fit the prompt budget conversation=%s",
                conversation.id,
            )
            return

        prompt = _build_summary_prompt(summary, selected)
        try:
            result = await provider.complete(
                [
                    ProviderMessage(role="system", content=SUMMARY_SYSTEM_PROMPT),
                    ProviderMessage(role="user", content=prompt),
                ],
                conversation.model,
            )
        except ProviderError:
            logger.warning(
                "memory summary provider failed for conversation %s",
                conversation.id,
                exc_info=True,
            )
            return

        # Record spent tokens even if a later chunk fails: the provider was already paid.
        await accrue_summary_usage(session, conversation, result)
        await session.commit()

        # A truncated, filtered or unreported finish reason means the summary may
        # be incomplete, so the cutoff must not advance (TODO hardening): None and
        # content_filter are treated like length.
        if result.finish_reason in {None, "length", "max_tokens", "content_filter"}:
            logger.warning(
                "memory summary finish_reason=%s; cutoff unchanged conversation=%s",
                result.finish_reason,
                conversation.id,
            )
            return

        new_summary = result.text.strip()
        if not new_summary:
            logger.warning(
                "memory summary returned empty text for conversation %s", conversation.id
            )
            return

        summary = new_summary
        through = selected[-1].sequence
        remaining = remaining[len(selected) :]

        if not remaining:
            break
    else:
        logger.warning(
            "summary run capped at %s calls; history is left untouched conversation=%s",
            MAX_SUMMARY_CALLS_PER_RUN,
            conversation.id,
        )
        return

    if through < cutoff:
        logger.warning(
            "summary incomplete: through=%s cutoff=%s conversation=%s",
            through,
            cutoff,
            conversation.id,
        )
        return

    conversation.summary = summary
    conversation.summary_through_sequence = through
    conversation.summary_updated_at = datetime.now(UTC)
    conversation.updated_at = datetime.now(UTC)
    await session.commit()


def _select_messages_for_budget(
    messages: Sequence[Message], previous_summary: str
) -> list[Message]:
    budget = (
        MAX_SUMMARY_INPUT_CHARS
        - len(previous_summary)
        - len(SUMMARY_SYSTEM_PROMPT)
        - SUMMARY_PROMPT_RESERVE_CHARS
    )
    if budget <= 0:
        return []

    selected: list[Message] = []
    for item in messages:
        line = _format_message(item)
        if len(line) > budget:
            break
        selected.append(item)
        budget -= len(line)
    return selected


def _build_summary_prompt(previous_summary: str, messages: Sequence[Message]) -> str:
    parts: list[str] = []
    if previous_summary:
        parts.append(f"Previous summary:\n{previous_summary}")
    parts.append("New messages:\n" + "\n".join(_format_message(item) for item in messages))
    return "\n\n".join(parts)


def _format_message(item: Message) -> str:
    role = "User" if item.role is MessageRole.user else "Assistant"
    return f"{role}: {item.content}"
