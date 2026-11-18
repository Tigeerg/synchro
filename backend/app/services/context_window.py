from __future__ import annotations

import math
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, resolve_context_window
from app.models.chat import Conversation
from app.services.chat import build_attachments_context, build_project_rules_context
from app.services.memory import build_context
from app.services.provider_resolution import resolve_conversation_profile

# Fixed shape of the reported per-part breakdown (Step 2.6.8). "system" is the
# conversation system prompt, "memory" is the Flow notes/style block or the
# rolling summary, "recent" is the in-window message history, and attachments/
# rules come from their own context builders.
CONTEXT_PART_KEYS: tuple[str, ...] = ("system", "memory", "recent", "attachments", "rules")


@dataclass(frozen=True)
class ContextEstimate:
    model: str
    used_tokens: int
    limit_tokens: int
    percent: float
    parts: dict[str, int]


def _tokens(chars: int) -> int:
    """Deterministic token estimate without a network call: ceil(chars / 4)."""
    return math.ceil(chars / 4)


async def estimate_conversation_context(
    session: AsyncSession,
    conversation: Conversation,
    settings: Settings,
) -> ContextEstimate:
    """Reuse the real context builders to estimate tokens for the next turn.

    The user-facing builders are not modified; we call them and count the chars
    of what they would actually send, split into the contract's fixed parts.
    ``conversation.model`` is the effective model (prepare_chat validates and
    stores it), so the limit is derived from it.
    """
    messages = await build_context(session, conversation, settings)
    system_chars = 0
    memory_chars = 0
    recent_chars = 0
    for index, message in enumerate(messages):
        content = message.content
        if message.role != "system":
            recent_chars += len(content)
        elif index == 0:
            # build_context always starts with the conversation system prompt.
            system_chars += len(content)
        else:
            memory_chars += len(content)
    attachments_chars = len(await build_attachments_context(session, conversation, settings))
    rules_chars = len(await build_project_rules_context(session, conversation, settings))

    parts = {
        "system": _tokens(system_chars),
        "memory": _tokens(memory_chars),
        "recent": _tokens(recent_chars),
        "attachments": _tokens(attachments_chars),
        "rules": _tokens(rules_chars),
    }
    # A brand-new chat (no loaded history, notes, summary) reports an empty window
    # rather than the always-present system prompt (contract acceptance: empty chat
    # -> used_tokens 0).
    if recent_chars == 0 and memory_chars == 0:
        parts = {key: 0 for key in CONTEXT_PART_KEYS}
        used_tokens = 0
    else:
        used_tokens = sum(parts.values())

    limit_tokens = await _resolved_limit(session, conversation, settings)
    percent = round(used_tokens / limit_tokens * 100, 1) if used_tokens else 0.0
    return ContextEstimate(
        model=conversation.model,
        used_tokens=used_tokens,
        limit_tokens=limit_tokens,
        percent=percent,
        parts=parts,
    )


async def _resolved_limit(
    session: AsyncSession,
    conversation: Conversation,
    settings: Settings,
) -> int:
    """Profile-aware context limit for the conversation's effective model.

    Prefers the conversation's provider profile (Step 2.6.8 §6.3): its exact
    ``model_context_windows`` override the global defaults. Fallback to global
    resolution when the profile cannot be resolved (never raises).
    """
    try:
        profile = await resolve_conversation_profile(session, conversation)
    except Exception:
        profile = None
    limit = resolve_context_window(settings, profile, conversation.model)
    if limit == settings.default_context_window:
        # Unknown model: fall back to the public models.dev catalog (best effort).
        from app.services.models_catalog import model_limits

        try:
            dev = await model_limits(conversation.model)
        except Exception:  # noqa: BLE001 - catalog is best-effort
            dev = None
        if dev is not None and dev.context:
            return dev.context
    return limit
