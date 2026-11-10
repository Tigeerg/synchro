from __future__ import annotations

import logging
import math
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.models.chat import CONVERSATION_MODE_FLOW, Conversation, Message, MessageRole
from app.models.user import User
from app.services.ai.base import ChatProvider, ProviderError, ProviderMessage

logger = logging.getLogger(__name__)

# Structured summary sections (Step 2.7.4, contract §Подход). The summarizer must
# emit exactly these headings inside the summary body so the next context turn can
# swallow the compacted history without re-reading the raw messages.
SUMMARY_SECTIONS = (
    "## Цель\n## Требования\n## Решения\n## Сделано\n## В работе\n## Блокеры\n"
    "## Следующие шаги\n## Важные файлы"
)
COMPACTION_SYSTEM_PROMPT = (
    "You are a context-summarizer inside Synchro. Compose a compact, incremental "
    "summary in the same language as the dialogue (Russian unless the chat uses "
    "another language). Structure it with these exact headings:\n"
    f"{SUMMARY_SECTIONS}\n"
    "Preserve decisions, facts, names, preferences, open questions, the current task "
    "and which files matter. Keep it lossless of intent but shorter than the source."
)

# Substrings that indicate a provider rejected the request because the input
# overflowed the model's context window. Matched case-insensitively; used only to
# decide the one-shot "too long" recovery, never to classify other errors.
CONTEXT_LENGTH_MARKERS = (
    "context length",
    "maximum context",
    "too long",
    "too many tokens",
    "context window",
    "input token limit",
    "128000",
    "token limit exceeded",
)


def _tokens(chars: int) -> int:
    """Deterministic char-based token estimate, matching the context indicator."""
    return math.ceil(chars / 4)


def should_compact(used_tokens: int, limit_tokens: int, settings: Settings) -> bool:
    """Whether the estimated used tokens have crossed the compaction threshold.

    The free buffer is ``max(limit * ratio, min_tokens)``; we compact once the used
    context is about to consume the buffer, so the reply still has headroom and the
    provider does not reject the request as "too long".
    """
    if limit_tokens <= 0:
        return False
    buffer = max(
        limit_tokens * settings.context_buffer_ratio,
        settings.context_buffer_min_tokens,
    )
    threshold = limit_tokens - buffer
    return used_tokens >= threshold


def is_context_length_error(text: str | None) -> bool:
    """Match provider errors that mean "request exceeds the context window"."""
    if not text:
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in CONTEXT_LENGTH_MARKERS)


async def compact_conversation(
    database: Database,
    provider: ChatProvider,
    settings: Settings,
    conversation_id: uuid.UUID,
    *,
    force: bool = False,
) -> bool:
    """Fold older messages into a structured summary (OpenCode-style compaction).

    Standard chats only: Flow chats own their history compression and are skipped.
    The most recent messages (fits ``compaction_keep_tokens``) stay verbatim; older
    messages since the last checkpoint are summarized INCREMENTALLY into the existing
    ``conversation.summary``. The cutoff ``summary_through_sequence`` is advanced only
    on a clean, non-empty, non-truncated summary, so a bad summarizer never hides
    history. Any failure returns ``False`` without touching the conversation.
    """
    async with database.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None:
            return False
        if conversation.mode == CONVERSATION_MODE_FLOW:
            # The Flow pipeline distils notes itself; resurrecting raw messages
            # into a summary would reintroduce history Flow deliberately dropped.
            return False

        older = await _older_messages_to_summarize(session, conversation, settings, force=force)
        if not older:
            return False
        cutoff = older[-1].sequence

        try:
            advanced = await _fold_into_summary(session, provider, conversation, settings, older)
        except Exception:
            logger.exception("context compaction failed for conversation %s", conversation_id)
            return False
        if not advanced:
            return False

        conversation.summary_through_sequence = cutoff
        conversation.summary_updated_at = datetime.now(UTC)
        conversation.updated_at = datetime.now(UTC)
        await session.commit()
        return True


async def _older_messages_to_summarize(
    session: AsyncSession,
    conversation: Conversation,
    settings: Settings,
    *,
    force: bool,
) -> list[Message]:
    """Return the messages since the last checkpoint up to the compaction cutoff.

    Keeps the most recent messages whose cumulative estimated tokens fit within
    ``compaction_keep_tokens``; the oldest kept message minus one is the cutoff.
    Only messages strictly newer than ``summary_through_sequence`` are returned
    (incremental), so repeated compactions never re-summarize already-folded history.
    """
    messages = list(
        await session.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.branch_id.is_(None),
            )
            .order_by(Message.sequence.asc())
        )
    )
    if not messages:
        return []

    budget = settings.compaction_keep_tokens
    kept_seq: int | None = None
    used = 0
    for item in reversed(messages):
        token_count = _tokens(len(item.content))
        if used + token_count > budget:
            break
        kept_seq = item.sequence
        used += token_count

    # Always keep at least the most recent message (the current turn can be large);
    # otherwise a single huge message would collapse all history into the summary.
    if kept_seq is None:
        kept_seq = messages[-1].sequence

    cutoff = kept_seq - 1
    if cutoff <= conversation.summary_through_sequence and not force:
        return []

    return list(
        await session.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.branch_id.is_(None),
                Message.sequence > conversation.summary_through_sequence,
                Message.sequence <= cutoff,
            )
            .order_by(Message.sequence.asc())
        )
    )


async def _fold_into_summary(
    session: AsyncSession,
    provider: ChatProvider,
    conversation: Conversation,
    settings: Settings,
    older: list[Message],
) -> bool:
    """Summarize the new older messages into the existing summary in one pass.

    Token-economical: the prompt carries only the previous summary (if any) plus the
    new older messages since the last checkpoint — recent messages stay verbatim in
    the context and are never duplicated into the summarizer input. Spent tokens are
    metered into the conversation and the owning user even when the result is unusable,
    because the provider was already paid; the cutoff is advanced only on success.
    """
    prior = conversation.summary or ""
    model = _summary_model(settings, conversation)
    prompt = _build_summary_prompt(prior, older)

    try:
        result = await provider.complete(
            [
                ProviderMessage(role="system", content=COMPACTION_SYSTEM_PROMPT),
                ProviderMessage(role="user", content=prompt),
            ],
            model,
        )
    except ProviderError:
        logger.warning(
            "context compaction provider failed for conversation %s",
            conversation.id,
            exc_info=True,
        )
        return False

    conversation.summary_input_tokens += result.input_tokens
    conversation.summary_output_tokens += result.output_tokens
    conversation.summary_cost_rub += _decimal(result.cost_rub)
    owner = await session.get(User, conversation.user_id)
    if owner is not None:
        owner.total_input_tokens += result.input_tokens
        owner.total_output_tokens += result.output_tokens
        owner.total_cost_rub += _decimal(result.cost_rub)
    await session.commit()

    if result.finish_reason in {"length", "max_tokens"}:
        logger.warning(
            "context compaction summarizer truncated; cutoff unchanged conversation=%s",
            conversation.id,
        )
        return False

    new_summary = result.text.strip()
    if not new_summary:
        logger.warning(
            "context compaction returned empty summary for conversation %s",
            conversation.id,
        )
        return False

    conversation.summary = new_summary
    return True


def _build_summary_prompt(prior_summary: str, older: list[Message]) -> str:
    parts: list[str] = []
    if prior_summary:
        parts.append(f"Previous summary:\n{prior_summary}")
    parts.append(
        "New messages to incorporate (they come after the previous summary):\n"
        + "\n".join(_format_message(item) for item in older)
    )
    return "\n\n".join(parts)


def _format_message(item: Message) -> str:
    role = "User" if item.role is MessageRole.user else "Assistant"
    return f"{role}: {item.content}"


def _summary_model(settings: Settings, conversation: Conversation) -> str:
    """Choose the summarizer model: compaction_model when resolvable, else the chat's.

    ``compaction_model`` is honoured only when it is a known platform model (the
    chat provider is not reselected here). An unknown/unavailable name silently
    falls back to the chat's own model, so a typo never breaks chats (operator
    note: set compaction_model to a model present in SYNCHRO_AVAILABLE_MODELS).
    """
    if settings.compaction_model and settings.compaction_model in settings.model_list:
        return settings.compaction_model
    return conversation.model


def _decimal(value: float) -> Decimal:
    return Decimal(str(round(value, 6)))
