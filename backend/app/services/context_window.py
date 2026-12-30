from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, resolve_configured_context_window
from app.models.chat import Conversation
from app.services.chat import build_attachments_context, build_project_rules_context
from app.services.memory import build_context
from app.services.provider_resolution import resolve_conversation_profile
from app.services.token_estimate import estimate_tokens

# Fixed shape of the reported per-part breakdown (Step 2.6.8). "system" is the
# conversation system prompt, "memory" is the Flow notes/style block or rolling
# summary, "recent" is the in-window message history, and attachments/rules
# come from their own context builders (rules also include the code-mode
# repository map). Synchro-only prompt overlays were removed from the plain chat
# path in 2.8.0, so the estimate must not count them anymore.
CONTEXT_PART_KEYS: tuple[str, ...] = ("system", "memory", "recent", "attachments", "rules")


@dataclass(frozen=True)
class ContextEstimate:
    model: str
    used_tokens: int
    limit_tokens: int
    percent: float
    parts: dict[str, int]


def _tokens_text(text: str) -> int:
    """Language-aware deterministic token estimate (see services.token_estimate)."""
    return estimate_tokens(text)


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
    system_parts: list[str] = []
    memory_parts: list[str] = []
    recent_parts: list[str] = []
    for index, message in enumerate(messages):
        content = message.content
        if message.role != "system":
            recent_parts.append(content)
        elif index == 0:
            # build_context always starts with the conversation system prompt.
            system_parts.append(content)
        else:
            memory_parts.append(content)
    attachments_text = await build_attachments_context(session, conversation, settings)
    rules_text = await build_project_rules_context(session, conversation, settings)
    try:
        from app.services.repo_map import build_repo_map_context

        repo_map_text = await build_repo_map_context(session, settings, conversation)
        if repo_map_text:
            rules_text = f"{rules_text}\n{repo_map_text}" if rules_text else repo_map_text
    except Exception:  # noqa: BLE001 - repo map is an optional aid
        pass

    parts = {
        "system": sum(_tokens_text(text) for text in system_parts),
        "memory": sum(_tokens_text(text) for text in memory_parts),
        "recent": sum(_tokens_text(text) for text in recent_parts),
        "attachments": _tokens_text(attachments_text) if attachments_text else 0,
        "rules": _tokens_text(rules_text) if rules_text else 0,
    }
    # A brand-new chat (no loaded history, notes, summary) reports an empty window
    # rather than the always-present system prompt (contract acceptance: empty chat
    # -> used_tokens 0).
    if not recent_parts and not memory_parts:
        parts = {key: 0 for key in CONTEXT_PART_KEYS}
        used_tokens = 0
    else:
        used_tokens = sum(parts.values())

    limit_tokens = await resolve_conversation_context_limit(session, conversation, settings)
    percent = (
        round(used_tokens / limit_tokens * 100, 1) if used_tokens and limit_tokens > 0 else 0.0
    )
    return ContextEstimate(
        model=conversation.model,
        used_tokens=used_tokens,
        limit_tokens=limit_tokens,
        percent=percent,
        parts=parts,
    )


async def resolve_context_limit(settings: Settings, profile: object | None, model: str) -> int:
    """Resolve the context window for one model: profile → global → models.dev → default.

    Uses configured sources first; only when neither the provider profile nor the
    global ``model_context_windows`` matched does it consult the cached models.dev
    catalog (best effort). ``default_context_window`` is the final safe fallback.
    """
    configured = resolve_configured_context_window(settings, profile, model)
    if configured is not None:
        return configured
    from app.services.models_catalog import model_limits

    try:
        dev = await model_limits(model)
    except Exception:  # noqa: BLE001 - catalog is best-effort
        dev = None
    if dev is not None and dev.context and dev.context > 0:
        return dev.context
    return settings.default_context_window


async def resolve_conversation_context_limit(
    session: AsyncSession,
    conversation: Conversation,
    settings: Settings,
) -> int:
    """Single context-window resolver for indicators and auto-compaction.

    Prefers the conversation's provider profile (Step 2.6.8 §6.3): its exact
    ``model_context_windows`` (from provider discovery or manual setup) win over
    the global config and models.dev. Profile lookup/database/catalog failures
    never raise; resolution falls through to the safe default.
    """
    try:
        profile = await resolve_conversation_profile(session, conversation)
    except Exception:
        profile = None
    return await resolve_context_limit(settings, profile, conversation.model)


async def _resolved_limit(
    session: AsyncSession,
    conversation: Conversation,
    settings: Settings,
) -> int:
    """Backward-compatible alias for the unified conversation limit resolver."""
    return await resolve_conversation_context_limit(session, conversation, settings)
