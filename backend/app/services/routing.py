"""Complexity-based model routing for the literal "auto" chat model (11a).

Pure functions, no DB: classify the current turn into ``cheap`` or ``strong``
and resolve the concrete model inside the provider scope's allowed models.
The reason code is returned so the caller can persist/log/show the decision.
Cheap->strong escalation fallback is part of the decision (stage 9a); the "Auto"
UI option and persistent "auto" conversations are stage 9b.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from app.core.config import Settings

TaskClass = Literal["cheap", "strong"]

# Block code (```) or code-like inline fragments. The ordered priority is:
# research_mode -> plan_mode -> long_message -> has_attachments -> code_block.
_CODE_MARKERS = ("```", "def ", "SELECT ", '{"')


@dataclass(frozen=True)
class RouteDecision:
    """The concrete routed model plus the classification that chose it."""

    model: str
    task_class: TaskClass
    reason: str
    # For a cheap turn: the valid strong model to escalate to if the cheap
    # provider fails before producing content. None for strong turns.
    fallback_model: str | None = None


def _has_code_signal(content: str) -> bool:
    return any(marker in content for marker in _CODE_MARKERS)


def classify_task(
    conversation: Any,
    content: str,
    *,
    has_attachments: bool,
    settings: Settings,
) -> tuple[TaskClass, str]:
    """Classify one turn into (``cheap`` | ``strong``, reason code).

    The rules are intentionally a short, ordered check; tests pin the priority
    so a change to the order is explicit.
    """
    text = content or ""
    if bool(getattr(conversation, "research_mode", False)):
        return "strong", "research_mode"
    if bool(getattr(conversation, "plan_mode", False)):
        return "strong", "plan_mode"
    if len(text) > settings.routing_long_chars:
        return "strong", "long_message"
    if has_attachments:
        return "strong", "has_attachments"
    if _has_code_signal(text):
        return "strong", "code_block"
    return "cheap", "default_cheap"


def _is_allowed(model: str | None, allowed_models: Sequence[str] | None) -> bool:
    # "auto" is a routing alias, never a concrete provider model choice.
    if not model or model == "auto":
        return False
    return allowed_models is None or model in allowed_models


def auto_model_allowed(
    settings: Settings,
    allowed_models: Sequence[str] | None = None,
    default_model: str | None = None,
) -> bool:
    """Whether a chat scope may persist the literal ``"auto"`` model.

    Requires routing to be enabled and a valid concrete strong model to resolve
    for the scope: non-empty, never ``"auto"``, and inside ``allowed_models``
    when that set is provided. With ``allowed_models=None`` any non-empty
    configured strong/default/model-list id is enough.
    """
    if settings is None or not settings.auto_routing:
        return False
    resolved_default = default_model if default_model is not None else settings.default_model
    candidates: list[str | None] = [settings.routing_strong_model, resolved_default]
    if allowed_models is None:
        candidates.extend(settings.model_list)
    return any(_is_allowed(candidate, allowed_models) for candidate in candidates)


def route_model(
    requested_model: str,
    allowed_models: Sequence[str] | None = None,
    default_model: str | None = None,
    conversation: Any = None,
    content: str = "",
    has_attachments: bool = False,
    settings: Settings | None = None,
) -> RouteDecision | None:
    """Resolve the concrete model for ``requested_model == "auto"``.

    Returns ``None`` when routing is disabled or the requested model is not the
    literal ``"auto"`` (the caller keeps its previous behaviour). Never returns a
    model outside ``allowed_models`` when that list is provided.
    """
    if settings is None or not settings.auto_routing or requested_model != "auto":
        return None
    task_class, reason = classify_task(
        conversation,
        content,
        has_attachments=has_attachments,
        settings=settings,
    )

    strong_candidates = (
        settings.routing_strong_model,
        default_model,
        *(allowed_models or ()),
        getattr(conversation, "model", None),
    )
    strong = next(
        (candidate for candidate in strong_candidates if _is_allowed(candidate, allowed_models)),
        None,
    )
    if strong is None:
        return None

    if task_class == "strong":
        selected = strong
    else:
        cheap = settings.routing_cheap_model
        selected = cheap if _is_allowed(cheap, allowed_models) else strong
    return RouteDecision(
        model=selected,
        task_class=task_class,
        reason=reason,
        fallback_model=strong if task_class == "cheap" else None,
    )


# Alternative name kept for callers/tests that prefer a verb-style helper.
choose_model = route_model
