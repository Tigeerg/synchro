from __future__ import annotations

import asyncio
import base64
import binascii
import csv
import difflib
import hashlib
import logging
import math
import re
import uuid
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from typing import Any

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.loader import get_preset
from app.core.config import Settings, get_settings
from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation
from app.models.user import User

# Shared block-diagram logic lives in diagrams.py (single source of truth).
# These re-aliases keep the historical private names importable from here for
# code/tests that referenced them.
from app.skills.diagrams import (
    layered_layout as _drawio_layers,  # noqa: F401  (backward-compat alias)
)
from app.skills.diagrams import (
    node_role as _drawio_role,  # noqa: F401  (backward-compat alias)
)
from app.skills.diagrams import (
    render_drawio_xml as _render_drawio_xml,
)
from app.skills.diagrams import (
    render_svg_diagram as _render_diagram_svg,
)

logger = logging.getLogger(__name__)


class SkillError(ValueError):
    """A skill received unknown or invalid arguments; safe to show to the model."""


@dataclass(frozen=True)
class SkillContext:
    session: AsyncSession
    user: User
    conversation: Conversation
    # Provider/global settings used to validate model changes. Optional so direct
    # handler calls (tests) can omit it; chat.py always passes it.
    settings: Settings | None = None
    # The tool-call arguments, so generators can honour a shared `folder` option
    # without threading it through every handler signature (BUG-023).
    arguments: dict[str, Any] | None = None


@dataclass(frozen=True)
class SkillResult:
    summary: str
    payload: dict[str, Any] | None = None


SkillHandler = Callable[[SkillContext, dict[str, Any]], Awaitable[SkillResult]]


def _as_object(arguments: object) -> dict[str, Any]:
    if arguments is None:
        return {}
    if not isinstance(arguments, dict):
        raise SkillError("arguments must be a JSON object")
    return arguments


def _string_arg(
    arguments: dict[str, Any],
    name: str,
    *,
    required: bool = False,
    max_length: int | None = None,
) -> str | None:
    value = arguments.get(name)
    if value is None:
        if required:
            raise SkillError(f"argument '{name}' is required")
        return None
    if not isinstance(value, str):
        raise SkillError(f"argument '{name}' must be a string")
    cleaned = value.strip()
    if not cleaned:
        if required:
            raise SkillError(f"argument '{name}' must not be empty")
        return None
    if max_length is not None and len(cleaned) > max_length:
        raise SkillError(f"argument '{name}' must be at most {max_length} characters")
    return cleaned


def _raw_string_arg(
    arguments: dict[str, Any],
    name: str,
    *,
    required: bool = False,
    allow_empty: bool = False,
    max_length: int | None = None,
) -> str | None:
    """Like ``_string_arg`` but preserves whitespace (precise edits, Stage 5.2)."""
    value = arguments.get(name)
    if value is None:
        if required:
            raise SkillError(f"argument '{name}' is required")
        return None
    if not isinstance(value, str):
        raise SkillError(f"argument '{name}' must be a string")
    if value == "" and not allow_empty:
        if required:
            raise SkillError(f"argument '{name}' must not be empty")
        return None
    if max_length is not None and len(value) > max_length:
        raise SkillError(f"argument '{name}' must be at most {max_length} characters")
    return value


def _int_arg(
    arguments: dict[str, Any],
    name: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    value = arguments.get(name, default)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise SkillError(f"argument '{name}' must be an integer")
    if value < minimum or value > maximum:
        raise SkillError(f"argument '{name}' must be between {minimum} and {maximum}")
    return value


def _optional_int(
    arguments: dict[str, Any], name: str, *, minimum: int, maximum: int
) -> int | None:
    value = arguments.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise SkillError(f"argument '{name}' must be an integer")
    if value < minimum or value > maximum:
        raise SkillError(f"argument '{name}' must be between {minimum} and {maximum}")
    return value


def _bool_arg(arguments: dict[str, Any], name: str, *, required: bool = False) -> bool | None:
    value = arguments.get(name)
    if value is None:
        if required:
            raise SkillError(f"argument '{name}' is required")
        return None
    if not isinstance(value, bool):
        raise SkillError(f"argument '{name}' must be a boolean")
    return value


def _number_arg(
    arguments: dict[str, Any],
    name: str,
    *,
    required: bool = False,
    default: float | None = None,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float | None:
    value = arguments.get(name)
    if value is None:
        if required:
            raise SkillError(f"argument '{name}' is required")
        return default
    # bool is a subclass of int, so reject it explicitly before the numeric check.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SkillError(f"argument '{name}' must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise SkillError(f"argument '{name}' must be a finite number")
    if minimum is not None and number < minimum:
        raise SkillError(f"argument '{name}' must be >= {minimum}")
    if maximum is not None and number > maximum:
        raise SkillError(f"argument '{name}' must be <= {maximum}")
    return number


async def search_history(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    # Imported lazily: app.services.__init__ imports chat, which imports skills,
    # so a module-level import here creates a circular import in fresh processes.
    from app.services.search import search_messages

    data = _as_object(arguments)
    query = _string_arg(data, "query", required=True)
    limit = _int_arg(data, "limit", default=5, minimum=1, maximum=20)

    response = await search_messages(
        context.session,
        context.user,
        query=query or "",
        limit=limit,
    )
    items = [
        {
            "conversation_id": str(hit.conversation_id),
            "title": hit.conversation_title,
            "snippet": hit.snippet,
            "date": hit.created_at.isoformat(),
        }
        for hit in response.items
    ]
    return SkillResult(summary=f"найдено {len(items)}", payload={"items": items})


async def list_project_chats(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    data = _as_object(arguments)
    limit = _int_arg(data, "limit", default=10, minimum=1, maximum=20)

    project_id = context.conversation.project_id
    if project_id is None:
        raise SkillError("conversation does not belong to a project")

    rows = list(
        await context.session.scalars(
            select(Conversation)
            .where(
                Conversation.user_id == context.user.id,
                Conversation.project_id == project_id,
                Conversation.archived.is_(False),
            )
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
        )
    )
    items = [
        {
            "id": str(conversation.id),
            "title": conversation.title,
            "updated_at": conversation.updated_at.isoformat(),
        }
        for conversation in rows
    ]
    return SkillResult(summary=f"найдено {len(items)}", payload={"items": items})


async def get_current_time(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    _as_object(arguments)
    now = datetime.now(UTC)
    timestamp = now.isoformat()
    return SkillResult(
        summary=f"Текущее время: {timestamp} (UTC)",
        payload={"timestamp": timestamp, "timezone": "UTC"},
    )


async def web_search(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    # Imported lazily to keep the service graph acyclic, like other handlers.
    from app.services.web_search import WebSearchError, run_web_search_for_user

    data = _as_object(arguments)
    query = _string_arg(data, "query", required=True)
    limit = _int_arg(data, "limit", default=5, minimum=1, maximum=10)
    settings = context.settings or get_settings()
    user_id = str(context.user.id) if context.user is not None else None
    try:
        results = await run_web_search_for_user(settings, query or "", limit, user_id=user_id)
    except WebSearchError as exc:
        raise SkillError(str(exc)) from exc
    return SkillResult(summary=f"найдено {len(results)}", payload={"items": results})


# --- chat management (Step 2.2 §2.1, always-on) -------------------------------


async def get_chat_settings(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    _as_object(arguments)
    conversation = context.conversation
    payload = {
        "title": conversation.title,
        "model": conversation.model,
        "preset_key": conversation.preset_key,
        "agent_key": conversation.agent_key,
        "project_id": str(conversation.project_id) if conversation.project_id else None,
        "mode": conversation.mode,
        "pinned": conversation.pinned,
        "archived": conversation.archived,
    }
    return SkillResult(summary=f"чат: {conversation.title}", payload=payload)


async def rename_chat(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    data = _as_object(arguments)
    title = _string_arg(data, "title", required=True)
    if len(title) > 200:
        raise SkillError("title must be at most 200 characters")
    context.conversation.title = title
    await context.session.commit()
    return SkillResult(summary=f"заголовок чата: {title}", payload={"title": title})


_PRESET_ALIASES: dict[str, str] = {
    "research": "research_learning",
    "learning": "research_learning",
    "research_and_learning": "research_learning",
    "research_learning": "research_learning",
    "исследование": "research_learning",
    "обучение": "research_learning",
    "исследование_и_обучение": "research_learning",
    "исследование и обучение": "research_learning",
    "учёба": "research_learning",
    "учеба": "research_learning",
    "personal": "personal_assistant",
    "ассистент": "personal_assistant",
    "личный_ассистент": "personal_assistant",
    "бухгалтерия": "accounting",
    "документы": "documents",
    "юристы": "legal",
    "право": "legal",
    "разработка": "software_development",
    "маркетинг": "marketing_sales",
    "продажи": "marketing_sales",
    "найм": "hiring_team",
    "финансы": "personal_finance",
    "инженерия": "engineering_cad",
    "дизайн": "design_visual",
}


def _resolve_preset_key(raw: str) -> str | None:
    """Accept exact keys, localized preset names and common client aliases."""
    from app.catalog.loader import load_presets

    key = (raw or "").strip()
    if get_preset(key) is not None:
        return key
    presets = load_presets()
    lowered = key.casefold()
    for preset in presets:
        if (preset.name or "").casefold() == lowered:
            return preset.key
    alias = _PRESET_ALIASES.get(lowered) or _PRESET_ALIASES.get(re.sub(r"\s+", "_", lowered))
    if alias and get_preset(alias) is not None:
        return alias
    normalized = re.sub(r"[^a-zа-яё0-9]+", "_", lowered).strip("_")
    if normalized:
        for preset in presets:
            if preset.key == normalized:
                return preset.key
            name_norm = re.sub(r"[^a-zа-яё0-9]+", "_", preset.name.casefold()).strip("_")
            if name_norm == normalized:
                return preset.key
    return None


async def set_chat_preset(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.catalog.loader import load_presets

    data = _as_object(arguments)
    key = _string_arg(data, "preset_key", required=True)
    resolved = _resolve_preset_key(key or "")
    if resolved is None:
        available = ", ".join(preset.key for preset in load_presets())
        raise SkillError(f"unknown preset key: {key}. Доступные ключи: {available}")
    context.conversation.preset_key = resolved
    await context.session.commit()
    return SkillResult(summary=f"пресет чата: {resolved}", payload={"preset_key": resolved})


async def set_chat_model(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    # Imported lazily: app.services.* transitively imports chat, which imports
    # this module, so module-level imports here would create a cycle.
    from app.services.conversations import validate_model
    from app.services.provider_resolution import resolve_conversation_profile

    data = _as_object(arguments)
    model = _string_arg(data, "model", required=True)
    settings = context.settings or get_settings()
    profile = await resolve_conversation_profile(context.session, context.conversation)
    allowed = list(profile.models) if profile is not None else None
    try:
        validate_model(settings, model, allowed)
    except Exception as exc:
        raise SkillError(str(exc)) from exc
    if context.conversation.model != model:
        context.conversation.model = model
        await context.session.commit()
    return SkillResult(summary=f"модель чата: {model}", payload={"model": model})


async def set_chat_pinned(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    data = _as_object(arguments)
    pinned = _bool_arg(data, "pinned", required=True)
    context.conversation.pinned = pinned
    await context.session.commit()
    return SkillResult(
        summary="чат закреплён" if pinned else "чат откреплён",
        payload={"pinned": pinned},
    )


async def set_chat_archived(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    data = _as_object(arguments)
    archived = _bool_arg(data, "archived", required=True)
    context.conversation.archived = archived
    await context.session.commit()
    return SkillResult(
        summary="чат архивирован" if archived else "чат разархивирован",
        payload={"archived": archived},
    )


async def list_presets(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    # Imported lazily to mirror the other catalog-aware handlers.
    from app.catalog.loader import load_presets

    _as_object(arguments)
    items = [
        {"key": preset.key, "name": preset.name, "description": preset.description}
        for preset in load_presets()
    ]
    return SkillResult(summary=f"пресетов: {len(items)}", payload={"items": items})


async def list_skills(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """List the skill catalog (keys, names, descriptions) the assistant can use."""
    from app.skills.registry import load_skills

    data = _as_object(arguments)
    tier = _string_arg(data, "tier")  # optional filter: "base" | "pro"
    items = [
        {
            "key": skill.key,
            "name": skill.name,
            "description": skill.description,
            "danger": skill.danger,
            "tier": skill.tier,
        }
        for skill in load_skills()
        if tier is None or skill.tier == tier
    ]
    return SkillResult(summary=f"скиллов: {len(items)}", payload={"items": items})


async def list_models(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services.provider_resolution import resolve_conversation_profile

    _as_object(arguments)
    settings = context.settings or get_settings()
    profile = await resolve_conversation_profile(context.session, context.conversation)
    models = list(profile.models) if profile is not None else list(settings.model_list)
    return SkillResult(
        summary=f"моделей: {len(models)}",
        payload={"models": models, "current": context.conversation.model},
    )


# --- block diagrams (create_diagram) ------------------------------------------
#
# Deterministic, offline SVG generation in the Synchro "house style" (pastel,
# editorial). No network access, no external model calls.

# The SVG is delivered as a real attachment (like doc_generate), not inside the
# tool payload, so it is never subject to the transport's 4000-char result cap.
_CD_EXT = ".svg"
_CD_MIME = "image/svg+xml"
_CD_FALLBACK_NAME = "схема"


def _diagram_svg_filename(title: str) -> str:
    """Collapse a title to one safe path segment with the .svg extension.

    Path separators and control characters are stripped; storage paths are never
    derived from user input beyond this sanitized single segment.
    """
    base = (title or _CD_FALLBACK_NAME).replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = base.replace("/", "").replace("\\", "")
    base = "".join(ch for ch in base if ord(ch) >= 32)
    if not base or base in (".", ".."):
        base = _CD_FALLBACK_NAME
    stem = base.rsplit(".", 1)[0] if "." in base else base
    if not stem:
        stem = _CD_FALLBACK_NAME
    return stem[: (120 - len(_CD_EXT))].rstrip(" .") + _CD_EXT


def _parse_diagram_nodes(
    raw_nodes: object,
    *,
    max_nodes: int,
    max_label_chars: int,
    max_id_chars: int | None = None,
) -> tuple[list[dict[str, object]], set[str]]:
    """Validate and normalise the ``nodes`` argument (shared by diagram skills)."""
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise SkillError("argument 'nodes' is required and must be a non-empty array")
    if len(raw_nodes) > max_nodes:
        raise SkillError(f"nodes must contain at most {max_nodes} items")

    nodes: list[dict[str, object]] = []
    node_ids: set[str] = set()
    for index, raw in enumerate(raw_nodes):
        if not isinstance(raw, dict):
            raise SkillError(f"nodes[{index}] must be an object")
        node_id = _string_arg(raw, "id", required=True)
        if node_id is None:  # pragma: no cover - _string_arg raises for empty
            continue
        if max_id_chars is not None and len(node_id) > max_id_chars:
            raise SkillError(f"node id '{node_id}' must be at most {max_id_chars} characters")
        if node_id in node_ids:
            raise SkillError(f"duplicate node id: '{node_id}'")
        node_ids.add(node_id)
        label = _string_arg(raw, "label", required=True)
        if label is None:  # pragma: no cover - _string_arg raises for empty
            continue
        if len(label) > max_label_chars:
            raise SkillError(f"node '{node_id}' label must be at most {max_label_chars} characters")
        group = _string_arg(raw, "group")
        if group is not None and len(group) > 40:
            raise SkillError(f"node '{node_id}' group must be at most 40 characters")
        entry: dict[str, object] = {"id": node_id, "label": label, "group": group}
        for key in ("x", "y", "w", "h"):
            value = raw.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 5000:
                entry[key] = value
        nodes.append(entry)
    return nodes, node_ids


def _parse_diagram_edges(
    raw_edges: object,
    node_ids: set[str],
    *,
    max_edges: int,
    max_label_chars: int,
) -> list[dict[str, object]]:
    """Validate and normalise the ``edges`` argument (shared by diagram skills)."""
    if not isinstance(raw_edges, list):
        raise SkillError("argument 'edges' must be an array")
    if len(raw_edges) > max_edges:
        raise SkillError(f"edges must contain at most {max_edges} items")

    edges: list[dict[str, object]] = []
    for index, raw in enumerate(raw_edges):
        if not isinstance(raw, dict):
            raise SkillError(f"edges[{index}] must be an object")
        from_id = _string_arg(raw, "from", required=True)
        to_id = _string_arg(raw, "to", required=True)
        if from_id is None or to_id is None:  # pragma: no cover - _string_arg raises
            continue
        if from_id not in node_ids:
            raise SkillError(f"edge {index} references unknown node 'from': '{from_id}'")
        if to_id not in node_ids:
            raise SkillError(f"edge {index} references unknown node 'to': '{to_id}'")
        label = _string_arg(raw, "label")
        if label is not None and len(label) > max_label_chars:
            raise SkillError(f"edge {index} label must be at most {max_label_chars} characters")
        edges.append({"from": from_id, "to": to_id, "label": label})
    return edges


async def create_diagram(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Draw a block diagram as an SVG attachment from a title, nodes and edges."""
    data = _as_object(arguments)
    title = _string_arg(data, "title", required=True)
    if len(title) > 120:
        raise SkillError("title must be at most 120 characters")
    direction = _string_arg(data, "direction") or "vertical"
    if direction not in ("vertical", "horizontal"):
        raise SkillError("direction must be 'vertical' or 'horizontal'")
    # Emit both SVG and .drawio from ONE model so the two files are guaranteed
    # identical (same nodes/edges/geometry, no separate authoring per format).
    raw_formats = data.get("formats")
    formats: list[str] = ["svg"]
    if raw_formats is not None:
        if not isinstance(raw_formats, list) or not raw_formats:
            raise SkillError("formats must be a non-empty array of 'svg'/'drawio'")
        formats = []
        for item in raw_formats:
            if item not in ("svg", "drawio"):
                raise SkillError("formats may contain only 'svg' and 'drawio'")
            if item not in formats:
                formats.append(item)
        if "svg" not in formats:
            formats.insert(0, "svg")

    raw_nodes = data.get("nodes")
    nodes, node_ids = _parse_diagram_nodes(raw_nodes, max_nodes=20, max_label_chars=80)

    raw_edges = data.get("edges") or []
    edges = _parse_diagram_edges(raw_edges, node_ids, max_edges=40, max_label_chars=60)

    svg, width, height = _render_diagram_svg(title, nodes, edges, direction)
    name = _diagram_svg_filename(title)
    attachment = await _store_generated_attachment(context, svg.encode("utf-8"), name, _CD_MIME)
    # Persist the full canonical model (geometry + group + direction) so the
    # diagram endpoints can regen SVG/drawio and round-trip edits.
    from app.services.diagram_roundtrip import normalize_model

    await _persist_diagram_model(
        context,
        attachment,
        normalize_model({"title": title, "direction": direction, "nodes": nodes, "edges": edges}),
    )
    files: list[dict[str, str]] = [{"attachment_id": str(attachment.id), "filename": name}]
    if "drawio" in formats:
        drawio_xml = _render_drawio_xml(title, nodes, edges)
        drawio_name = _drawio_filename(title, None)
        drawio_attachment = await _store_generated_attachment(
            context, drawio_xml.encode("utf-8"), drawio_name, _DIO_MIME
        )
        await _persist_diagram_model(
            context,
            drawio_attachment,
            normalize_model(
                {"title": title, "direction": "vertical", "nodes": nodes, "edges": edges}
            ),
        )
        files.append({"attachment_id": str(drawio_attachment.id), "filename": drawio_name})
    summary = f"Схема «{title}»: {len(nodes)} бл., {len(edges)} связ."
    return SkillResult(
        summary=summary,
        payload={
            "attachment_id": str(attachment.id),
            "filename": name,
            "files": files,
            "width": width,
            "height": height,
            "title": title,
            "nodes": [{"id": n["id"], "label": n["label"]} for n in nodes],
            "edges": [{"from": e["from"], "to": e["to"], "label": e.get("label")} for e in edges],
        },
    )


# --- model-authored SVG (render_svg) -----------------------------------------
#
# Gives the assistant full control over diagram geometry: it authors the SVG
# itself (exact coordinates), we only sanitize it (no scripts, no external refs)
# and store it as an image attachment. This is the "hand-laid" path the generator
# cannot provide. See docs/design/step-3.2-agent-mode-design.md.

_SVG_MAX_CHARS = 200_000
_SVG_FORBIDDEN = (
    "<script",
    "<foreignobject",
    "<style",
    "<iframe",
    "<embed",
    "<object",
    "<image",
    "javascript:",
    "vbscript:",
    "@import",
    "data:",
    "<!--",
    'xlink:href="http',
    "xlink:href='http",
    'xlink:href="//',
    "xlink:href='//",
    'href="http',
    "href='http",
    'href="//',
    "href='//",
)
# Event handlers look like `onload=`, `/onclick=`, ` onmouseover =`; catch them
# regardless of the preceding whitespace/slash so `<svg/onload=...>` is blocked.
_SVG_EVENT_HANDLER = re.compile(r"(?i)(?:^|[\s/])on[a-z]+\s*=")
# `url(...)` is allowed only for same-document paint/gradient refs (`url(#id)`);
# anything else (http(s), data:, javascript:, protocol-relative) is rejected.
_SVG_URL_NONFRAGMENT = re.compile(r"(?i)url\(\s*['\"]?\s*(?!#)")


def _sanitize_svg(svg: str) -> str:
    """Reject SVG that could script or phone home; keep pure vector markup.

    Denylist plus regexes close the holes the plain substring scan left open:
    ``<style>`` blocks (CSS ``url()``/``@import``), event handlers (``on*=``),
    ``data:`` URIs and protocol-relative/absolute external references. Same-
    document ``url(#gradient)`` references stay allowed. HTML comments are
    stripped rather than rejected: they are inert and models add them often
    (``<!-- gridlines -->``), which used to fail otherwise valid charts.
    """
    svg = re.sub(r"<!--.*?-->", "", svg, flags=re.DOTALL)
    low = svg.lower()
    if "<svg" not in low:
        raise SkillError("SVG должен содержать корневой элемент <svg>")
    for token in _SVG_FORBIDDEN:
        if token in low:
            raise SkillError("SVG содержит недопустимый элемент или ссылку")
    if _SVG_EVENT_HANDLER.search(low):
        raise SkillError("SVG содержит недопустимый обработчик события")
    if _SVG_URL_NONFRAGMENT.search(low):
        raise SkillError("SVG содержит внешнюю ссылку")
    return svg


async def render_svg(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Store a model-authored SVG (exact geometry) as an image attachment."""
    data = _as_object(arguments)
    svg = _string_arg(data, "svg", required=True)
    if svg is None:  # pragma: no cover
        raise SkillError("svg is required")
    if len(svg) > _SVG_MAX_CHARS:
        raise SkillError(f"SVG не длиннее {_SVG_MAX_CHARS} символов")
    sanitized = _sanitize_svg(svg)
    title = _string_arg(data, "title") or "схема"
    name = _diagram_svg_filename(title)
    attachment = await _store_generated_attachment(
        context, sanitized.encode("utf-8"), name, _CD_MIME
    )
    return SkillResult(
        summary=f"Схема «{title}» сохранена ({len(sanitized)} символов)",
        payload={"attachment_id": str(attachment.id), "filename": name, "title": title},
    )


# --- generated documents (doc_generate) --------------------------------------
#
# The assistant creates a REAL DOCX/XLSX/PDF file (not chat text) and stores it
# as a downloadable conversation attachment. All formats are built in memory
# from validated input; the bytes land only in the sandboxed workspace storage,
# never at a path derived from user input.

_DG_FORMATS = ("docx", "xlsx", "pdf", "markdown", "html")
_DG_EXT: dict[str, str] = {
    "docx": ".docx",
    "xlsx": ".xlsx",
    "pdf": ".pdf",
    "markdown": ".md",
    "html": ".html",
}
_DG_MIME: dict[str, str] = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "markdown": "text/markdown; charset=utf-8",
    "html": "text/html; charset=utf-8",
}
_DG_MAX_TITLE_CHARS = 200
_DG_MAX_CONTENT_CHARS = 200_000
_DG_MAX_XLSX_ROWS = 2_000
_DG_MAX_XLSX_COLS = 50
# Generated files are capped well below the per-file workspace limit so a single
# tool call can never corner the user's project quota with a huge document.
_DG_MAX_BYTES = 5 * 1024 * 1024
_DG_FALLBACK_NAME = "документ"


def _split_markdown_row(line: str) -> list[str]:
    raw = line.strip()
    if raw.startswith("|"):
        raw = raw[1:]
    if raw.endswith("|"):
        raw = raw[:-1]
    return [cell.strip() for cell in raw.split("|")]


def _is_markdown_separator(line: str) -> bool:
    cells = _split_markdown_row(line)
    return bool(cells) and all(
        re.fullmatch(r":?-{2,}:?", cell.strip()) is not None for cell in cells
    )


def _markdown_table_at(lines: list[str], index: int) -> tuple[list[list[str]], int] | None:
    """Return (rows, next_index) when a GFM pipe table starts at ``index``."""
    if "|" not in lines[index]:
        return None
    if index + 1 >= len(lines) or not _is_markdown_separator(lines[index + 1]):
        return None
    rows = [_split_markdown_row(lines[index])]
    cursor = index + 2
    while cursor < len(lines):
        line = lines[cursor].strip()
        if not line or "|" not in line:
            break
        rows.append(_split_markdown_row(line))
        cursor += 1
    return rows, cursor


def _build_docx(title: str, content: str) -> bytes:
    from docx import Document

    document = Document()
    document.add_heading(title, level=0)
    lines = content.splitlines()
    index = 0
    while index < len(lines):
        raw_line = lines[index]
        line = raw_line.strip()
        if not line:
            index += 1
            continue
        table_data = _markdown_table_at(lines, index)
        if table_data is not None:
            rows, index = table_data
            column_count = max(len(row) for row in rows)
            table = document.add_table(rows=len(rows), cols=column_count)
            table.style = "Table Grid"
            for row_index, row in enumerate(rows):
                for column_index in range(column_count):
                    cell = table.cell(row_index, column_index)
                    cell.text = row[column_index] if column_index < len(row) else ""
                    if row_index == 0:
                        for paragraph in cell.paragraphs:
                            for run in paragraph.runs:
                                run.bold = True
            continue
        if line.startswith(("- ", "* ", "• ")):
            document.add_paragraph(line[2:].strip(), style="List Bullet")
        elif line.startswith("# "):
            document.add_heading(line[2:].strip(), level=1)
        else:
            document.add_paragraph(line)
        index += 1
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


_XLSX_ILLEGAL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _build_xlsx(content: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    delimiter = "\t" if "\t" in content else ","
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Данные"
    header_bold = Font(bold=True)
    first = True
    for raw in csv.reader(content.splitlines(), delimiter=delimiter):
        row = [_XLSX_ILLEGAL_CHARS.sub("", cell.strip()) for cell in raw]
        if not any(row):  # skip blank rows
            continue
        sheet.append(row)
        row_cells = list(sheet[sheet.max_row])
        for cell in row_cells:
            # Text starting with "=" must stay literal data, not become a
            # formula when a table is generated from CSV-like content.
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.data_type = "s"
        if first:
            # Style AFTER appending: indexing an un-appended row would
            # materialize an empty row and skew max_row.
            for cell in row_cells:
                cell.font = header_bold
            first = False
    # Column widths proportional to the widest cell, bounded to a sane range.
    for column in sheet.columns:
        max_len = 0
        for cell in column:
            if cell.value is not None:
                max_len = max(max_len, len(str(cell.value)))
        letter = get_column_letter(column[0].column)
        sheet.column_dimensions[letter].width = min(max(max_len + 2, 10), 60)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _build_pdf(title: str, content: str) -> bytes:
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
    )
    styles = getSampleStyleSheet()
    body = ParagraphStyle("dg-body", parent=styles["BodyText"], spaceAfter=6)
    bullet = ParagraphStyle("dg-bullet", parent=styles["Bullet"], spaceAfter=6)
    story: list[Any] = [Paragraph(escape(title), styles["Title"]), Spacer(1, 8 * mm)]
    lines = content.splitlines()
    index = 0
    while index < len(lines):
        raw_line = lines[index]
        line = raw_line.strip()
        if not line:
            index += 1
            continue
        table_data = _markdown_table_at(lines, index)
        if table_data is not None:
            rows, index = table_data
            column_count = max(len(row) for row in rows)
            data = [
                [
                    Paragraph(escape(row[column] if column < len(row) else ""), body)
                    for column in range(column_count)
                ]
                for row in rows
            ]
            table = Table(data, repeatRows=1)
            table.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story.append(table)
            story.append(Spacer(1, 4 * mm))
            continue
        if line.startswith(("- ", "* ", "• ")):
            story.append(Paragraph(escape("• " + line[2:].strip()), bullet))
        else:
            story.append(Paragraph(escape(line), body))
        index += 1
    document.build(story)
    return buffer.getvalue()


def _build_markdown(title: str, content: str) -> bytes:
    """Render content as a clean Markdown document (UTF-8)."""
    out = [f"# {title}", ""]
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            out.append("")
            continue
        if line.startswith(("- ", "* ", "• ")):
            out.append("- " + line[2:].strip())
        elif line.startswith("## "):
            out.append(line)  # keep an explicit second-level heading
        else:
            # Plain paragraph, or a single "# " heading demoted so it does not
            # collide with the document title (which is an H1).
            out.append(line[2:].strip() if line.startswith("# ") else line)
    while out and out[-1] == "":
        out.pop()
    out.append("")
    return "\n".join(out).encode("utf-8")


def _build_html(title: str, content: str) -> bytes:
    """Wrap content in a self-contained, readable HTML document (UTF-8)."""
    from xml.sax.saxutils import escape

    body: list[str] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("- "):
            if not body or body[-1] != "<ul>":
                body.append("<ul>")
            body.append(f"<li>{escape(line[2:].strip())}</li>")
        elif line.startswith("# "):
            body.append(f"<h1>{escape(line[2:].strip())}</h1>")
        elif line.startswith("## "):
            body.append(f"<h2>{escape(line[2:].strip())}</h2>")
        else:
            if body and body[-1] == "</ul>":
                pass  # already closed
            elif body and body[-1].startswith("<li>"):
                body.append("</ul>")
            body.append(f"<p>{escape(line)}</p>")
    if body and body[-1].startswith("<li>"):
        body.append("</ul>")
    html = (
        '<!DOCTYPE html>\n<html lang="ru">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{escape(title)}</title>\n</head>\n<body>\n"
        f"<h1>{escape(title)}</h1>\n" + "\n".join(body) + "\n</body>\n</html>\n"
    )
    return html.encode("utf-8")


def _check_xlsx_shape(content: str) -> None:
    delimiter = "\t" if "\t" in content else ","
    nonempty = [
        row
        for row in csv.reader(content.splitlines(), delimiter=delimiter)
        if any(cell.strip() for cell in row)
    ]
    if len(nonempty) > _DG_MAX_XLSX_ROWS:
        raise SkillError(f"xlsx содержание превышает лимит в {_DG_MAX_XLSX_ROWS} строк")
    for row in nonempty:
        if len(row) > _DG_MAX_XLSX_COLS:
            raise SkillError(f"xlsx строка превышает лимит в {_DG_MAX_XLSX_COLS} столбцов")


def _verify_generated_file(fmt: str, data: bytes) -> None:
    """Re-open freshly built DOCX/XLSX/PDF bytes and check structural integrity.

    A generated attachment must never be a corrupt archive/PDF that the user
    only discovers when opening it. Each branch re-parses the bytes with the
    same library that reads them later.
    """
    if fmt in ("docx", "xlsx"):
        if len(data) < 4 or data[:2] != b"PK":
            raise SkillError("сгенерированный файл не прошёл проверку целостности")
        try:
            with zipfile.ZipFile(BytesIO(data)) as archive:
                if archive.testzip() is not None:
                    raise SkillError("сгенерированный файл не прошёл проверку целостности")
                required = "word/document.xml" if fmt == "docx" else "xl/workbook.xml"
                if required not in archive.namelist():
                    raise SkillError("сгенерированный файл не прошёл проверку целостности")
        except zipfile.BadZipFile as exc:
            raise SkillError("сгенерированный файл не прошёл проверку целостности") from exc
        if fmt == "docx":
            from docx import Document

            try:
                document = Document(BytesIO(data))
            except Exception as exc:  # noqa: BLE001 - any parse failure is corrupt output
                raise SkillError("сгенерированный документ не открывается") from exc
            if not document.paragraphs and not document.tables:
                raise SkillError("сгенерированный документ пуст")
        else:
            from openpyxl import load_workbook

            try:
                workbook = load_workbook(BytesIO(data), read_only=True)
            except Exception as exc:  # noqa: BLE001 - any parse failure is corrupt output
                raise SkillError("сгенерированная таблица не открывается") from exc
            try:
                sheet = workbook.active
                if sheet is None or sheet.max_row is None or sheet.max_row < 1:
                    raise SkillError("сгенерированная таблица пуста")
            finally:
                workbook.close()
    elif fmt == "pdf":
        if not data.startswith(b"%PDF"):
            raise SkillError("сгенерированный PDF не прошёл проверку целостности")
        from pypdf import PdfReader

        try:
            reader = PdfReader(BytesIO(data))
            pages = len(reader.pages)
        except Exception as exc:  # noqa: BLE001 - any parse failure is corrupt output
            raise SkillError("сгенерированный PDF не открывается") from exc
        if pages < 1:
            raise SkillError("сгенерированный PDF пуст")
    elif not data:
        raise SkillError("сгенерированный файл пуст")


def _safe_filename(title: str, filename: str | None, fmt: str) -> str:
    """Collapse a user-supplied name to one safe path segment with the format's extension.

    Path separators and control characters are stripped; the extension is forced
    to match the chosen format so a content-type never contradicts the bytes.
    """
    base = (filename if filename else title) or _DG_FALLBACK_NAME
    base = base.replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = base.replace("/", "").replace("\\", "")
    base = "".join(ch for ch in base if ord(ch) >= 32)
    if not base or base in (".", ".."):
        base = _DG_FALLBACK_NAME
    ext = _DG_EXT[fmt]
    stem = base.rsplit(".", 1)[0] if "." in base else base
    if not stem:
        stem = _DG_FALLBACK_NAME
    max_stem = _DG_MAX_TITLE_CHARS - len(ext)
    return stem[:max_stem].rstrip(" .") + ext


def _suffixed_filename(name: str, attempt: int) -> str:
    stem, ext = name.rsplit(".", 1)
    return f"{stem} ({attempt + 1}).{ext}"


class _BytesStream:
    """In-memory async-readable stream so create_file's ``await read()`` works."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._offset = 0

    async def read(self, size: int = -1) -> bytes:
        if self._offset >= len(self._data):
            return b""
        if size is None or size < 0:
            chunk = self._data[self._offset :]
        else:
            chunk = self._data[self._offset : self._offset + size]
        self._offset += len(chunk)
        return chunk


async def _drop_previous_generated(
    session: Any,
    user: Any,
    conversation: Any,
    project: Any,
    filename: str,
    settings: Any,
) -> None:
    """Remove an earlier *generated* file with the same name in this chat.

    Only files bound to an assistant message are removed (skill output), so a
    user-uploaded file with the same name is never deleted.
    """
    from sqlalchemy import select

    from app.models.attachment import ConversationAttachment
    from app.models.chat import Message
    from app.models.workspace import WorkspaceFile
    from app.services.attachments import detach_attachment
    from app.services.workspace import current_version_condition, delete_file

    rows = (
        await session.execute(
            select(ConversationAttachment, WorkspaceFile)
            .join(WorkspaceFile, WorkspaceFile.id == ConversationAttachment.file_id)
            .where(
                ConversationAttachment.conversation_id == conversation.id,
                ConversationAttachment.user_id == user.id,
                WorkspaceFile.name == filename,
                current_version_condition(),
            )
        )
    ).all()
    for attachment, file_row in rows:
        # Keep user files: only remove unbound chips or files bound to the
        # assistant's own reply (i.e. previous generated output).
        if attachment.message_id is not None:
            message = await session.get(Message, attachment.message_id)
            if message is not None and str(message.role) != "assistant":
                continue
        try:
            # Checkpoint: keep the previous version so "пересоздай" can be rolled back.
            from app.services.file_versions import snapshot_file

            await snapshot_file(session, settings, file_row, conversation_id=conversation.id)
            await detach_attachment(session, user, conversation, attachment.id)
            await delete_file(session, user, settings, project.id, file_row.id)
        except Exception:  # pragma: no cover - best effort cleanup
            continue


def _clean_folder(value: str | None) -> str | None:
    """Validate a relative folder for generated files (no escape, no drive/`.`).."""
    if not value:
        return None
    parts = [part for part in str(value).replace("\\", "/").split("/") if part]
    if not parts:
        return None
    for part in parts:
        if part in {".", ".."} or ":" in part:
            raise SkillError("недопустимая папка")
    return "/".join(parts)[:200]


async def _store_generated_attachment(
    context: SkillContext,
    data: bytes,
    filename: str,
    mime: str,
    folder: str | None = None,
) -> Any:
    # Generators accept a shared `folder` argument without extra plumbing.
    if folder is None and context.arguments:
        folder = _string_arg(context.arguments, "folder")
    # Lazy imports keep the service graph acyclic (app.services.* imports chat,
    # which imports this module).
    from app.services.attachments import attach_file, get_or_create_attachments_project
    from app.services.errors import ConflictError, PayloadTooLargeError, ValidationError
    from app.services.projects import get_owned_project
    from app.services.workspace import create_file

    session = context.session
    user = context.user
    conversation = context.conversation
    settings = context.settings or get_settings()

    if conversation.project_id is None:
        # A chat without a project hosts attachments under the hidden system
        # project (the same path the upload endpoint serves for projectless chats).
        project = await get_or_create_attachments_project(session, settings, user)
        # Namespace generated files per chat so two chats never collide on the
        # same file name (no "(2)"/"(6)" numbering across chats).
        base = f"chat-{conversation.id}"
        selected_folder = _clean_folder(folder)
        folder = f"{base}/{selected_folder}" if selected_folder else base
    else:
        project = await get_owned_project(session, user, conversation.project_id)
        folder = _clean_folder(folder)

    # De-duplicate repeated generations: if this chat already has a *generated*
    # file with the same name (bound to an assistant message), drop it and its
    # attachment first, so retries replace instead of piling up "(2)"-style copies.
    await _drop_previous_generated(session, user, conversation, project, filename, settings)

    for attempt in range(20):  # disambiguate a repeated filename in the project
        candidate = filename if attempt == 0 else _suffixed_filename(filename, attempt)
        try:
            row = await create_file(
                session, user, project, settings, _BytesStream(data), candidate, mime, folder
            )
        except ConflictError:
            continue  # name taken: retry with a numeric suffix
        except (PayloadTooLargeError, ValidationError) as exc:
            raise SkillError(str(exc)) from exc
        attachment = await attach_file(session, user, conversation, row.id, settings)
        # RAG step 5.3: extract and index generated documents in the background;
        # a scheduling failure must never break file generation.
        try:
            from app.services.workspace_extract import schedule_file_extraction

            await schedule_file_extraction(session, settings, user.id, project.id, row.id)
        except Exception:  # noqa: BLE001 - indexing must never break generation
            pass
        return attachment
    raise SkillError("не удалось создать файл: имя занято")


async def _persist_diagram_model(context: SkillContext, attachment: Any, canonical: dict) -> None:
    """Store the canonical diagram model on the generated file (D2).

    The bytes placed by ``_store_generated_attachment`` are only a render; the
    canonical model is the editable single source of truth served by the diagram
    endpoints. Imported lazily (services -> chat -> skills cycle).
    """
    session = context.session
    user = context.user
    # Direct unit tests call create_diagram with a bare context and a stub store;
    # there is no real row to update, so skip silently.
    if session is None or user is None:
        return
    from app.models.workspace import WorkspaceFile

    row = await session.get(WorkspaceFile, attachment.file_id)
    if row is not None and row.user_id == user.id:
        row.diagram_model = canonical
        await session.commit()


async def doc_generate(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Build a real DOCX/XLSX/PDF file and expose it as a downloadable attachment."""
    data = _as_object(arguments)
    fmt = _string_arg(data, "format", required=True)
    if fmt is not None and fmt not in _DG_FORMATS:
        raise SkillError(f"format должен быть одним из: {', '.join(_DG_FORMATS)}")
    title = _string_arg(data, "title", required=True) or ""
    if len(title) > _DG_MAX_TITLE_CHARS:
        raise SkillError(f"title не длиннее {_DG_MAX_TITLE_CHARS} символов")
    content = _string_arg(data, "content", required=True) or ""
    if len(content) > _DG_MAX_CONTENT_CHARS:
        raise SkillError(f"content превышает лимит в {_DG_MAX_CONTENT_CHARS} символов")
    filename = _string_arg(data, "filename")
    name = _safe_filename(title, filename, fmt)

    if fmt == "xlsx":
        _check_xlsx_shape(content)
        payload_bytes = _build_xlsx(content)
    elif fmt == "docx":
        payload_bytes = _build_docx(title, content)
    elif fmt == "pdf":
        payload_bytes = _build_pdf(title, content)
    elif fmt == "markdown":
        payload_bytes = _build_markdown(title, content)
    else:  # html
        payload_bytes = _build_html(title, content)

    _verify_generated_file(fmt, payload_bytes)

    if len(payload_bytes) > _DG_MAX_BYTES:
        raise SkillError("сгенерированный файл превышает лимит размера")

    attachment = await _store_generated_attachment(context, payload_bytes, name, _DG_MIME[fmt])
    return SkillResult(
        summary=f"Создан файл {name}",
        payload={
            "attachment_id": str(attachment.id),
            "filename": name,
            "format": fmt,
        },
    )


# --- draw.io diagrams (create_drawio, Step 6.1) -------------------------------
#
# The assistant builds a REAL .drawio file (mxGraph XML) from a title, nodes and
# edges. It is stored as a downloadable project file (when the chat belongs to a
# project) or as a chat attachment (like doc_generate), and can be opened/edited
# in draw.io. The bytes are built from validated input only.

_DIO_MIME = "application/vnd.jgraph.mxfile"
_DIO_EXT = ".drawio"
_DIO_MAX_TITLE_CHARS = 120
_DIO_MAX_NODE_CHARS = 120
_DIO_MAX_LABEL_CHARS = 200
_DIO_MAX_NODES = 200
_DIO_MAX_EDGES = 400
_DIO_MAX_EDGE_LABEL_CHARS = 120
# Each generation creates a small, well-formed document; drawing is bounded so a
# single tool call can never fill the user's project quota with a huge file.
_DIO_MAX_BYTES = 1 * 1024 * 1024
_DIO_FALLBACK_NAME = "схема"


def _drawio_filename(title: str, filename: str | None) -> str:
    """Collapse a name to one safe path segment with the .drawio extension."""
    base = (filename if filename else title) or _DIO_FALLBACK_NAME
    base = base.replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = base.replace("/", "").replace("\\", "")
    base = "".join(ch for ch in base if ord(ch) >= 32)
    if not base or base in (".", ".."):
        base = _DIO_FALLBACK_NAME
    stem = base.rsplit(".", 1)[0] if "." in base else base
    if not stem:
        stem = _DIO_FALLBACK_NAME
    return stem[: (_DIO_MAX_TITLE_CHARS - len(_DIO_EXT))].rstrip(" .") + _DIO_EXT


async def create_drawio(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Build a real .drawio (mxGraph XML) diagram and store it as a file."""
    data = _as_object(arguments)
    title = _string_arg(data, "title", required=True)
    if title is None:  # pragma: no cover - _string_arg raises for empty
        title = _DIO_FALLBACK_NAME
    if len(title) > _DIO_MAX_TITLE_CHARS:
        raise SkillError(f"title не длиннее {_DIO_MAX_TITLE_CHARS} символов")

    raw_nodes = data.get("nodes")
    nodes, node_ids = _parse_diagram_nodes(
        raw_nodes,
        max_nodes=_DIO_MAX_NODES,
        max_label_chars=_DIO_MAX_LABEL_CHARS,
        max_id_chars=_DIO_MAX_NODE_CHARS,
    )

    raw_edges = data.get("edges") or []
    edges = _parse_diagram_edges(
        raw_edges, node_ids, max_edges=_DIO_MAX_EDGES, max_label_chars=_DIO_MAX_EDGE_LABEL_CHARS
    )

    payload_bytes = _render_drawio_xml(title, nodes, edges).encode("utf-8")
    if len(payload_bytes) > _DIO_MAX_BYTES:
        raise SkillError("сгенерированная диаграмма превышает лимит размера")

    filename = _string_arg(data, "filename")
    name = _drawio_filename(title, filename)
    attachment = await _store_generated_attachment(context, payload_bytes, name, _DIO_MIME)
    # Persist the canonical model so the diagram endpoints can serve and
    # round-trip this diagram (drawio has no direction concept -> "vertical").
    from app.services.diagram_roundtrip import normalize_model

    await _persist_diagram_model(
        context,
        attachment,
        normalize_model({"title": title, "direction": "vertical", "nodes": nodes, "edges": edges}),
    )
    return SkillResult(
        summary=f"Создана схема {name}",
        payload={
            "attachment_id": str(attachment.id),
            "filename": name,
            "nodes": [{"id": n["id"], "label": n["label"]} for n in nodes],
            "edges": [{"from": e["from"], "to": e["to"], "label": e.get("label")} for e in edges],
        },
    )


# --- python sandbox (run_python, Step 3.2 A1) --------------------------------
#
# The assistant runs a short Python script in an isolated subprocess (see
# app.services.code_sandbox) and receives stdout/stderr/exit-code back in the
# chat, so it can compute/validate and iterate. Confirm-only; the child has a
# scrubbed environment, a temp working dir, rlimits and a timeout.

_RP_MAX_SOURCE_CHARS = 20_000


async def run_python(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Run a short Python script in the isolated sandbox and return its output."""
    from app.services.code_sandbox import SandboxLimits
    from app.services.code_sandbox import run_python as run_in_sandbox

    data = _as_object(arguments)
    code = _string_arg(data, "code", required=True)
    if code is None:  # pragma: no cover - _string_arg raises for empty
        raise SkillError("code is required")
    if len(code) > _RP_MAX_SOURCE_CHARS:
        raise SkillError(f"code не длиннее {_RP_MAX_SOURCE_CHARS} символов")
    timeout_seconds = _int_arg(data, "timeout_seconds", default=5, minimum=1, maximum=30)

    runner_url = context.settings.sandbox_url if context.settings is not None else ""
    result = await asyncio.to_thread(
        run_in_sandbox,
        code,
        SandboxLimits(timeout_seconds=timeout_seconds),
        runner_url=runner_url,
        workspace=_sandbox_workspace(context),
    )
    status = result["status"]
    summary = (
        f"Python ({status}): выход {result['exit_code']}, {result['duration_ms']} мс"
        if status != "timeout"
        else f"Python: таймаут {timeout_seconds} с"
    )
    return SkillResult(summary=summary, payload=result)


def _sandbox_workspace(context: SkillContext) -> str:
    """Per-conversation scratch id for the sandbox filesystem (A4)."""
    conversation = getattr(context, "conversation", None)
    conv_id = getattr(conversation, "id", None)
    return str(conv_id) if conv_id is not None else ""


async def write_file(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Write a file into the chat's sandbox workspace (for run_python to use)."""
    from app.services.code_sandbox import write_workspace_file

    data = _as_object(arguments)
    path = _string_arg(data, "path", required=True)
    if path is None:  # pragma: no cover
        raise SkillError("path is required")
    content = _string_arg(data, "content", required=True)
    if content is None:
        content = ""
    if len(content) > 200_000:
        raise SkillError("содержимое файла слишком большое (максимум 200000 символов)")
    runner_url = context.settings.sandbox_url if context.settings is not None else ""
    result = await asyncio.to_thread(
        write_workspace_file, _sandbox_workspace(context), path, content, runner_url=runner_url
    )
    if result.get("status") != "ok":
        raise SkillError(result.get("error") or "не удалось записать файл")
    return SkillResult(
        summary=f"Записан файл {result.get('path', path)} ({result.get('bytes', 0)} Б)",
        payload={"path": result.get("path", path), "bytes": result.get("bytes", 0)},
    )


async def _conversation_project(context: SkillContext):
    """The project that owns this chat's files (hidden project for projectless chats)."""
    from app.services.attachments import get_or_create_attachments_project
    from app.services.projects import get_owned_project

    conversation = context.conversation
    settings = context.settings or get_settings()
    if conversation.project_id is not None:
        return await get_owned_project(context.session, context.user, conversation.project_id)
    return await get_or_create_attachments_project(context.session, settings, context.user)


def _chat_prefix(context: SkillContext) -> str | None:
    """Internal path prefix for projectless chats (generated/uploaded files live
    under ``chat-<id>/`` in the shared hidden "Вложения" project)."""
    if context.conversation.project_id is not None:
        return None
    return f"chat-{context.conversation.id}"


def _strip_prefix(path: str, prefix: str | None) -> str:
    if prefix and path.startswith(prefix + "/"):
        return path[len(prefix) + 1 :]
    return path


async def _chat_files(context: SkillContext):
    """Files that belong to THIS chat.

    A project chat sees the whole project (shared by design). A projectless chat
    must see only the files attached to this conversation — never other
    projectless chats that share the hidden "Вложения" project (isolation).
    Returns ``(project, rows)``.
    """
    from sqlalchemy import select

    from app.models.attachment import ConversationAttachment
    from app.models.workspace import WorkspaceFile
    from app.services.workspace import current_version_condition, path_starts_with

    project = await _conversation_project(context)
    if context.conversation.project_id is not None:
        rows = (
            await context.session.scalars(
                select(WorkspaceFile)
                .where(
                    WorkspaceFile.project_id == project.id,
                    WorkspaceFile.user_id == context.user.id,
                    current_version_condition(),
                )
                .order_by(WorkspaceFile.sort_order, WorkspaceFile.path)
            )
        ).all()
    else:
        # Use a subquery on file ids instead of JOIN + DISTINCT: WorkspaceFile has
        # a `json` column and PostgreSQL's ``SELECT DISTINCT`` cannot compare the
        # ``json`` type (no equality operator), unlike SQLite in tests (BUG-031).
        # Include every file in this chat's own namespace (``chat-<id>/``) so a
        # detached file stays visible in "Файлы чата" (BUG-028); legacy files
        # attached to the conversation at the project root are included too.
        from sqlalchemy import or_

        prefix = f"chat-{context.conversation.id}/"

        attached_ids = select(ConversationAttachment.file_id).where(
            ConversationAttachment.conversation_id == context.conversation.id,
            ConversationAttachment.user_id == context.user.id,
        )
        rows = (
            await context.session.scalars(
                select(WorkspaceFile)
                .where(
                    WorkspaceFile.user_id == context.user.id,
                    WorkspaceFile.name != ".keep",
                    current_version_condition(),
                    or_(
                        path_starts_with(prefix),
                        WorkspaceFile.id.in_(attached_ids),
                    ),
                )
                .order_by(WorkspaceFile.sort_order, WorkspaceFile.path)
            )
        ).all()
    return project, list(rows)


def _normalize_file_ref(value: str) -> str:
    """Case/slash-insensitive file reference for model-supplied names."""
    cleaned = (value or "").strip().replace("\\", "/").lstrip("/")
    # Models sometimes copy an internal chat-<uuid>/ prefix from another tool.
    cleaned = re.sub(r"^chat-[0-9a-fA-F-]+/", "", cleaned)
    return cleaned.casefold()


async def _find_chat_file(context: SkillContext, target: str):
    """Resolve ``target`` (name or user-facing path) among THIS chat's files.

    Exact matches win; then a case/slash-insensitive fallback compares names,
    relative paths and basenames (34 "файл не найден" tool errors in client
    chats came from plausible filename variants). Returns ``(project, row)``;
    ``row`` is ``None`` when not found.
    """
    project, rows = await _chat_files(context)
    prefix = _chat_prefix(context)
    for row in rows:
        if row.name == target or row.path == target or _strip_prefix(row.path, prefix) == target:
            return project, row
    wanted = _normalize_file_ref(target)
    if not wanted:
        return project, None
    matches: list[tuple[str, Any]] = []
    for row in rows:
        rel = _strip_prefix(row.path, prefix)
        variants = {
            _normalize_file_ref(row.name),
            _normalize_file_ref(rel),
            _normalize_file_ref(row.path),
        }
        basename = _normalize_file_ref(row.name.rsplit("/", 1)[-1])
        if wanted in variants or wanted == basename:
            matches.append((rel, row))
            continue
        if any(
            variant.endswith("/" + wanted) or wanted.endswith("/" + variant) for variant in variants
        ):
            matches.append((rel, row))
    if matches:
        # Prefer the shallowest relative path when the same basename repeats.
        matches.sort(key=lambda item: (item[0].count("/"), len(item[0]), item[0]))
        return project, matches[0][1]
    return project, None


async def _chat_file_missing_message(context: SkillContext, target: str) -> str:
    """Actionable "not found" error listing what actually exists in this chat."""
    project, rows = await _chat_files(context)
    prefix = _chat_prefix(context)
    names = [_strip_prefix(row.path, prefix) for row in rows[:12]]
    if names:
        listed = ", ".join(names)
        more = f" и ещё {len(rows) - len(names)}" if len(rows) > len(names) else ""
        return (
            f"файл не найден: {target}. Доступные файлы: {listed}{more}. "
            "Сверь точное имя (list_files) и повтори."
        )
    return f"файл не найден: {target}. В этом чате пока нет файлов."


async def list_files(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """List the chat/project files (paths) so the model can organise folders."""
    project, rows = await _chat_files(context)
    prefix = _chat_prefix(context)
    items = [
        {
            "name": row.name,
            "path": _strip_prefix(row.path, prefix),
            "size_bytes": row.size_bytes,
            "sha256": row.sha256,
            "extract_status": row.extract_status,
        }
        for row in rows
    ]
    folders = sorted(
        {"/".join(item["path"].split("/")[:-1]) for item in items if "/" in item["path"]}
    )
    return SkillResult(
        summary=f"Файлов: {len(items)}, папок: {len(folders)}",
        payload={"items": items[:200], "folders": folders[:100]},
    )


async def find_files(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Find files by glob pattern among the chat/project files (Stage 5.2)."""
    import fnmatch

    data = _as_object(arguments)
    pattern = (_string_arg(data, "pattern", required=True) or "").lower()
    limit = _int_arg(data, "limit", default=50, minimum=1, maximum=200)
    _project, rows = await _chat_files(context)
    prefix = _chat_prefix(context)
    matches: list[str] = []
    for row in rows:
        rel = _strip_prefix(row.path, prefix)
        if fnmatch.fnmatch(rel.lower(), pattern) or fnmatch.fnmatch(row.name.lower(), pattern):
            matches.append(rel)
    matches.sort()
    return SkillResult(
        summary=f"Найдено файлов: {len(matches)}",
        payload={"items": matches[:limit], "total": len(matches)},
    )


async def search_files(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Search file contents (extracted/anonymized text) with line numbers."""
    data = _as_object(arguments)
    query = _string_arg(data, "query", required=True) or ""
    limit = _int_arg(data, "limit", default=20, minimum=1, maximum=100)
    context_lines = _int_arg(data, "context", default=0, minimum=0, maximum=5)
    needle = query.lower()
    _project, rows = await _chat_files(context)
    prefix = _chat_prefix(context)
    results: list[dict[str, Any]] = []
    for row in rows:
        text = row.anonymized_text or row.extracted_text or ""
        if not text:
            continue
        haystack = text.lower()
        index = haystack.find(needle)
        if index == -1:
            continue
        lines = text.splitlines()
        line_no = text[:index].count("\n") + 1
        start = max(0, line_no - 1 - context_lines)
        end = min(len(lines), line_no + context_lines)
        snippet = "\n".join(lines[start:end])
        results.append(
            {
                "path": _strip_prefix(row.path, prefix),
                "line": line_no,
                "snippet": snippet[:400],
            }
        )
        if len(results) >= limit:
            break
    return SkillResult(summary=f"Совпадений: {len(results)}", payload={"items": results})


async def search_documents(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Lexically search document chunks within the chat/project or all user files."""
    from sqlalchemy import select

    from app.models.workspace import WorkspaceFile
    from app.services.doc_search import extract_terms, search_chunks

    data = _as_object(arguments)
    query = _string_arg(data, "query", required=True, max_length=500) or ""
    file_filter = _string_arg(data, "file", max_length=300)
    scope = _string_arg(data, "scope") or "current"
    if scope not in ("current", "all"):
        raise SkillError("scope должен быть current или all")
    limit = _int_arg(data, "limit", default=5, minimum=1, maximum=10)
    terms = extract_terms(query)
    search_settings = context.settings or get_settings()
    prefix = _chat_prefix(context)
    needle = file_filter.lower() if file_filter else None
    results: list[dict[str, Any]] = []
    if terms:
        if scope == "current":
            _project, rows = await _chat_files(context)
            if needle:
                selected = [
                    row
                    for row in rows
                    if needle in row.name.lower()
                    or needle in _strip_prefix(row.path, prefix).lower()
                ]
            else:
                selected = list(rows)
            file_ids = [row.id for row in selected]
            if file_ids:
                results = await search_chunks(
                    context.session,
                    context.user,
                    query,
                    file_ids=file_ids,
                    limit=limit,
                    settings=search_settings,
                )
        else:
            if needle:
                from app.services.workspace import current_version_condition

                rows_all = (
                    await context.session.scalars(
                        select(WorkspaceFile).where(
                            WorkspaceFile.user_id == context.user.id,
                            current_version_condition(),
                        )
                    )
                ).all()
                matched = [
                    row
                    for row in rows_all
                    if needle in row.name.lower() or needle in row.path.lower()
                ]
                if matched:
                    results = await search_chunks(
                        context.session,
                        context.user,
                        query,
                        file_ids=[row.id for row in matched],
                        limit=limit,
                        settings=search_settings,
                    )
            else:
                results = await search_chunks(
                    context.session,
                    context.user,
                    query,
                    file_ids=None,
                    limit=limit,
                    settings=search_settings,
                )
    items = [
        {
            "path": _strip_prefix(item["path"], prefix),
            "name": item["name"],
            "start_line": item["start_line"],
            "end_line": item["end_line"],
            "text": item["text"],
            "score": item["score"],
        }
        for item in results
    ]
    return SkillResult(
        summary=f"Найдено фрагментов: {len(items)}",
        payload={
            "query": query,
            "terms": terms,
            "scope": scope,
            "items": items,
            "total": len(items),
        },
    )


async def read_lines(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Read a line range with line numbers (Stage 5.2)."""
    data = _as_object(arguments)
    target = _string_arg(data, "path") or _string_arg(data, "name")
    if not target:
        raise SkillError("нужен path или name")
    start = _int_arg(data, "start", default=1, minimum=1, maximum=1_000_000)
    end = _int_arg(data, "end", default=start + 199, minimum=1, maximum=1_000_000)
    if end < start:
        raise SkillError("end должен быть не меньше start")
    _project, row = await _find_chat_file(context, target)
    if row is None:
        # Large tool outputs (fetch_url/web_search) are written to the chat's
        # sandbox workspace under tool-output/...; the model sometimes calls
        # read_lines for them instead of read_file. Fall back to the workspace
        # so both tools can read the offloaded text.
        from app.services.code_sandbox import read_workspace_file

        runner_url = context.settings.sandbox_url if context.settings is not None else ""
        result = await asyncio.to_thread(
            read_workspace_file,
            _sandbox_workspace(context),
            target,
            runner_url=runner_url,
        )
        if result.get("status") == "ok":
            text = str(result.get("content") or "")
            lines = text.splitlines()
            end = min(end, len(lines))
            items = [
                {"line": number, "text": lines[number - 1]} for number in range(start, end + 1)
            ]
            return SkillResult(
                summary=f"{target}: строки {start}–{end} из {len(lines)}",
                payload={"items": items, "total_lines": len(lines), "path": target},
            )
        raise SkillError(await _chat_file_missing_message(context, target))
    text = row.anonymized_text or row.extracted_text or ""
    lines = text.splitlines()
    end = min(end, len(lines))
    items = [{"line": number, "text": lines[number - 1]} for number in range(start, end + 1)]
    return SkillResult(
        summary=f"{target}: строки {start}–{end} из {len(lines)}",
        payload={"items": items, "total_lines": len(lines), "sha256": row.sha256},
    )


async def edit_file(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Precise single-occurrence edit with conflict detection (Stage 5.2).

    ``find`` must occur exactly once; ``expected_sha256`` (from a prior read)
    refuses to clobber a file that changed since. The stored text is refreshed so
    ranged reads and search see the new content.
    """
    from starlette.concurrency import run_in_threadpool

    from app.services.workspace import resolve_file_path

    data = _as_object(arguments)
    target = _string_arg(data, "path") or _string_arg(data, "name")
    if not target:
        raise SkillError("нужен path или name")
    find_text = _raw_string_arg(data, "find", required=True)
    if not find_text:
        raise SkillError("find не может быть пустым")
    replace_text = _raw_string_arg(data, "replace", required=True, allow_empty=True)
    expected_sha = _string_arg(data, "expected_sha256")

    _project, row = await _find_chat_file(context, target)
    if row is None:
        raise SkillError(await _chat_file_missing_message(context, target))
    if expected_sha and expected_sha != row.sha256:
        raise SkillError("файл изменился с момента чтения — перечитайте его и повторите правку")
    settings = context.settings or get_settings()
    disk_path = resolve_file_path(settings, row)
    raw = await run_in_threadpool(disk_path.read_bytes) if disk_path.exists() else b""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillError("файл не является текстовым — правка недоступна") from exc

    occurrences = text.count(find_text)
    if occurrences == 0:
        raise SkillError("строка для замены не найдена")
    if occurrences > 1:
        raise SkillError("строка встречается несколько раз — добавьте больше контекста")
    new_text = text.replace(find_text, replace_text, 1)
    payload = new_text.encode("utf-8")
    if len(payload) > 200_000:
        raise SkillError("файл слишком большой для правки (лимит 200000 байт)")

    def _write() -> None:
        disk_path.write_bytes(payload)

    await run_in_threadpool(_write)
    row.size_bytes = len(payload)
    row.sha256 = hashlib.sha256(payload).hexdigest()
    row.extracted_text = new_text
    row.anonymized_text = None
    row.extract_status = "ready"
    await context.session.commit()
    # RAG step 5.1: refresh document fragments after a text edit; indexing
    # errors are logged inside reindex_file_chunks and never break the edit.
    chunk_count = 0
    try:
        from app.services.doc_chunks import reindex_file_chunks

        chunk_count = await reindex_file_chunks(context.session, context.user.id, row.id)
    except Exception:  # noqa: BLE001 - indexing must not break editing
        chunk_count = 0
    if chunk_count > 0:
        try:
            from app.services.doc_embeddings import schedule_file_embedding

            await schedule_file_embedding(
                context.session,
                settings,
                context.user.id,
                row.id,
            )
        except Exception:  # noqa: BLE001 - embeddings must not break editing
            pass
    prefix = _chat_prefix(context)
    payload: dict[str, Any] = {
        "path": _strip_prefix(row.path, prefix),
        "sha256": row.sha256,
    }
    summary = f"файл «{row.name}» обновлён"
    diagnostics = _code_syntax_diagnostics(row.name, new_text)
    if diagnostics is not None:
        payload["syntax_ok"] = not diagnostics
        if diagnostics:
            payload["diagnostics"] = diagnostics
            summary += _diagnostics_note(diagnostics)
    return SkillResult(summary=summary, payload=payload)


async def create_folder(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Validate a folder path; folders are implicit and appear with the first file."""
    data = _as_object(arguments)
    folder = _clean_folder(_string_arg(data, "folder", required=True))
    if not folder:
        raise SkillError("folder is required")
    return SkillResult(
        summary=f"Папка «{folder}» подготовлена (появится при добавлении файла)",
        payload={"folder": folder},
    )


async def move_file(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Move and/or rename a chat/project file by updating its logical path."""
    from sqlalchemy import select

    from app.models.workspace import WorkspaceFile

    data = _as_object(arguments)
    target = _string_arg(data, "name") or _string_arg(data, "path")
    if not target:
        raise SkillError("name or path is required")
    folder = _clean_folder(_string_arg(data, "folder"))
    new_name = _string_arg(data, "new_name")
    if new_name:
        from app.services.workspace import _clean_filename

        try:
            new_name = _clean_filename(new_name)
        except Exception as exc:  # noqa: BLE001 - surface a friendly skill error
            raise SkillError(f"недопустимое имя файла: {exc}") from exc
    project, row = await _find_chat_file(context, target)
    if row is None:
        raise SkillError(await _chat_file_missing_message(context, target))
    prefix = _chat_prefix(context)
    name = new_name or row.name
    rel = f"{folder}/{name}" if folder else name
    new_path = f"{prefix}/{rel}" if prefix else rel
    if new_path == row.path:
        action = "переименован" if new_name else "уже в «%s»" % (folder or "корне")
        return SkillResult(
            summary=f"Файл {action}", payload={"path": _strip_prefix(row.path, prefix)}
        )
    from app.services.workspace import current_version_condition

    exists = await context.session.scalar(
        select(WorkspaceFile.id).where(
            WorkspaceFile.project_id == project.id,
            WorkspaceFile.path == new_path,
            WorkspaceFile.file_group_id != row.file_group_id,
            current_version_condition(),
        )
    )
    if exists is not None:
        raise SkillError(f"в папке уже есть файл {name}")
    old_display = _strip_prefix(row.path, prefix)
    group_rows = (
        await context.session.scalars(
            select(WorkspaceFile).where(
                WorkspaceFile.project_id == project.id,
                WorkspaceFile.user_id == context.user.id,
                WorkspaceFile.file_group_id == row.file_group_id,
            )
        )
    ).all()
    for version_row in group_rows:
        version_row.path = new_path
        version_row.name = name
    await context.session.commit()
    new_display = _strip_prefix(new_path, prefix)
    return SkillResult(
        summary=f"Файл перемещён: {old_display} → {new_display}",
        payload={"path": new_display, "from": old_display},
    )


# Truncation for file content returned to the model (keeps tool payloads small).
_FILE_READ_MAX_CHARS = 12_000


async def read_chat_file(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Read a chat/project file's anonymised extracted text (or its summary)."""
    data = _as_object(arguments)
    target = _string_arg(data, "name") or _string_arg(data, "path")
    if not target:
        raise SkillError("name or path is required")
    project, row = await _find_chat_file(context, target)
    if row is None:
        raise SkillError(await _chat_file_missing_message(context, target))
    content = row.anonymized_text or row.summary or ""
    source = "anonymized_text" if row.anonymized_text else ("summary" if row.summary else None)
    truncated = len(content) > _FILE_READ_MAX_CHARS
    content = content[:_FILE_READ_MAX_CHARS]
    if not content:
        content = (
            f"Текст не извлечён: extract_status={row.extract_status}, "
            f"summary_status={row.summary_status}"
        )
    return SkillResult(
        summary=f"Файл «{row.path}» ({row.size_bytes} байт)",
        payload={
            "name": row.name,
            "path": row.path,
            "mime": row.mime,
            "size_bytes": row.size_bytes,
            "extract_status": row.extract_status,
            "summary_status": row.summary_status,
            "source": source,
            "truncated": truncated,
            "content": content,
        },
    )


async def delete_file(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Delete a chat/project file (removes storage, attachments follow by FK)."""
    from app.services.workspace import delete_file as delete_workspace_file

    data = _as_object(arguments)
    target = _string_arg(data, "name") or _string_arg(data, "path")
    if not target:
        raise SkillError("name or path is required")
    project, row = await _find_chat_file(context, target)
    if row is None:
        raise SkillError(await _chat_file_missing_message(context, target))
    old_path = row.path
    settings = context.settings or get_settings()
    await delete_workspace_file(context.session, context.user, settings, project.id, row.id)
    return SkillResult(summary=f"Файл удалён: {old_path}", payload={"path": old_path})


# --- spreadsheets (Step 3.5.1 T1/T2) -------------------------------------------

_SHEET_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_SHEET_FALLBACK_NAME = "таблица"


def _sheet_result_filename(name: str | None) -> str:
    """Collapse a supplied name to one safe ``.xlsx`` segment.

    Macro/legacy extensions are rejected; any other extension is replaced with
    ``.xlsx`` so the stored content type always matches the bytes.
    """
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = base.replace("/", "").replace("\\", "")
    base = "".join(ch for ch in base if ord(ch) >= 32)
    if not base or base in {".", ".."}:
        base = _SHEET_FALLBACK_NAME
    lowered = base.lower()
    if lowered.endswith((".xlsm", ".xlsb")):
        raise SkillError("макросы не поддерживаем: результат сохраняется только в .xlsx")
    if lowered.endswith(".xls"):
        raise SkillError("формат .xls не поддерживается — результат сохраняется как .xlsx")
    stem = base.rsplit(".", 1)[0] if "." in base else base
    if not stem:
        stem = _SHEET_FALLBACK_NAME
    return stem[:196].rstrip(" .") + ".xlsx"


async def spreadsheet_read(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Read a sheet/range of an XLSX/CSV file by A1 coordinates (safe, no confirm)."""
    from app.services.spreadsheet import (
        SHEET_MACRO_EXTENSIONS,
        SHEET_MAX_COLS,
        SHEET_MAX_SHEETS,
        SHEET_READ_MAX_CELLS,
        SHEET_READ_MAX_ROWS,
        SHEET_VIEWER_EXTENSIONS,
        SpreadsheetError,
        SpreadsheetTooLargeError,
        sheet_extension,
    )
    from app.services.spreadsheet_runner import (
        SpreadsheetProcessError,
        run_parse_sheet_async,
    )
    from app.services.workspace import resolve_file_path

    data = _as_object(arguments)
    target = _string_arg(data, "file") or _string_arg(data, "path") or _string_arg(data, "name")
    if not target:
        raise SkillError("нужен file — имя или путь таблицы")
    sheet_name = _string_arg(data, "sheet")
    cell_range = _string_arg(data, "range")
    _project, row = await _find_chat_file(context, target)
    if row is None:
        raise SkillError(await _chat_file_missing_message(context, target))
    ext = sheet_extension(row.name)
    if ext in SHEET_MACRO_EXTENSIONS:
        if ext in {".xlsm", ".xlsb"}:
            raise SkillError("макросы не поддерживаем: файл с макросами не читается")
        raise SkillError("формат .xls не поддерживается — сохраните файл как .xlsx")
    if ext not in SHEET_VIEWER_EXTENSIONS:
        raise SkillError("поддерживаются только таблицы .xlsx и .csv")
    settings = context.settings or get_settings()
    disk_path = resolve_file_path(settings, row)
    if not disk_path.is_file():
        raise SkillError("файл не найден")
    try:
        parsed = await run_parse_sheet_async(
            disk_path,
            row.name,
            settings,
            sheet=sheet_name,
            cell_range=cell_range,
            max_sheets=SHEET_MAX_SHEETS,
            max_rows=SHEET_READ_MAX_ROWS,
            max_cols=SHEET_MAX_COLS,
            max_cells=SHEET_READ_MAX_CELLS,
        )
    except SpreadsheetTooLargeError as exc:
        raise SkillError(str(exc)) from exc
    except (SpreadsheetError, SpreadsheetProcessError) as exc:
        raise SkillError(str(exc)) from exc

    sheets = parsed.get("sheets") or []
    selected = sheets[0] if sheets else None
    prefix = _chat_prefix(context)
    payload: dict[str, Any] = {
        "file": _strip_prefix(row.path, prefix),
        "sha256": parsed.get("sha256"),
        "format": parsed.get("format"),
        "sheets": parsed.get("sheet_names") or [item["name"] for item in sheets],
        "sheet": selected["name"] if selected else None,
        "range": cell_range,
        "truncated": bool(parsed.get("truncated")),
    }
    if selected is not None:
        payload.update(
            {
                "rows": selected.get("rows", 0),
                "cols": selected.get("cols", 0),
                "sheet_truncated": bool(selected.get("truncated")),
                "cells": selected.get("cells") or [],
                "merged": selected.get("merged_ranges") or [],
                "comments": selected.get("comments") or [],
            }
        )
    if selected is None:
        summary = f"Таблица «{row.name}»: листов нет"
    else:
        truncated_note = (
            " (обрезано)" if payload.get("truncated") or selected.get("truncated") else ""
        )
        summary = (
            f"Таблица «{row.name}», лист «{selected['name']}»: "
            f"{len(payload.get('cells') or [])} ячеек{truncated_note}"
        )
    return SkillResult(summary=summary, payload=payload)


async def spreadsheet_edit(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Create or edit an XLSX workbook with values/formulas/styles (confirm-gated).

    Editing an existing workbook without a different ``filename`` creates the
    next version of that logical file (same path/group, old versions untouched);
    a different ``filename`` saves a new file, and no source creates a new book.
    """
    from app.services.spreadsheet import (
        SHEET_EDIT_MAX_OPS,
        SpreadsheetError,
        SpreadsheetTooLargeError,
        sheet_extension,
    )
    from app.services.spreadsheet_runner import (
        SpreadsheetProcessError,
        run_edit_sheet_async,
    )
    from app.services.workspace import resolve_file_path

    data = await _confirm_gate(context, _as_object(arguments), "spreadsheet_edit")
    ops = data.get("ops")
    if not isinstance(ops, list) or not ops:
        raise SkillError("ops должен быть непустым массивом операций (1–50)")
    if len(ops) > SHEET_EDIT_MAX_OPS:
        raise SkillError(f"не более {SHEET_EDIT_MAX_OPS} операций за вызов")
    source_target = _string_arg(data, "source")
    source_row = None
    project = None
    if source_target:
        project, source_row = await _find_chat_file(context, source_target)
        if source_row is None:
            raise SkillError(
                "исходный файл не найден. "
                + await _chat_file_missing_message(context, source_target)
            )
        ext = sheet_extension(source_row.name)
        if ext in {".xlsm", ".xlsb"}:
            raise SkillError("макросы не поддерживаем: правка файлов с макросами запрещена")
        if ext != ".xlsx":
            raise SkillError("правка поддерживается только для .xlsx")
    filename_arg = _string_arg(data, "filename")
    folder = _string_arg(data, "folder")
    if source_row is not None and filename_arg is None:
        # Editing without renaming always targets the same logical file.
        result_name = source_row.name
    else:
        result_name = _sheet_result_filename(
            filename_arg or (source_row.name if source_row is not None else None)
        )
    settings = context.settings or get_settings()
    source_path = resolve_file_path(settings, source_row) if source_row is not None else None
    if source_path is not None and not source_path.is_file():
        raise SkillError("исходный файл не найден")
    try:
        payload_bytes, summary_data = await run_edit_sheet_async(
            source_path,
            source_row.name if source_row is not None else None,
            ops,
            settings,
        )
    except (SpreadsheetError, SpreadsheetTooLargeError) as exc:
        raise SkillError(str(exc)) from exc
    except SpreadsheetProcessError as exc:
        raise SkillError(str(exc)) from exc

    from app.models.workspace import WorkspaceFile

    version_edit = source_row is not None and (
        filename_arg is None or result_name == source_row.name
    )
    if version_edit:
        # Explicit edit of the same workbook: a new version in the same group.
        # Never drop/replace the source row: old versions and attachments stay.
        from app.services.attachments import attach_file
        from app.services.errors import (
            ConflictError,
            PayloadTooLargeError,
            ValidationError,
        )
        from app.services.workspace import create_file_version

        assert project is not None  # _find_chat_file always returns the project
        try:
            result_row = await create_file_version(
                context.session,
                context.user,
                project,
                settings,
                source_row,
                _BytesStream(payload_bytes),
                _SHEET_XLSX_MIME,
            )
        except (ConflictError, PayloadTooLargeError, ValidationError) as exc:
            raise SkillError(str(exc)) from exc
        attachment = await attach_file(
            context.session, context.user, context.conversation, result_row.id, settings
        )
        # Keep one visible attachment for the latest version in this turn; older
        # unbound chips from earlier spreadsheet_edit calls are superseded.
        from app.services.attachments import supersede_unbound_version_attachments

        await supersede_unbound_version_attachments(
            context.session, context.user, context.conversation, result_row
        )
        try:
            from app.services.workspace_extract import schedule_file_extraction

            await schedule_file_extraction(
                context.session, settings, context.user.id, project.id, result_row.id
            )
        except Exception:  # noqa: BLE001 - indexing must never break editing
            pass
    else:
        attachment = await _store_generated_attachment(
            context, payload_bytes, result_name, _SHEET_XLSX_MIME, folder
        )
        result_row = await context.session.get(WorkspaceFile, attachment.file_id)

    sheets_summary = summary_data.get("sheets") or []
    if version_edit:
        verb = "Таблица обновлена"
    elif source_row is not None:
        verb = "Таблица сохранена как"
    else:
        verb = "Создана таблица"
    result_version = result_row.version if result_row is not None else 1
    result_group_id = result_row.file_group_id if result_row is not None else None
    result_replaces_id = result_row.replaces_id if result_row is not None else None
    return SkillResult(
        summary=(f"{verb}: {result_name} (v{result_version}, листов: {len(sheets_summary)})"),
        payload={
            "attachment_id": str(attachment.id),
            "filename": result_name,
            "source": source_row.name if source_row is not None else None,
            "sheets": sheets_summary,
            "operations": summary_data.get("operations", len(ops)),
            "size_bytes": summary_data.get("size_bytes", len(payload_bytes)),
            "version": result_version,
            "file_group_id": str(result_group_id) if result_group_id else None,
            "replaces_id": str(result_replaces_id) if result_replaces_id else None,
            "source_version_id": str(source_row.id) if source_row is not None else None,
        },
    )


# --- documents: doc_read / doc_edit (step 2.2.1 extension, 1.82.0) -------------

_DOC_MIME = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
}
_DOC_FALLBACK_NAME = "документ"


def _doc_result_filename(name: str | None, ext: str) -> str:
    """Collapse a supplied name to one safe segment with the source format extension."""
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = base.replace("/", "").replace("\\", "")
    base = "".join(ch for ch in base if ord(ch) >= 32)
    if not base or base in {".", ".."}:
        base = _DOC_FALLBACK_NAME
    lowered = base.lower()
    if lowered.endswith((".docm", ".dotm", ".xlsm", ".xlsb")):
        raise SkillError("макросы не поддерживаем: результат сохраняется только в .docx/.pdf")
    if lowered.endswith((".doc", ".odt", ".rtf")):
        raise SkillError("формат не поддерживается — сохраните документ как .docx")
    stem = base.rsplit(".", 1)[0] if "." in base else base
    if not stem:
        stem = _DOC_FALLBACK_NAME
    return stem[: (255 - len(ext))].rstrip(" .") + ext


async def doc_read(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Read structured DOCX paragraphs/tables or PDF pages from a chat/project file."""
    from app.services.document_runner import (
        DocumentProcessError,
        run_read_document_async,
    )
    from app.services.document_tools import (
        DOC_MAX_PARAGRAPHS,
        DOC_READ_DEFAULT_LIMIT,
        DOC_READ_MAX_LIMIT,
        DocumentTooLargeError,
        DocumentToolError,
        validate_document_extension,
    )
    from app.services.workspace import resolve_file_path

    data = _as_object(arguments)
    target = _string_arg(data, "file") or _string_arg(data, "path") or _string_arg(data, "name")
    if not target:
        raise SkillError("нужен file — имя или путь документа")
    start = _int_arg(data, "start", default=0, minimum=0, maximum=DOC_MAX_PARAGRAPHS)
    limit = _int_arg(
        data, "limit", default=DOC_READ_DEFAULT_LIMIT, minimum=1, maximum=DOC_READ_MAX_LIMIT
    )
    page = _optional_int(data, "page", minimum=1, maximum=1_000_000)
    _project, row = await _find_chat_file(context, target)
    if row is None:
        raise SkillError(await _chat_file_missing_message(context, target))
    try:
        validate_document_extension(row.name)
    except DocumentToolError as exc:
        raise SkillError(str(exc)) from exc
    settings = context.settings or get_settings()
    disk_path = resolve_file_path(settings, row)
    if not disk_path.is_file():
        raise SkillError("файл не найден")
    try:
        parsed = await run_read_document_async(
            disk_path,
            row.name,
            settings,
            start=start,
            limit=limit,
            page=page,
        )
    except (DocumentTooLargeError, DocumentToolError, DocumentProcessError) as exc:
        raise SkillError(str(exc)) from exc
    prefix = _chat_prefix(context)
    payload: dict[str, Any] = {
        "file": _strip_prefix(row.path, prefix),
        **parsed,
    }
    if parsed.get("format") == "docx":
        truncated_note = " (обрезано)" if parsed.get("truncated") else ""
        summary = (
            f"Документ «{row.name}»: абзацев {parsed.get('paragraph_count', 0)}, "
            f"показано {len(parsed.get('paragraphs') or [])}, "
            f"таблиц {len(parsed.get('tables') or [])}{truncated_note}"
        )
    elif page is not None:
        summary = f"PDF «{row.name}», страница {page}: {len(parsed.get('text') or '')} символов"
    else:
        summary = f"PDF «{row.name}»: страниц {parsed.get('page_count', 0)}"
    return SkillResult(summary=summary, payload=payload)


async def doc_edit(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Edit a copy of an existing DOCX/PDF and store a new attachment (confirm)."""
    from app.services.document_runner import DocumentProcessError, run_edit_document_async
    from app.services.document_tools import (
        DOC_EDIT_MAX_OPS,
        DocumentTooLargeError,
        DocumentToolError,
        document_extension,
        validate_document_extension,
    )
    from app.services.workspace import resolve_file_path

    data = await _confirm_gate(context, _as_object(arguments), "doc_edit")
    ops = data.get("ops")
    if not isinstance(ops, list) or not ops:
        raise SkillError("ops должен быть непустым массивом операций (1–50)")
    if len(ops) > DOC_EDIT_MAX_OPS:
        raise SkillError(f"не более {DOC_EDIT_MAX_OPS} операций за вызов")
    source_target = (
        _string_arg(data, "source")
        or _string_arg(data, "file")
        or _string_arg(data, "path")
        or _string_arg(data, "name")
    )
    if not source_target:
        raise SkillError("нужен source — имя или путь существующего документа")
    _project, source_row = await _find_chat_file(context, source_target)
    if source_row is None:
        raise SkillError("исходный файл не найден")
    try:
        ext = validate_document_extension(source_row.name, for_edit=True)
    except DocumentToolError as exc:
        raise SkillError(str(exc)) from exc
    filename_arg = _string_arg(data, "filename")
    folder = _string_arg(data, "folder")
    result_name = _doc_result_filename(filename_arg or source_row.name, ext)
    settings = context.settings or get_settings()
    source_path = resolve_file_path(settings, source_row)
    if not source_path.is_file():
        raise SkillError("исходный файл не найден")

    prepared_ops: list[Any] = []
    if ext == ".pdf":
        for index, op in enumerate(ops, start=1):
            if isinstance(op, dict) and op.get("op", op.get("type")) == "merge_pdf":
                target_file = op.get("file")
                if not isinstance(target_file, str) or not target_file.strip():
                    raise SkillError(f"операция {index}: merge_pdf требует file")
                _project2, extra_row = await _find_chat_file(context, target_file.strip())
                if extra_row is None:
                    raise SkillError(f"операция {index}: файл для объединения не найден")
                extra_ext = document_extension(extra_row.name)
                if extra_ext in {".docm", ".dotm"}:
                    raise SkillError(f"операция {index}: макросы не поддерживаем")
                if extra_ext != ".pdf":
                    raise SkillError(f"операция {index}: merge_pdf принимает только PDF")
                extra_path = resolve_file_path(settings, extra_row)
                if not extra_path.is_file():
                    raise SkillError(f"операция {index}: файл для объединения не найден")
                resolved_op = dict(op)
                resolved_op["resolved_path"] = str(extra_path)
                prepared_ops.append(resolved_op)
            else:
                prepared_ops.append(op)
    else:
        prepared_ops = ops

    try:
        payload_bytes, summary_data = await run_edit_document_async(
            source_path,
            source_row.name,
            prepared_ops,
            settings,
        )
    except (DocumentTooLargeError, DocumentToolError, DocumentProcessError) as exc:
        raise SkillError(str(exc)) from exc
    attachment = await _store_generated_attachment(
        context, payload_bytes, result_name, _DOC_MIME[ext], folder
    )
    if ext == ".docx":
        summary_text = (
            f"Документ обновлён: {result_name} "
            f"(абзацев: {summary_data.get('paragraphs', 0)}, "
            f"замен: {summary_data.get('replacements', 0)})"
        )
    else:
        summary_text = f"PDF обновлён: {result_name} (страниц: {summary_data.get('pages', 0)})"
    return SkillResult(
        summary=summary_text,
        payload={
            "attachment_id": str(attachment.id),
            "filename": result_name,
            "format": ext.lstrip("."),
            "source": source_row.name,
            "operations": len(ops),
            "summary": summary_data,
        },
    )


def _code_syntax_diagnostics(path: str, text: str) -> list[dict[str, Any]] | None:
    """Best-effort syntax diagnostics after a code edit (None = unsupported)."""
    try:
        from app.services.code_diagnostics import diagnose_source

        report = diagnose_source(path, text)
    except Exception:  # noqa: BLE001 - diagnostics must never break an edit
        return None
    if not report.get("supported"):
        return None
    return list(report.get("diagnostics") or [])


def _diagnostics_note(diagnostics: list[dict[str, Any]]) -> str:
    if not diagnostics:
        return ""
    first = diagnostics[0]
    message = str(first.get("message") or "синтаксическая ошибка")
    line = first.get("line", "?")
    extra = f" (и ещё {len(diagnostics) - 1})" if len(diagnostics) > 1 else ""
    return f"; синтаксис: строка {line}: {message}{extra}"


async def apply_diff(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Replace an exact fragment of a sandbox file and report a compact diff.

    Unlike a blind overwrite this requires ``old`` to occur exactly once, so the
    model must give enough context. Returns a unified diff so the change is
    visible in the "Ход выполнения" log.
    """
    from app.services.code_sandbox import read_workspace_file, write_workspace_file

    data = _as_object(arguments)
    path = _string_arg(data, "path", required=True)
    old = _string_arg(data, "old")
    new = _string_arg(data, "new")
    if path is None:  # pragma: no cover
        raise SkillError("path is required")
    if old is None or old == "":
        raise SkillError("old is required (exact fragment to replace)")
    if new is None:
        new = ""
    runner_url = context.settings.sandbox_url if context.settings is not None else ""
    workspace = _sandbox_workspace(context)
    current = await asyncio.to_thread(read_workspace_file, workspace, path, runner_url=runner_url)
    if current.get("status") != "ok":
        raise SkillError(current.get("error") or "не удалось прочитать файл")
    text = str(current.get("content") or "")
    occurrences = text.count(old)
    if occurrences == 0:
        raise SkillError("фрагмент не найден в файле; проверь точный текст (пробелы/отступы)")
    if occurrences > 1:
        raise SkillError(
            f"фрагмент встречается {occurrences} раз; добавь контекста, чтобы он был уникален"
        )
    updated = text.replace(old, new, 1)
    # Shadow checkpoint before applying, so the step can be rolled back (C1).
    from app.services.code_sandbox import create_checkpoint as _checkpoint

    snapshot = await asyncio.to_thread(
        _checkpoint, workspace, f"auto-{uuid.uuid4().hex[:8]}", runner_url=runner_url
    )
    written = await asyncio.to_thread(
        write_workspace_file, workspace, path, updated, runner_url=runner_url
    )
    if written.get("status") != "ok":
        raise SkillError(written.get("error") or "не удалось записать файл")
    diff = "".join(
        difflib.unified_diff(
            text.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            n=2,
        )
    )
    added = sum(
        1 for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")
    )
    removed = sum(
        1 for line in diff.splitlines() if line.startswith("-") and not line.startswith("---")
    )
    payload: dict[str, Any] = {
        "path": path,
        "added": added,
        "removed": removed,
        "diff": diff[:20_000],
        "checkpoint": snapshot.get("name") if snapshot.get("status") == "ok" else None,
    }
    summary = f"Правка применена: {path} (+{added}/-{removed})"
    diagnostics = _code_syntax_diagnostics(path, updated)
    if diagnostics is not None:
        payload["syntax_ok"] = not diagnostics
        if diagnostics:
            payload["diagnostics"] = diagnostics
            summary += _diagnostics_note(diagnostics)
    return SkillResult(summary=summary, payload=payload)


async def create_checkpoint(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Snapshot the chat's sandbox workspace (shadow checkpoint, 3.4 C1)."""
    from app.services.code_sandbox import create_checkpoint as _create

    data = _as_object(arguments)
    name = _string_arg(data, "name") or ""
    runner_url = context.settings.sandbox_url if context.settings is not None else ""
    result = await asyncio.to_thread(
        _create, _sandbox_workspace(context), name, runner_url=runner_url
    )
    if result.get("status") != "ok":
        raise SkillError(result.get("error") or "не удалось создать чекпоинт")
    return SkillResult(
        summary=f"Чекпоинт создан: {result.get('name')} ({result.get('files', 0)} файлов)",
        payload={"name": result.get("name"), "files": result.get("files", 0)},
    )


async def list_checkpoints(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """List shadow checkpoints of the chat's sandbox workspace."""
    from app.services.code_sandbox import list_checkpoints as _list

    runner_url = context.settings.sandbox_url if context.settings is not None else ""
    result = await asyncio.to_thread(_list, _sandbox_workspace(context), runner_url=runner_url)
    if result.get("status") != "ok":
        raise SkillError(result.get("error") or "не удалось получить список чекпоинтов")
    items = result.get("items") or []
    names = [item.get("name") for item in items if isinstance(item, dict)]
    return SkillResult(
        summary=f"Чекпоинтов: {len(names)}",
        payload={"items": names},
    )


async def restore_checkpoint(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Restore the workspace to a saved checkpoint (destructive)."""
    from app.services.code_sandbox import restore_checkpoint as _restore

    data = _as_object(arguments)
    name = _string_arg(data, "name", required=True)
    if name is None:  # pragma: no cover
        raise SkillError("name is required")
    runner_url = context.settings.sandbox_url if context.settings is not None else ""
    result = await asyncio.to_thread(
        _restore, _sandbox_workspace(context), name, runner_url=runner_url
    )
    if result.get("status") != "ok":
        raise SkillError(result.get("error") or "не удалось восстановить чекпоинт")
    return SkillResult(
        summary=f"Восстановлен чекпоинт: {result.get('name')}",
        payload={"name": result.get("name")},
    )


def _run_sandbox_command(context: SkillContext, command: list[str], timeout: int = 20) -> dict:
    from app.services.code_sandbox import run_workspace_command

    runner_url = context.settings.sandbox_url if context.settings is not None else ""
    return run_workspace_command(
        _sandbox_workspace(context), command, runner_url=runner_url, timeout_seconds=timeout
    )


async def git_status(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Show git status and a diff stat for the chat's workspace (3.4 C1)."""
    status = await asyncio.to_thread(_run_sandbox_command, context, ["git", "status", "--short"])
    if status.get("status") == "failed" and "not a git repository" in str(status.get("stderr", "")):
        return SkillResult(
            summary="Это не git-репозиторий (используй git_commit, чтобы инициализировать)",
            payload={"initialized": False},
        )
    diff = await asyncio.to_thread(_run_sandbox_command, context, ["git", "diff", "--stat"])
    combined = (
        (status.get("stdout") or "").strip() + "\n" + (diff.get("stdout") or "").strip()
    ).strip()
    return SkillResult(
        summary="git status получен",
        payload={
            "status": (status.get("stdout") or "").strip()[:10_000],
            "diffstat": (diff.get("stdout") or "").strip()[:10_000],
            "text": combined[:16_000],
            "exit_code": status.get("exit_code"),
        },
    )


async def git_commit(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Initialise (if needed), stage all and commit in the workspace (confirm)."""
    data = _as_object(arguments)
    message = _string_arg(data, "message", required=True)
    if message is None:  # pragma: no cover
        raise SkillError("message is required")
    probe = await asyncio.to_thread(
        _run_sandbox_command, context, ["git", "rev-parse", "--is-inside-work-tree"]
    )
    if probe.get("status") != "ok":
        init = await asyncio.to_thread(_run_sandbox_command, context, ["git", "init"])
        if init.get("status") != "ok":
            raise SkillError(init.get("error") or init.get("stderr") or "git init не удался")
    add = await asyncio.to_thread(_run_sandbox_command, context, ["git", "add", "-A"])
    if add.get("status") not in {"ok"}:
        raise SkillError(add.get("stderr") or "git add не удался")
    commit = await asyncio.to_thread(
        _run_sandbox_command,
        context,
        [
            "git",
            "-c",
            "user.email=synchro@local",
            "-c",
            "user.name=Synchro",
            "commit",
            "-m",
            message,
        ],
    )
    out = ((commit.get("stdout") or "") + (commit.get("stderr") or "")).strip()
    if commit.get("status") != "ok" and "nothing to commit" not in out:
        raise SkillError(out or "git commit не удался")
    return SkillResult(
        summary="Коммит создан" if commit.get("status") == "ok" else "Нечего коммитить",
        payload={"output": out[:4_000]},
    )


async def run_project_tests(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Run the workspace's Python tests with pytest (3.4 C1)."""
    probe = await asyncio.to_thread(_run_sandbox_command, context, ["pytest", "-q"])
    out = ((probe.get("stdout") or "") + (probe.get("stderr") or "")).strip()
    if probe.get("status") == "failed" and "not installed" in str(probe.get("error", "")):
        raise SkillError("pytest не установлен в песочнице")
    return SkillResult(
        summary=("Тесты прошли" if probe.get("status") == "ok" else "Тесты упали / не найдены"),
        payload={"exit_code": probe.get("exit_code"), "output": out[:16_000]},
    )


async def run_project_build(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Run a project build/compile check in the workspace (3.4 C1)."""
    data = _as_object(arguments)
    kind = str(data.get("kind") or "python").strip().lower()
    if kind not in {"python", "npm"}:
        raise SkillError("kind must be 'python' or 'npm'")
    command = (
        ["python", "-m", "compileall", "-q", "."] if kind == "python" else ["npm", "run", "build"]
    )
    probe = await asyncio.to_thread(_run_sandbox_command, context, command, 40)
    out = ((probe.get("stdout") or "") + (probe.get("stderr") or "")).strip()
    if probe.get("status") == "failed" and "не установлена" in str(probe.get("error", "")):
        raise SkillError(probe.get("error") or "команда сборки недоступна")
    return SkillResult(
        summary="Сборка прошла" if probe.get("status") == "ok" else "Сборка упала",
        payload={"kind": kind, "exit_code": probe.get("exit_code"), "output": out[:16_000]},
    )


async def code_diagnostics(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Syntax diagnostics for a sandbox workspace file (Python/JSON)."""
    from app.services.code_diagnostics import diagnose_workspace_text

    data = _as_object(arguments)
    path = _string_arg(data, "path", required=True)
    if path is None:  # pragma: no cover
        raise SkillError("path is required")
    runner_url = context.settings.sandbox_url if context.settings is not None else ""
    report = await asyncio.to_thread(
        diagnose_workspace_text, _sandbox_workspace(context), path, runner_url
    )
    if report.get("error"):
        raise SkillError(str(report["error"]))
    diagnostics = report.get("diagnostics") or []
    if not report.get("supported"):
        return SkillResult(
            summary=f"Диагностика для {path} не поддерживается (поддерживаются .py, .pyi, .json)",
            payload=report,
        )
    if report.get("ok"):
        return SkillResult(summary=f"Синтаксис в порядке: {path}", payload=report)
    first = diagnostics[0] if diagnostics else {}
    return SkillResult(
        summary=(
            f"Найдены ошибки в {path}: {len(diagnostics)} "
            f"(строка {first.get('line', '?')}: {first.get('message', '')})"
        ),
        payload=report,
    )


async def read_file(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Read a file from the chat's sandbox workspace."""
    from app.services.code_sandbox import read_workspace_file

    data = _as_object(arguments)
    path = _string_arg(data, "path", required=True)
    if path is None:  # pragma: no cover
        raise SkillError("path is required")
    runner_url = context.settings.sandbox_url if context.settings is not None else ""
    result = await asyncio.to_thread(
        read_workspace_file, _sandbox_workspace(context), path, runner_url=runner_url
    )
    if result.get("status") != "ok":
        # Models in project/code chats often call read_file for a project file
        # before sandbox_import; fall back to the chat/project file when it
        # exists instead of returning a confusing sandbox 404.
        row = None
        try:
            _project, row = await _find_chat_file(context, path)
        except Exception:  # noqa: BLE001 - fallback must never mask the sandbox error
            row = None
        if row is not None:
            content = row.anonymized_text or row.extracted_text or row.summary or ""
            if not content and context.settings is not None:
                try:
                    from app.services.workspace import resolve_file_path

                    content = resolve_file_path(context.settings, row).read_text(
                        encoding="utf-8", errors="replace"
                    )
                except OSError:
                    content = ""
            if content:
                truncated = len(content) > _FILE_READ_MAX_CHARS
                content = content[:_FILE_READ_MAX_CHARS]
                return SkillResult(
                    summary=(f"Прочитан файл проекта {row.path} ({len(content)} символов)"),
                    payload={
                        "path": row.path,
                        "content": content,
                        "truncated": truncated,
                        "source": "project",
                    },
                )
        raise SkillError(result.get("error") or "не удалось прочитать файл")
    content = result.get("content", "")
    return SkillResult(
        summary=f"Прочитан файл {path} ({len(content)} символов)",
        payload={"path": path, "content": content, "truncated": result.get("truncated", False)},
    )


# --- workspace hydration: project files into the sandbox (E5.1) ---------------
#
# The code-mode agents already run tests/build with run_python/git/apply_diff in
# the chat's sandbox workspace, but that workspace starts empty. This skill fills
# it from the chat's project so the cycle works against the real sources. It only
# reads the project; oversized/binary files are skipped and the sandbox applies
# its own per-file/total quotas.

_SI_MAX_FILES = 200
_SI_MAX_TOTAL_BYTES = 4_000_000
_SI_MAX_FILE_BYTES = 200_000


async def sandbox_import(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Copy the chat's project text files into its sandbox workspace (E5.1)."""
    from app.models.workspace import WorkspaceFile
    from app.services.code_sandbox import write_workspace_file
    from app.services.workspace import (
        FOLDER_MARKER,
        current_version_condition,
        resolve_file_path,
    )

    if context.settings is None:
        raise SkillError("настройки недоступны")
    project_id = getattr(context.conversation, "project_id", None)
    if project_id is None:
        raise SkillError("у чата нет проекта: нечего загружать в песочницу")
    rows = list(
        await context.session.scalars(
            select(WorkspaceFile)
            .where(
                WorkspaceFile.project_id == project_id,
                WorkspaceFile.user_id == context.user.id,
                current_version_condition(),
            )
            .order_by(WorkspaceFile.path)
        )
    )
    runner_url = context.settings.sandbox_url or ""
    workspace = _sandbox_workspace(context)
    imported = 0
    total = 0
    skipped: list[str] = []
    for row in rows:
        if row.name == FOLDER_MARKER:
            continue
        if (
            imported >= _SI_MAX_FILES
            or row.size_bytes > _SI_MAX_FILE_BYTES
            or total + row.size_bytes > _SI_MAX_TOTAL_BYTES
        ):
            skipped.append(row.path)
            continue
        disk = resolve_file_path(context.settings, row)
        if not disk.is_file():
            skipped.append(row.path)
            continue
        try:
            text = disk.read_bytes().decode("utf-8")
        except (UnicodeDecodeError, OSError):
            skipped.append(row.path)
            continue
        result = await asyncio.to_thread(
            write_workspace_file, workspace, row.path, text, runner_url=runner_url
        )
        if result.get("status") != "ok":
            skipped.append(row.path)
            continue
        imported += 1
        total += row.size_bytes
    summary = f"В песочницу загружено файлов: {imported}"
    if skipped:
        summary += f", пропущено: {len(skipped)}"
    return SkillResult(
        summary=summary,
        payload={
            "imported": imported,
            "skipped": skipped[:20],
            "skipped_total": len(skipped),
            "bytes": total,
        },
    )


# `sandbox_export` writes plain UTF-8 text. These extensions are binary
# containers, so a text body must never be written under them (extra guard).
_EXPORT_BINARY_EXTENSIONS = frozenset(
    {
        ".doc",
        ".docx",
        ".docm",
        ".xls",
        ".xlsx",
        ".xlsm",
        ".xlsb",
        ".ppt",
        ".pptx",
        ".pptm",
        ".pdf",
        ".odt",
        ".ods",
        ".odp",
        ".epub",
        ".rtf",
        ".zip",
        ".rar",
        ".7z",
        ".gz",
        ".xz",
        ".bz2",
        ".zst",
        ".tar",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".bmp",
        ".tiff",
        ".ico",
        ".heic",
        ".avif",
        ".psd",
        ".ai",
        ".mp3",
        ".mp4",
        ".wav",
        ".ogg",
        ".webm",
        ".mov",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".exe",
        ".msi",
        ".dmg",
        ".iso",
        ".apk",
        ".ipa",
        ".dll",
        ".so",
        ".dylib",
        ".bin",
        ".pyc",
        ".class",
        ".jar",
        ".sqlite",
        ".db",
    }
)

# Extensions `sandbox_export` may create as plain text (fail-closed: anything not
# listed here can only overwrite an existing file whose bytes decode as UTF-8).
_EXPORT_TEXT_EXTENSIONS = frozenset(
    {
        # Markup / docs
        ".txt",
        ".text",
        ".md",
        ".markdown",
        ".rst",
        ".tex",
        ".bib",
        ".log",
        ".srt",
        ".vtt",
        ".rtf",
        # Data / config
        ".csv",
        ".tsv",
        ".json",
        ".jsonc",
        ".jsonl",
        ".ndjson",
        ".ipynb",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".conf",
        ".env",
        ".properties",
        ".xml",
        ".html",
        ".htm",
        ".xhtml",
        ".css",
        ".scss",
        ".sass",
        ".less",
        ".svg",
        ".graphql",
        ".gql",
        ".proto",
        ".sql",
        ".lock",
        ".sum",
        ".gitignore",
        ".gitattributes",
        ".gitconfig",
        ".dockerignore",
        ".editorconfig",
        ".npmrc",
        ".nvmrc",
        ".prettierrc",
        ".eslintrc",
        ".babelrc",
        ".flake8",
        ".bashrc",
        ".bash_profile",
        ".bash_logout",
        ".zshrc",
        ".zprofile",
        ".profile",
        ".inputrc",
        ".vimrc",
        ".tmux.conf",
        ".envrc",
        ".condarc",
        ".hgrc",
        # Source code
        ".py",
        ".pyi",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".vue",
        ".svelte",
        ".astro",
        ".java",
        ".kt",
        ".kts",
        ".scala",
        ".groovy",
        ".gradle",
        ".c",
        ".h",
        ".cc",
        ".cpp",
        ".cxx",
        ".hpp",
        ".hh",
        ".cs",
        ".go",
        ".rs",
        ".rb",
        ".php",
        ".swift",
        ".dart",
        ".lua",
        ".pl",
        ".r",
        ".jl",
        ".ex",
        ".exs",
        ".erl",
        ".hs",
        ".clj",
        ".fs",
        ".vb",
        ".m",
        ".mm",
        ".asm",
        ".sh",
        ".bash",
        ".zsh",
        ".fish",
        ".ps1",
        ".bat",
        ".cmd",
        ".mk",
        ".cmake",
        ".make",
        ".dockerfile",
    }
)


def _export_extension(path: str) -> str:
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    dot = name.rfind(".")
    if dot == -1:
        # A name without any dot (Makefile, LICENSE, Dockerfile) is text by
        # convention; the binary guard below still refuses known bad names.
        return ""
    return name[dot:].lower()


def _export_is_text_name(path: str) -> bool:
    """Whether a new file may be created as text under this name.

    Fail-closed: only a known text extension, a dotless name, or an ``.env*``
    file is accepted. Case variants and ``.env.local``-style names are covered.
    """
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    if name.startswith(".env"):
        # `.env`/`.env.local`/`.env.production` are text config by convention; the
        # content is always UTF-8, so this cannot corrupt a binary file. Intentional.
        return True
    extension = _export_extension(path)
    return extension == "" or extension in _EXPORT_TEXT_EXTENSIONS


async def sandbox_export(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Write a sandbox file back into the chat's project (E5.1, reverse direction).

    The content is plain UTF-8 text, so the destination must be a text file:
    binary/document extensions (``.docx``, ``.pdf``, images, archives, …) are
    refused, an existing non-text file is never overwritten, and an existing text
    file is only replaced when ``overwrite=true`` is passed (the model should
    prefer a new name). ``target`` (a project path) may differ from the sandbox
    path. Requires confirmation because it writes to the project.
    """
    from starlette.concurrency import run_in_threadpool

    from app.services.code_sandbox import read_workspace_file
    from app.services.workspace import create_file, resolve_file_path

    if context.settings is None:
        raise SkillError("настройки недоступны")
    if context.conversation.project_id is None:
        # Projectless chats share the hidden "Вложения" project across the user's
        # chats; writing there would break chat isolation. Mirrors sandbox_import.
        raise SkillError("у чата нет проекта: некуда сохранять из песочницы")
    data = _as_object(arguments)
    path = _string_arg(data, "path", required=True)
    if path is None:
        raise SkillError("path is required")
    target = _string_arg(data, "target") or path
    overwrite = bool(_bool_arg(data, "overwrite"))
    extension = _export_extension(target)
    if extension in _EXPORT_BINARY_EXTENSIONS:
        # `sandbox_export` writes plain text; naming it `.docx`/`.pdf`/… would
        # produce an unreadable file and, on an existing document, corrupt it.
        raise SkillError(
            f"нельзя записать текстовый результат под расширением «{extension}»: "
            "сохраните под текстовым именем (например .md, .txt или исходный .py)"
        )
    runner_url = context.settings.sandbox_url or ""
    read = await asyncio.to_thread(
        read_workspace_file, _sandbox_workspace(context), path, runner_url=runner_url
    )
    if read.get("status") != "ok":
        raise SkillError(read.get("error") or "файл не найден в песочнице")
    if read.get("truncated"):
        raise SkillError("файл в песочнице слишком большой для экспорта")
    content = read.get("content", "")
    payload = content.encode("utf-8")
    if len(payload) > 200_000:
        raise SkillError("файл слишком большой для проекта (лимит 200000 байт)")

    project, row = await _find_chat_file(context, target)
    if row is not None:
        disk = resolve_file_path(context.settings, row)
        existing = disk.read_bytes() if disk.is_file() else b""
        try:
            existing.decode("utf-8")
        except UnicodeDecodeError:
            # A binary file (document, image, archive): never replace it with text.
            raise SkillError(
                "нельзя перезаписать бинарный файл текстом: "
                "сохраните результат под новым текстовым именем"
            ) from None
        if not overwrite:
            raise SkillError(
                "файл с таким именем уже существует: передайте overwrite=true "
                "или сохраните результат под новым именем"
            )

        def _write() -> None:
            disk.write_bytes(payload)

        await run_in_threadpool(_write)
        row.size_bytes = len(payload)
        row.sha256 = hashlib.sha256(payload).hexdigest()
        row.extracted_text = content
        row.anonymized_text = None
        row.extract_status = "ready"
        row.extract_error = None
        await context.session.commit()
        action = "обновлён"
    else:
        if not _export_is_text_name(target):
            # Fail closed: an unknown extension for a NEW file could be a binary
            # format we do not know, so require a recognised text name.
            raise SkillError(
                f"не удалось определить текстовый формат «{_export_extension(target) or target}»: "
                "сохраните под текстовым именем (например .md, .txt или .py)"
            )
        segments = [part for part in target.replace("\\", "/").split("/") if part]
        if not segments:
            raise SkillError("нужен путь к файлу")
        name = segments[-1]
        folder = "/".join(segments[:-1]) or None
        row = await create_file(
            context.session,
            context.user,
            project,
            context.settings,
            _BytesStream(payload),
            name,
            "text/plain",
            folder,
        )
        action = "создан"
    if action == "создан":
        # RAG step 5.3: a new export is extracted and indexed in the background.
        try:
            from app.services.workspace_extract import schedule_file_extraction

            await schedule_file_extraction(
                context.session,
                context.settings,
                context.user.id,
                project.id,
                row.id,
            )
        except Exception:  # noqa: BLE001 - indexing must never break export
            pass
    else:
        # Overwritten text is already marked ready, so refresh chunks inline
        # (same path as edit_file) instead of re-running extraction.
        chunk_count = 0
        try:
            from app.services.doc_chunks import reindex_file_chunks

            chunk_count = await reindex_file_chunks(context.session, context.user.id, row.id)
        except Exception:  # noqa: BLE001 - indexing must never break export
            chunk_count = 0
        if chunk_count > 0:
            try:
                from app.services.doc_embeddings import schedule_file_embedding

                await schedule_file_embedding(
                    context.session,
                    context.settings,
                    context.user.id,
                    row.id,
                )
            except Exception:  # noqa: BLE001 - embeddings must never break export
                pass
    prefix = _chat_prefix(context)
    payload: dict[str, Any] = {
        "path": _strip_prefix(row.path, prefix),
        "sha256": row.sha256,
        "action": action,
    }
    summary = f"Файл проекта {action}: {_strip_prefix(row.path, prefix)}"
    diagnostics = _code_syntax_diagnostics(row.path, content)
    if diagnostics is not None:
        payload["syntax_ok"] = not diagnostics
        if diagnostics:
            payload["diagnostics"] = diagnostics
            summary += _diagnostics_note(diagnostics)
    return SkillResult(summary=summary, payload=payload)


# --- image generation (generate_image, Idea 1.3) ------------------------------
#
# The assistant asks the chat's provider profile for an image via the OpenAI-
# compatible /images/generations endpoint, then stores the resulting bytes as a
# downloadable conversation attachment (the same sandboxed path as doc_generate).

_IMG_ALLOWED_SIZES = {"256x256", "512x512", "1024x1024", "1024x1792", "1792x1024"}
_IMG_MAX_PROMPT_CHARS = 4000


async def generate_image(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Generate an image and expose it as a downloadable chat attachment."""
    from app.services.ai.images import ImageGenerationError, generate_image_for_conversation

    data = _as_object(arguments)
    prompt = _string_arg(data, "prompt", required=True) or ""
    if len(prompt) > _IMG_MAX_PROMPT_CHARS:
        raise SkillError(f"prompt не длиннее {_IMG_MAX_PROMPT_CHARS} символов")
    size = _string_arg(data, "size") or None
    if size is not None and size not in _IMG_ALLOWED_SIZES:
        raise SkillError(f"size должен быть одним из: {', '.join(sorted(_IMG_ALLOWED_SIZES))}")
    model = _string_arg(data, "model") or None

    settings = context.settings or get_settings()
    try:
        generated = await generate_image_for_conversation(
            context.session,
            settings,
            context.conversation,
            prompt=prompt,
            size=size,
            model=model,
        )
    except ImageGenerationError as exc:
        raise SkillError(str(exc)) from exc

    mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}.get(
        generated.ext, generated.mime
    )
    filename = f"изображение_{generated.model or 'model'}.{generated.ext}"
    filename = _safe_attachment_name(filename)

    attachment = await _store_generated_attachment(context, generated.data, filename, mime)
    return SkillResult(
        summary=f"Создано изображение {filename}",
        payload={
            "attachment_id": str(attachment.id),
            "filename": filename,
            "model": generated.model,
        },
    )


def _safe_attachment_name(filename: str) -> str:
    """Collapse a generated filename to one safe path segment (no user input)."""
    base = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = "".join(ch for ch in base if ord(ch) >= 32)
    if not base or base in (".", ".."):
        base = "изображение.png"
    return base[:255]


# --- web app interface generation (webapp_generate, W1) ----------------------
#
# The assistant builds a self-contained HTML interface (inline CSS, pastel
# Synchro house style, responsive card-based sections) from a short description.
# The result is a downloadable chat attachment. No external executors, no build
# step, no network calls — pure deterministic rendering from validated input.

_WG_MIME = "text/html; charset=utf-8"
_WG_EXT = ".html"
_WG_MAX_TITLE_CHARS = 120
_WG_MAX_DESCRIPTION_CHARS = 4000
_WG_MAX_SECTIONS = 20
_WG_MAX_HEADING_CHARS = 200
_WG_MAX_BODY_CHARS = 50_000
_WG_MAX_BYTES = 2 * 1024 * 1024
_WG_FALLBACK_NAME = "интерфейс"

_WG_PALETTE = {
    "bg": "#f6f7f8",
    "card": "#ffffff",
    "card_border": "#e2e8f0",
    "accent": "#0891b2",
    "accent_soft": "#22d3ee",
    "mint": "#059669",
    "text": "#1f2933",
    "text_muted": "#5b6570",
    "heading_accent": "#0e5927",
}


def _wg_escape(text: str) -> str:
    """HTML-escape text (keeps it safe both as text and inside attributes)."""
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def _build_webapp_html(title: str, description: str, sections: list[dict[str, str]]) -> bytes:
    """Render a responsive, self-contained HTML page with card-based sections."""
    p = _WG_PALETTE
    cards: list[str] = []
    for section in sections:
        heading = _wg_escape(section["heading"])
        body_lines: list[str] = []
        list_open = False
        for raw_line in section["content"].splitlines():
            line = raw_line.strip()
            if not line:
                if list_open:
                    body_lines.append("</ul>")
                    list_open = False
                continue
            if line.startswith(("- ", "* ", "• ")):
                if not list_open:
                    body_lines.append("<ul>")
                    list_open = True
                body_lines.append(f"<li>{_wg_escape(line[2:].strip())}</li>")
            else:
                if list_open:
                    body_lines.append("</ul>")
                    list_open = False
                body_lines.append(f"<p>{_wg_escape(line)}</p>")
        if list_open:
            body_lines.append("</ul>")
        body = "\n".join(body_lines)
        cards.append(
            f'<section class="card"><h2>{heading}</h2><div class="card-body">{body}</div></section>'
        )

    title_esc = _wg_escape(title)
    desc_esc = _wg_escape(description)
    html = (
        "<!DOCTYPE html>\n"
        '<html lang="ru">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{title_esc}</title>\n<style>\n"
        f"*{{box-sizing:border-box}}body{{margin:0;background:{p['bg']};"
        f"color:{p['text']};font-family:'Inter','Segoe UI',system-ui,sans-serif;"
        "line-height:1.55}}\n"
        "main{max-width:960px;margin:0 auto;padding:40px 20px 60px}\n"
        "header{margin-bottom:28px}\n"
        f"h1{{font-size:28px;color:{p['text']};margin:0 0 8px}}\n"
        f".lede{{font-size:16px;color:{p['text_muted']};margin:0}}\n"
        f".grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));"
        "gap:20px}}\n"
        f".card{{background:{p['card']};border:1px solid {p['card_border']};"
        "border-radius:12px;padding:20px;box-shadow:0 2px 8px rgba(160,176,192,.12)}}\n"
        f".card h2{{font-size:17px;color:{p['heading_accent']};margin:0 0 12px;"
        f"padding-left:10px;border-left:3px solid {p['accent_soft']}}}\n"
        f".card-body{{font-size:15px;color:{p['text']}}}\n"
        f".card-body p{{margin:0 0 8px}}\n"
        ".card-body ul{margin:0 0 8px;padding-left:20px}\n"
        ".card-body li{margin:0 0 4px}\n"
        f"a{{color:{p['accent']}}}\n"
        f".chip{{display:inline-block;background:{p['mint']};color:#fff;"
        "font-size:12px;border-radius:999px;padding:3px 10px}}\n"
        "</style>\n</head>\n<body>\n<main>\n"
    )
    lede = f'<p class="lede">{desc_esc}</p>\n' if description else ""
    parts: list[str] = [
        "<!DOCTYPE html>\n",
        '<html lang="ru">\n<head>\n<meta charset="utf-8">\n',
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n',
        f"<title>{title_esc}</title>\n<style>\n",
        f"*{{box-sizing:border-box}}body{{margin:0;background:{p['bg']};",
        f"color:{p['text']};font-family:'Inter','Segoe UI',system-ui,sans-serif;",
        "line-height:1.55}\n",
        "main{max-width:960px;margin:0 auto;padding:40px 20px 60px}\n",
        "header{margin-bottom:28px}\n",
        f"h1{{font-size:28px;color:{p['text']};margin:0 0 8px}}\n",
        f".lede{{font-size:16px;color:{p['text_muted']};margin:0}}\n",
        ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));",
        "gap:20px}\n",
        f".card{{background:{p['card']};border:1px solid {p['card_border']};",
        "border-radius:12px;padding:20px;box-shadow:0 2px 8px rgba(160,176,192,.12)}\n",
        f".card h2{{font-size:17px;color:{p['heading_accent']};margin:0 0 12px;",
        f"padding-left:10px;border-left:3px solid {p['accent_soft']}}}\n",
        f".card-body{{font-size:15px;color:{p['text']}}}\n",
        ".card-body p{margin:0 0 8px}\n",
        ".card-body ul{margin:0 0 8px;padding-left:20px}\n",
        ".card-body li{margin:0 0 4px}\n",
        f"a{{color:{p['accent']}}}\n",
        f".chip{{display:inline-block;background:{p['mint']};color:#fff;",
        "font-size:12px;border-radius:999px;padding:3px 10px}\n",
        "</style>\n</head>\n<body>\n<main>\n",
        "<header>",
        '<span class="chip">Synchro</span>',
        f"<h1>{title_esc}</h1>",
        lede,
        "</header>\n",
        '<div class="grid">\n' + "\n".join(cards) + "\n</div>\n",
        "</main>\n</body>\n</html>\n",
    ]
    html = "".join(parts)
    return html.encode("utf-8")


def _webapp_filename(title: str, filename: str | None) -> str:
    """Collapse a name to one safe path segment with the .html extension."""
    base = (filename if filename else title) or _WG_FALLBACK_NAME
    base = base.replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = base.replace("/", "").replace("\\", "")
    base = "".join(ch for ch in base if ord(ch) >= 32)
    if not base or base in (".", ".."):
        base = _WG_FALLBACK_NAME
    stem = base.rsplit(".", 1)[0] if "." in base else base
    if not stem:
        stem = _WG_FALLBACK_NAME
    return stem[: (_WG_MAX_TITLE_CHARS - len(_WG_EXT))].rstrip(" .") + _WG_EXT


async def webapp_generate(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Build a self-contained HTML interface page and expose it as an attachment."""
    data = _as_object(arguments)
    title = _string_arg(data, "title", required=True)
    if title is None:  # pragma: no cover - _string_arg raises for empty
        title = _WG_FALLBACK_NAME
    if len(title) > _WG_MAX_TITLE_CHARS:
        raise SkillError(f"title не длиннее {_WG_MAX_TITLE_CHARS} символов")

    description = _string_arg(data, "description") or ""
    if len(description) > _WG_MAX_DESCRIPTION_CHARS:
        raise SkillError(f"description не длиннее {_WG_MAX_DESCRIPTION_CHARS} символов")

    raw_sections = data.get("sections")
    if not isinstance(raw_sections, list) or not raw_sections:
        raise SkillError("argument 'sections' is required and must be a non-empty array")
    if len(raw_sections) > _WG_MAX_SECTIONS:
        raise SkillError(f"sections must contain at most {_WG_MAX_SECTIONS} items")

    sections: list[dict[str, str]] = []
    for index, raw in enumerate(raw_sections):
        if not isinstance(raw, dict):
            raise SkillError(f"sections[{index}] must be an object")
        heading = _string_arg(raw, "heading", required=True)
        if heading is None:  # pragma: no cover - _string_arg raises for empty
            continue
        if len(heading) > _WG_MAX_HEADING_CHARS:
            raise SkillError(
                f"sections[{index}] heading не длиннее {_WG_MAX_HEADING_CHARS} символов"
            )
        body = _string_arg(raw, "content", required=True) or ""
        if len(body) > _WG_MAX_BODY_CHARS:
            raise SkillError(f"sections[{index}] content не длиннее {_WG_MAX_BODY_CHARS} символов")
        sections.append({"heading": heading, "content": body})

    payload_bytes = _build_webapp_html(title, description, sections)
    if len(payload_bytes) > _WG_MAX_BYTES:
        raise SkillError("сгенерированная страница превышает лимит размера")

    filename = _string_arg(data, "filename")
    name = _webapp_filename(title, filename)
    attachment = await _store_generated_attachment(context, payload_bytes, name, _WG_MIME)
    return SkillResult(
        summary=f"Создана страница {name}",
        payload={
            "attachment_id": str(attachment.id),
            "filename": name,
            "title": title,
            "sections": len(sections),
        },
    )


# --- server setup recipes (adapted from common DevOps / agent skills) --------
#
# "Recipe" skills that generate real, downloadable server configuration files and
# a runbook for a typical self-hosted deployment (e.g. a VPN service on a VDS).
# Everything is built locally and saved as attachments — NO network or SSH access
# is used, so the skill is safe. Recipes are adapted from widely used server-setup
# practices (nginx reverse proxy + certbot, docker compose deploy, systemd unit,
# VPS hardening with UFW/fail2ban/sshd) and trimmed to Synchro's file conventions.

_SS_MIME: dict[str, str] = {
    "yml": "text/yaml; charset=utf-8",
    "sh": "text/x-shellscript; charset=utf-8",
    "conf": "text/plain; charset=utf-8",
    "service": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "env": "text/plain; charset=utf-8",
}
_SS_KINDS = ("docker", "nginx", "systemd", "harden")


def _ss_slug(value: str | None, fallback: str) -> str:
    import re

    cleaned = re.sub(r"[^a-zA-Z0-9_.-]+", "-", (value or "").strip()).strip("-._").lower()
    return cleaned[:48] or fallback


def _ss_nginx(service: str, domain: str, port: int) -> str:
    return f"""# /etc/nginx/sites-available/{service}.conf
# Enable: ln -s /etc/nginx/sites-available/{service}.conf /etc/nginx/sites-enabled/
#         nginx -t && systemctl reload nginx
# TLS: issue a certificate with certbot (see RUNBOOK) and it will add the 443 block.
server {{
    listen 80;
    server_name {domain};

    client_max_body_size 50m;

    location / {{
        proxy_pass http://127.0.0.1:{port};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        # WebSocket / SSE streaming support
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 3600s;
        proxy_buffering off;
    }}
}}
"""


def _ss_compose(service: str, port: int) -> str:
    return f"""services:
  {service}:
    build: .
    # image: {service}:latest
    restart: unless-stopped
    env_file: .env
    ports:
      - "127.0.0.1:{port}:{port}"   # bind to localhost; nginx handles TLS
    healthcheck:
      test: ["CMD-SHELL", "curl -fsS http://127.0.0.1:{port}/health || exit 1"]
      interval: 30s
      timeout: 5s
      retries: 5
    volumes:
      - ./data:/data
"""


def _ss_deploy() -> str:
    return """#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
docker compose pull || true
docker compose build
docker compose up -d
docker compose ps
"""


def _ss_env(service: str, port: int) -> str:
    return f"""# {service} environment (copy to .env and fill in)
APP_PORT={port}
# APP_ENV=production
# SECRET_KEY=change-me
# DATABASE_URL=postgresql://user:pass@db:5432/{service}
"""


def _ss_systemd(service: str, exec_start: str, workdir: str, user: str) -> str:
    return f"""[Unit]
Description={service}
After=network.target

[Service]
Type=simple
User={user}
WorkingDirectory={workdir}
ExecStart={exec_start}
Restart=on-failure
RestartSec=3
EnvironmentFile=-{workdir}/.env

# Basic hardening
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full

[Install]
WantedBy=multi-user.target
"""


def _ss_harden_script() -> str:
    return """#!/usr/bin/env bash
set -euo pipefail
# Basic VPS hardening for Ubuntu/Debian. Review before running!
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }

apt-get update
apt-get install -y ufw fail2ban

# Firewall: default deny, allow SSH + HTTP(S).
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

systemctl enable --now fail2ban

# Kernel hardening.
cat >/etc/sysctl.d/99-synchro-hardening.conf <<'EOF'
net.ipv4.conf.all.rp_filter=1
net.ipv4.conf.all.accept_redirects=0
net.ipv6.conf.all.accept_redirects=0
net.ipv4.conf.all.send_redirects=0
kernel.dmesg_restrict=1
EOF
sysctl --system

echo "Firewall + fail2ban + sysctl applied."
echo "Next: review sshd_config.hardening, then 'sshd -t && systemctl reload ssh'."
"""


def _ss_sshd() -> str:
    return """# Append/replace these lines in /etc/ssh/sshd_config, then:
#   sshd -t && systemctl reload ssh
# Keep an already-open session until you verify key login works!
PermitRootLogin prohibit-password
PasswordAuthentication no
PubkeyAuthentication yes
X11Forwarding no
MaxAuthTries 3
ClientAliveInterval 300
ClientAliveCountMax 2
"""


def _ss_runbook(kind: str, service: str, domain: str, port: int) -> str:
    common = (
        f"# Настройка сервера: {kind} ({service})\n\n"
        "> Проверьте значения перед применением. Файлы лежат рядом во вложениях.\n\n"
    )
    if kind == "docker":
        body = (
            "## Запуск контейнера\n\n"
            "1. Скопируйте `docker-compose.yml`, `.env.example` → `.env`, `deploy.sh` на сервер.\n"
            f"2. Заполните `.env` (порт приложения {port}, секреты, БД).\n"
            "3. `chmod +x deploy.sh && ./deploy.sh`\n"
            "4. Проверьте `docker compose ps` и `curl 127.0.0.1:%d/health`.\n" % port
        )
    elif kind == "nginx":
        body = (
            "## Nginx + TLS\n\n"
            f"1. Скопируйте `{service}.conf` в `/etc/nginx/sites-available/`.\n"
            "2. `ln -s /etc/nginx/sites-available/%s.conf /etc/nginx/sites-enabled/`\n"
            "3. `nginx -t && systemctl reload nginx`\n"
            "4. Убедитесь, что DNS `%s` указывает на сервер.\n"
            "5. `apt-get install -y certbot python3-certbot-nginx`\n"
            "6. `certbot --nginx -d %s` — certbot добавит 443 и автообновление.\n"
            % (service, domain, domain)
        )
    elif kind == "systemd":
        body = (
            "## systemd-сервис\n\n"
            f"1. Скопируйте `{service}.service` в `/etc/systemd/system/`.\n"
            "2. `systemctl daemon-reload`\n"
            f"3. `systemctl enable --now {service}`\n"
            f"4. Логи: `journalctl -u {service} -f`.\n"
        )
    else:  # harden
        body = (
            "## Базовое укрепление VDS\n\n"
            "1. Скопируйте `harden.sh`, `chmod +x`, запустите от root (UFW + fail2ban + sysctl).\n"
            "2. Проверьте `sshd_config.hardening`: **сначала** убедитесь, что вход по ключу\n"
            "   работает, затем примените и `sshd -t && systemctl reload ssh`.\n"
            "3. Откройте нужные порты (`ufw allow ...`) до включения firewall для сервисов.\n"
        )
    return common + body


async def _ss_store_all(
    context: SkillContext, entries: list[tuple[str, str, str]]
) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    for filename, content, ext in entries:
        mime = _SS_MIME.get(ext, "text/plain; charset=utf-8")
        attachment = await _store_generated_attachment(
            context, content.encode("utf-8"), filename, mime
        )
        files.append({"attachment_id": str(attachment.id), "filename": filename})
    return files


async def server_setup(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Generate downloadable server config files + a runbook for a self-hosted VDS.

    Adapted "recipe" skill: everything is produced locally and attached; no SSH
    or network is touched, so it is safe. ``kind`` selects the recipe.
    """
    data = _as_object(arguments)
    kind = _string_arg(data, "kind", required=True) or ""
    if kind not in _SS_KINDS:
        raise SkillError(f"kind должен быть одним из: {', '.join(_SS_KINDS)}")
    service = _ss_slug(_string_arg(data, "service_name"), "app")
    domain = (_string_arg(data, "domain") or "example.com").strip() or "example.com"
    port = _int_arg(data, "app_port", default=8000, minimum=1, maximum=65535)
    exec_start = (_string_arg(data, "exec_start") or f"/opt/{service}/run.sh").strip()
    workdir = (_string_arg(data, "workdir") or f"/opt/{service}").strip()
    user = (_string_arg(data, "user") or "appuser").strip()

    entries: list[tuple[str, str, str]] = []
    if kind == "docker":
        entries = [
            ("docker-compose.yml", _ss_compose(service, port), "yml"),
            (".env.example", _ss_env(service, port), "env"),
            ("deploy.sh", _ss_deploy(), "sh"),
        ]
    elif kind == "nginx":
        entries = [(f"{service}.conf", _ss_nginx(service, domain, port), "conf")]
    elif kind == "systemd":
        entries = [
            (f"{service}.service", _ss_systemd(service, exec_start, workdir, user), "service")
        ]
    else:  # harden
        entries = [
            ("harden.sh", _ss_harden_script(), "sh"),
            ("sshd_config.hardening", _ss_sshd(), "conf"),
        ]
    entries.append((f"{service}-{kind}-runbook.md", _ss_runbook(kind, service, domain, port), "md"))

    files = await _ss_store_all(context, entries)
    names = ", ".join(item["filename"] for item in files)
    return SkillResult(
        summary=f"Настройка сервера ({kind}): готово {len(files)} файлов — {names}",
        payload={"files": files, "kind": kind, "service": service},
    )


# --- send an existing project file into the chat (send_file) -----------------
#
# The assistant attaches a file that already exists in the chat's project files
# (or the hidden "Вложения" project for chats without a project) to the current
# chat, so it appears as a message attachment alongside the assistant's reply.


async def send_file(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    # Lazy imports mirror the other file handlers (app.services.* imports chat,
    # which imports this module).
    from app.services.attachments import attach_file, get_or_create_attachments_project
    from app.services.errors import ConflictError
    from app.services.projects import get_owned_project
    from app.services.workspace import list_files

    session = context.session
    user = context.user
    conversation = context.conversation
    settings = context.settings or get_settings()

    data = _as_object(arguments)
    name = _string_arg(data, "name", required=True)
    if name is None:  # pragma: no cover - _string_arg raises for empty
        return SkillResult(summary="", payload=None)
    if len(name) > 300:
        raise SkillError("name не длиннее 300 символов")

    if conversation.project_id is None:
        # A chat without a project hosts attachments under the hidden system
        # project (the same path the upload endpoint serves for projectless chats).
        project = await get_or_create_attachments_project(session, settings, user)
    else:
        project = await get_owned_project(session, user, conversation.project_id)

    listing = await list_files(session, user, settings, project.id)
    files = listing.items  # list[WorkspaceFileRead]
    low = name.lower()
    exact = [file_row for file_row in files if file_row.name == name or file_row.path == name]
    if exact:
        matches = exact
    else:
        matches = [
            file_row
            for file_row in files
            if low in file_row.name.lower() or low in file_row.path.lower()
        ]
    if not matches:
        raise SkillError(f"файл не найден: {name}")
    if len(matches) > 1:
        candidates = ", ".join(f"«{file_row.path}»" for file_row in matches[:5])
        raise SkillError(f"уточните имя — подходят несколько файлов: {candidates}")

    file_row = matches[0]

    # Reuse an existing attachment for this file in this chat instead of creating
    # a duplicate (attach_file only reuses unbound chips; an attachment already
    # bound to a message would otherwise conflict).
    existing = await session.scalar(
        select(ConversationAttachment).where(
            ConversationAttachment.conversation_id == conversation.id,
            ConversationAttachment.file_id == file_row.id,
            ConversationAttachment.user_id == user.id,
        )
    )
    if existing is not None:
        attachment_id = existing.id
    else:
        try:
            attachment = await attach_file(session, user, conversation, file_row.id, settings)
            attachment_id = attachment.id
        except ConflictError:
            # A concurrent request attached it first; reuse that row.
            concurrent = await session.scalar(
                select(ConversationAttachment).where(
                    ConversationAttachment.conversation_id == conversation.id,
                    ConversationAttachment.file_id == file_row.id,
                    ConversationAttachment.user_id == user.id,
                )
            )
            if concurrent is None:
                raise
            attachment_id = concurrent.id

    return SkillResult(
        summary=f"Файл «{file_row.name}» прикреплён к чату",
        payload={"attachment_id": str(attachment_id), "filename": file_row.name},
    )


# --- user preset customisation (Step 2.3.1, direction B) ---------------------
#
# The assistant customises the user's own presets/skills on request. Every
# mutation is a confirm skill: it is never applied without user confirmation and
# is recorded in tool_runs. Only public fields and the user's own texts are ever
# returned — base system prompts never leave the server. All handlers are scoped
# to the calling user_id (a foreign or missing preset is treated as "not found").


def _uuid_arg(arguments: dict[str, Any], name: str, *, required: bool = False) -> uuid.UUID | None:
    raw = arguments.get(name)
    if raw is None:
        if required:
            raise SkillError(f"argument '{name}' is required")
        return None
    if not isinstance(raw, str):
        raise SkillError(f"argument '{name}' must be a string")
    try:
        return uuid.UUID(raw.strip())
    except ValueError as exc:
        raise SkillError(f"argument '{name}' must be a valid UUID") from exc


def _list_arg(arguments: dict[str, Any], name: str) -> list[str] | None:
    value = arguments.get(name)
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise SkillError(f"argument '{name}' must be an array of strings")
    return value


def _role_identifier_args(arguments: dict[str, Any]) -> dict[str, Any]:
    """Extract a single role identifier, tolerating redundant ones.

    Models frequently pass several identifiers at once (e.g. ``role_key`` and
    ``position``) even though one is enough. Prefer ``role_key`` → ``user_role_key``
    → ``position`` deterministically instead of failing, so a valid, already
    user-confirmed change is actually applied (otherwise nothing changes and the
    user sees "confirmed but not applied").
    """
    role_key = _string_arg(arguments, "role_key")
    user_role_key = _string_arg(arguments, "user_role_key")
    has_position = arguments.get("position") is not None
    if role_key is None and user_role_key is None and not has_position:
        raise SkillError("укажите идентификатор роли: role_key, user_role_key или position")
    position = -1
    # Only fall back to position when no key identifier is supplied.
    if role_key is None and user_role_key is None and has_position:
        position = _int_arg(arguments, "position", default=0, minimum=0, maximum=1_000_000)
    return {"role_key": role_key, "user_role_key": user_role_key, "position": position}


def _parse_role_inputs(raw: object) -> list[Any]:
    """Parse a ``roles`` argument into validated UserPresetRoleInput payloads."""
    from app.schemas.user_presets import UserPresetRoleInput

    if raw is None:
        return []
    if not isinstance(raw, list):
        raise SkillError("argument 'roles' must be an array")
    inputs: list[Any] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise SkillError(f"roles[{index}] must be an object")
        params = {
            key: item[key]
            for key in (
                "role_key",
                "user_role_key",
                "extra_skills",
                "overrides",
                "model",
                "position",
                "enabled",
            )
            if key in item
        }
        try:
            inputs.append(UserPresetRoleInput(**params))
        except PydanticValidationError as exc:
            raise SkillError(_pydantic_message(exc)) from exc
    return inputs


def _pydantic_message(exc: Exception) -> str:
    messages = "; ".join(error.get("msg", "") for error in exc.errors())
    return messages or "неверные параметры"


def _user_preset_payload(preset: Any) -> dict[str, Any]:
    """Public + user-owned fields of a user preset (never the base prompts)."""
    return {
        "id": str(preset.id),
        "name": preset.name,
        "description": preset.description,
        "base_preset_key": preset.base_preset_key,
        "override_instructions": preset.override_instructions,
        "replace_instructions": preset.replace_instructions,
        "enabled": preset.enabled,
        "roles": [
            {
                "id": str(role.id),
                "role_key": role.role_key,
                "user_role_key": role.user_role_key,
                "extra_skills": role.extra_skills,
                "overrides": role.overrides,
                "model": role.model,
                "position": role.position,
                "enabled": role.enabled,
            }
            for role in preset.roles
        ],
    }


async def _record_skill_run(
    context: SkillContext,
    skill_key: str,
    arguments: dict[str, Any],
    status: str,
    result: str | None = None,
    error: str | None = None,
) -> None:
    from app.services.tool_runs import record_tool_run

    await record_tool_run(
        context.session,
        user_id=context.user.id,
        conversation_id=context.conversation.id,
        skill_key=skill_key,
        arguments=arguments,
        status=status,
        result=result,
        error=error,
    )


async def _confirm_gate(
    context: SkillContext, arguments: dict[str, Any], skill_key: str
) -> dict[str, Any]:
    """Confirm skills must not apply without user confirmation (Step 2.3.1)."""
    if _bool_arg(arguments, "confirm") is not True:
        message = f"инструмент {skill_key} требует подтверждения и не выполнен"
        await _record_skill_run(context, skill_key, arguments, "error", error=message)
        raise SkillError(message)
    return arguments


async def list_user_presets(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    _as_object(arguments)
    from app.services.user_presets import list_user_presets as _list

    presets = await _list(context.session, context.user)
    items = [_user_preset_payload(preset) for preset in presets]
    return SkillResult(summary=f"пресетов: {len(items)}", payload={"items": items})


async def get_user_preset(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services.errors import NotFoundError
    from app.services.user_presets import get_user_preset as _get

    data = _as_object(arguments)
    preset_id = _uuid_arg(data, "preset_id", required=True)
    if preset_id is None:  # pragma: no cover - _uuid_arg raises for missing
        raise SkillError("argument 'preset_id' is required")
    try:
        preset = await _get(context.session, context.user, preset_id)
    except NotFoundError as exc:
        raise SkillError("пресет не найден") from exc
    payload = _user_preset_payload(preset)
    return SkillResult(summary=f"пресет: {payload['name']}", payload=payload)


async def create_user_preset(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.user_presets import UserPresetCreate
    from app.services.errors import ConflictError, ValidationError
    from app.services.user_presets import create_user_preset as _create

    data = await _confirm_gate(context, _as_object(arguments), "create_user_preset")
    roles = _parse_role_inputs(data.get("roles"))
    params = {
        key: data[key]
        for key in (
            "name",
            "description",
            "base_preset_key",
            "override_instructions",
            "replace_instructions",
            "enabled",
        )
        if key in data
    }
    try:
        payload = UserPresetCreate(**params, roles=roles)
        created = await _create(context.session, context.user, payload)
    except (ValidationError, ConflictError) as exc:
        raise SkillError(str(exc)) from exc
    except PydanticValidationError as exc:
        raise SkillError(_pydantic_message(exc)) from exc
    payload_out = _user_preset_payload(created)
    summary = f"пресет создан: {created.name}"
    await _record_skill_run(context, "create_user_preset", data, "ok", result=summary)
    return SkillResult(summary=summary, payload=payload_out)


async def update_user_preset(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.user_presets import UserPresetUpdate
    from app.services.errors import NotFoundError, ValidationError
    from app.services.user_presets import update_user_preset as _update

    data = await _confirm_gate(context, _as_object(arguments), "update_user_preset")
    preset_id = _uuid_arg(data, "preset_id", required=True)
    if preset_id is None:  # pragma: no cover - _uuid_arg raises for missing
        raise SkillError("argument 'preset_id' is required")
    params = {
        key: data[key]
        for key in (
            "name",
            "description",
            "override_instructions",
            "replace_instructions",
            "enabled",
        )
        if key in data
    }
    try:
        payload = UserPresetUpdate(**params)
        updated = await _update(context.session, context.user, preset_id, payload)
    except NotFoundError as exc:
        raise SkillError("пресет не найден") from exc
    except ValidationError as exc:
        raise SkillError(str(exc)) from exc
    except PydanticValidationError as exc:
        raise SkillError(_pydantic_message(exc)) from exc
    payload_out = _user_preset_payload(updated)
    summary = f"пресет обновлён: {updated.name}"
    await _record_skill_run(context, "update_user_preset", data, "ok", result=summary)
    return SkillResult(summary=summary, payload=payload_out)


async def add_user_role(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.catalog.loader import load_agents
    from app.models.user_preset import UserPresetRole, UserRole
    from app.schemas.user_presets import MAX_SKILLS_PER_ROLE, UserPresetRoleInput
    from app.services.errors import NotFoundError
    from app.services.user_presets import get_user_preset, load_user_preset

    data = await _confirm_gate(context, _as_object(arguments), "add_user_role")
    preset_id = _uuid_arg(data, "preset_id", required=True)
    if preset_id is None:  # pragma: no cover - _uuid_arg raises for missing
        raise SkillError("argument 'preset_id' is required")
    try:
        preset = await load_user_preset(context.session, context.user.id, preset_id)
    except NotFoundError as exc:
        raise SkillError("пресет не найден") from exc

    if len(preset.roles) >= 30:
        raise SkillError("в пресете уже максимальное число ролей (30)")
    role_key = _string_arg(data, "role_key")
    user_role_key = _string_arg(data, "user_role_key")
    if (role_key is None) == (user_role_key is None):
        raise SkillError("укажите ровно один из role_key или user_role_key")
    extra_skills = _list_arg(data, "extra_skills") or []
    if len(extra_skills) > MAX_SKILLS_PER_ROLE:
        raise SkillError(f"extra_skills: не больше {MAX_SKILLS_PER_ROLE} скилов")
    overrides = _list_arg(data, "overrides") or []

    known_roles = {agent.key for agent in load_agents()}
    if role_key is not None and role_key not in known_roles:
        raise SkillError(f"роль не найдена в каталоге: {role_key}")
    if user_role_key is not None:
        from sqlalchemy import select

        owned = await context.session.scalar(
            select(UserRole.id).where(
                UserRole.user_id == context.user.id, UserRole.key == user_role_key
            )
        )
        if owned is None:
            raise SkillError(f"своя роль не найдена: {user_role_key}")

    try:
        enabled = _bool_arg(data, "enabled")
        role_input = UserPresetRoleInput(
            role_key=role_key,
            user_role_key=user_role_key,
            extra_skills=extra_skills,
            overrides=overrides,
            model=_string_arg(data, "model"),
            position=_int_arg(data, "position", default=0, minimum=0, maximum=1_000_000),
            enabled=True if enabled is None else enabled,
        )
    except PydanticValidationError as exc:
        raise SkillError(_pydantic_message(exc)) from exc

    preset.roles.append(
        UserPresetRole(
            role_key=role_input.role_key,
            user_role_key=role_input.user_role_key,
            extra_skills=list(role_input.extra_skills),
            overrides=list(role_input.overrides),
            model=role_input.model,
            position=role_input.position,
            enabled=role_input.enabled,
        )
    )
    await context.session.commit()
    refreshed = await get_user_preset(context.session, context.user, preset_id)
    summary = f"роль добавлена в пресет {refreshed.name}"
    await _record_skill_run(context, "add_user_role", data, "ok", result=summary)
    return SkillResult(summary=summary, payload=_user_preset_payload(refreshed))


async def set_role_skills(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.user_presets import MAX_SKILLS_PER_ROLE
    from app.services.errors import NotFoundError, ValidationError
    from app.services.user_presets import get_user_preset, load_user_preset

    data = await _confirm_gate(context, _as_object(arguments), "set_role_skills")
    preset_id = _uuid_arg(data, "preset_id", required=True)
    if preset_id is None:  # pragma: no cover - _uuid_arg raises for missing
        raise SkillError("argument 'preset_id' is required")
    try:
        preset = await load_user_preset(context.session, context.user.id, preset_id)
    except NotFoundError as exc:
        raise SkillError("пресет не найден") from exc

    ident = _role_identifier_args(data) if not bool(_bool_arg(data, "all_roles")) else None
    apply_all = ident is None
    target_role = None if apply_all else _find_preset_role(preset, ident)
    extra_skills = _list_arg(data, "extra_skills") or []
    if len(extra_skills) > MAX_SKILLS_PER_ROLE:
        raise SkillError(f"extra_skills: не больше {MAX_SKILLS_PER_ROLE} скилов")
    from app.services.user_presets import _validate_skill_keys

    try:
        _validate_skill_keys(extra_skills, "extra_skills")
    except ValidationError as exc:
        raise SkillError(str(exc)) from exc
    seen: list[str] = []
    for skill in extra_skills:
        cleaned = skill.strip()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    if apply_all:
        # Apply the same skill set to every role in ONE confirmed call, so the
        # owner does not have to approve a separate window per role.
        for role in preset.roles:
            role.extra_skills = list(seen)
    else:
        target_role.extra_skills = seen
    await context.session.commit()
    refreshed = await get_user_preset(context.session, context.user, preset_id)
    if apply_all:
        summary = f"скилы заданы всем ролям пресета {refreshed.name}"
    else:
        summary = f"скилы роли заданы в пресете {refreshed.name}"
    await _record_skill_run(context, "set_role_skills", data, "ok", result=summary)
    return SkillResult(summary=summary, payload=_user_preset_payload(refreshed))


async def set_preset_overrides(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.user_presets import MAX_OVERRIDE_INSTRUCTIONS
    from app.services.errors import NotFoundError
    from app.services.user_presets import get_user_preset, load_user_preset

    data = await _confirm_gate(context, _as_object(arguments), "set_preset_overrides")
    preset_id = _uuid_arg(data, "preset_id", required=True)
    if preset_id is None:  # pragma: no cover - _uuid_arg raises for missing
        raise SkillError("argument 'preset_id' is required")
    try:
        preset = await load_user_preset(context.session, context.user.id, preset_id)
    except NotFoundError as exc:
        raise SkillError("пресет не найден") from exc

    override = _string_arg(data, "override_instructions")
    if override is not None and len(override) > MAX_OVERRIDE_INSTRUCTIONS:
        raise SkillError(f"override_instructions: не больше {MAX_OVERRIDE_INSTRUCTIONS} символов")
    replace = _bool_arg(data, "replace_instructions")
    if override is not None:
        preset.override_instructions = override or None
    if replace is not None:
        preset.replace_instructions = replace

    notes = _list_arg(data, "notes")
    if notes is not None:
        ident = _role_identifier_args(data)
        role = _find_preset_role(preset, ident)
        role.overrides = [note.strip() for note in notes if note.strip()]

    await context.session.commit()
    refreshed = await get_user_preset(context.session, context.user, preset_id)
    summary = f"оверрайды пресета {refreshed.name} обновлены"
    await _record_skill_run(context, "set_preset_overrides", data, "ok", result=summary)
    return SkillResult(summary=summary, payload=_user_preset_payload(refreshed))


def _find_preset_role(preset: Any, ident: dict[str, Any]) -> Any:
    if ident["role_key"] is not None:
        for role in preset.roles:
            if role.role_key == ident["role_key"]:
                return role
    if ident["user_role_key"] is not None:
        for role in preset.roles:
            if role.user_role_key == ident["user_role_key"]:
                return role
    if ident["position"] >= 0:
        for role in preset.roles:
            if role.position == ident["position"]:
                return role
    raise SkillError("роль не найдена в пресете")


async def apply_preset_to_chat(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.chat import ConversationUpdate
    from app.schemas.user_presets import USER_PRESET_PREFIX
    from app.services.conversations import update_conversation
    from app.services.errors import NotFoundError, ValidationError

    data = await _confirm_gate(context, _as_object(arguments), "apply_preset_to_chat")
    preset_id = _uuid_arg(data, "preset_id", required=True)
    if preset_id is None:  # pragma: no cover - _uuid_arg raises for missing
        raise SkillError("argument 'preset_id' is required")

    if context.conversation.project_id is not None:
        raise SkillError(
            "проектный чат привязан к пресету проекта; применить пользовательский пресет нельзя"
        )
    preset_ref = f"{USER_PRESET_PREFIX}{preset_id}"
    settings = context.settings or get_settings()
    try:
        updated = await update_conversation(
            context.session,
            settings,
            context.user,
            context.conversation,
            ConversationUpdate(preset_key=preset_ref),
        )
    except NotFoundError as exc:
        raise SkillError("пресет не найден") from exc
    except ValidationError as exc:
        raise SkillError(str(exc)) from exc
    summary = f"к чату применён пресет {updated.title}"
    await _record_skill_run(context, "apply_preset_to_chat", data, "ok", result=summary)
    return SkillResult(
        summary=summary,
        payload={"preset_key": updated.preset_key, "agent_key": updated.agent_key},
    )


async def run_role_chain(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Run a task through a chain of roles with isolated contexts (skill entry).

    The chain is heavy and quota-spending: it writes the task and the final
    result into the chat, so it requires confirmation and is refused in Flow
    chats (Flow keeps only distilled notes, not a role pipeline).
    """
    from app.models.chat import CONVERSATION_MODE_FLOW
    from app.services.provider_resolution import resolve_conversation_provider
    from app.services.role_chain import run_role_chain as _run_chain

    if context.conversation.mode == CONVERSATION_MODE_FLOW:
        raise SkillError("цепочка ролей недоступна во Флоу")
    data = await _confirm_gate(context, _as_object(arguments), "run_role_chain")
    task = _string_arg(data, "task", required=True)
    if task is None:  # pragma: no cover - _string_arg raises for missing/empty
        raise SkillError("argument 'task' is required")
    roles = data.get("roles")
    if roles is not None:
        if not isinstance(roles, list) or not roles:
            raise SkillError("roles должен быть непустым списком ключей ролей")
        roles = [str(item) for item in roles]
        if len(roles) > 5:
            raise SkillError("roles: не более 5 ролей")

    settings = context.settings or get_settings()
    try:
        resolved = await resolve_conversation_provider(
            context.session, settings, context.conversation
        )
    except Exception as exc:  # ProviderConfigurationError et al. -> model-facing message
        raise SkillError(f"провайдер недоступен: {exc}") from exc

    roles_run: list[str] = []
    final_text = ""
    async for event in _run_chain(
        context.session,
        resolved.provider,
        settings,
        context.user,
        context.conversation,
        task,
        roles=roles,
        persist=True,
    ):
        if event.kind == "error":
            await _record_skill_run(
                context, "run_role_chain", data, "error", error=event.error or "ошибка цепочки"
            )
            raise SkillError(event.error or "ошибка цепочки ролей")
        if event.kind == "role_done":
            roles_run.append(event.role)
        if event.kind == "done":
            final_text = event.text

    summary = f"цепочка ролей выполнена: {' → '.join(roles_run) or 'без ролей'}"
    await _record_skill_run(context, "run_role_chain", data, "ok", result=summary)
    return SkillResult(
        summary=summary,
        payload={"roles": roles_run, "final_text": final_text},
    )


# A small, shared mechanism for project-name matching. It is deliberately not
# bound to one owner project: aliases describe brand spelling, not an id.
_PROJECT_NAME_ALIASES = {
    "синхро": "synchro",
    "синхрон": "synchro",
    "синхра": "synchro",
}


def _normalize_project_text(value: str | None) -> str:
    text = (value or "").lower().replace("ё", "е")
    text = re.sub(r"[^\w\s]+", " ", text, flags=re.UNICODE)
    tokens = [token for token in text.split() if token]
    return " ".join(_PROJECT_NAME_ALIASES.get(token, token) for token in tokens)


def _project_match_rank(query: str, name: str) -> int | None:
    """0 exact/alias, 1 partial, 2 token candidate; None means no match."""
    normalized_query = _normalize_project_text(query)
    if not normalized_query:
        return None
    normalized_name = _normalize_project_text(name)
    if normalized_query == normalized_name:
        return 0
    if normalized_query in normalized_name or normalized_name in normalized_query:
        return 1
    if set(normalized_query.split()) & set(normalized_name.split()):
        return 2
    return None


async def _project_candidates(
    context: SkillContext, query: str = "", *, allow_empty: bool = False
) -> list[tuple[int, Any]]:
    from app.services.projects import list_projects as list_user_projects

    projects = await list_user_projects(context.session, context.user)
    if allow_empty and not _normalize_project_text(query):
        return [(0, project) for project in projects]
    ranked: list[tuple[int, Any]] = []
    for project in projects:
        rank = _project_match_rank(query, project.name)
        if rank is not None:
            ranked.append((rank, project))
    ranked.sort(key=lambda item: (item[0], item[1].name.lower()))
    return ranked


async def list_projects(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """List the caller's project folders; never reads files or other users."""
    data = _as_object(arguments)
    query = _string_arg(data, "query") or ""
    if len(query) > 120:
        raise SkillError("query длиннее 120 символов")
    limit = _int_arg(data, "limit", default=10, minimum=1, maximum=20)
    has_query = bool(_normalize_project_text(query))
    ranked = await _project_candidates(context, query, allow_empty=True)
    items = [
        {
            "id": str(project.id),
            "name": project.name,
            "description": (project.description or "")[:240],
            "conversation_count": project.conversation_count,
            "match": ("all" if not has_query else "exact") if rank == 0 else "candidate",
        }
        for rank, project in ranked[:limit]
    ]
    if not items:
        summary = f"проекты не найдены по запросу «{query}»" if has_query else "проектов пока нет"
    else:
        summary = f"найдено проектов: {len(items)}"
    exact_count = sum(1 for rank, _ in ranked if rank == 0)
    return SkillResult(
        summary=summary,
        payload={
            "query": query,
            "items": items,
            "ambiguous": has_query and exact_count > 1,
        },
    )


async def create_project(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Create a new project (folder of chats) on behalf of the owner."""
    from app.schemas.projects import ProjectCreate
    from app.services.projects import create_project as _create_project

    data = await _confirm_gate(context, _as_object(arguments), "create_project")
    name = _string_arg(data, "name", required=True)
    if name is None:  # pragma: no cover - _string_arg raises for missing/empty
        raise SkillError("argument 'name' is required")
    description = _string_arg(data, "description")
    settings = context.settings or get_settings()
    try:
        project = await _create_project(
            context.session,
            context.user,
            ProjectCreate(name=name, description=description),
            settings,
        )
    except Exception as exc:  # ValidationError / ConflictError -> model-facing message
        raise SkillError(f"не удалось создать проект: {exc}") from exc
    summary = f"создан проект «{project.name}»"
    await _record_skill_run(context, "create_project", data, "ok", result=summary)
    return SkillResult(
        summary=summary,
        payload={"project_id": str(project.id), "name": project.name},
    )


async def move_chat_to_project(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Move the current chat into a project by verified id (or resolved name).

    It deletes nothing and prevalidates the target, so it runs without a
    confirmation dialog; chat files become project files. A non-exact name is
    only a candidate: the handler refuses to guess and lists the matches,
    letting the model ask one clarifying question.
    """
    from app.schemas.chat import ConversationUpdate
    from app.services.conversations import update_conversation
    from app.services.errors import ServiceError
    from app.services.projects import get_owned_project

    data = _as_object(arguments)
    project_id_raw = _string_arg(data, "project_id")
    project_name = _string_arg(data, "project_name")
    if not project_id_raw and not project_name:
        raise SkillError("нужен project_id или project_name")

    settings = context.settings or get_settings()
    project = None
    if project_id_raw:
        try:
            target_id = uuid.UUID(project_id_raw)
        except ValueError as exc:
            raise SkillError("project_id должен быть uuid") from exc
        try:
            project = await get_owned_project(context.session, context.user, target_id)
        except ServiceError as exc:
            raise SkillError("проект не найден") from exc
    else:
        ranked = await _project_candidates(context, project_name or "")
        exact = [item for rank, item in ranked if rank == 0]
        if len(exact) == 1:
            project = exact[0]
        elif exact:
            names = ", ".join(f"«{item.name}»" for item in exact)
            raise SkillError(f"найдено несколько проектов: {names}. Уточните, какой выбрать.")
        elif ranked:
            names = ", ".join(f"«{item.name}»" for _, item in ranked[:5])
            raise SkillError(
                f"точного совпадения нет. Похожие проекты: {names}. Уточните название или id."
            )
        else:
            raise SkillError(f"проект «{project_name}» не найден")

    target_id = project.id
    target_label = project.name
    if project.is_system:
        raise SkillError("это служебный проект; выберите обычный проект")
    if context.conversation.project_id == target_id:
        summary = f"чат уже находится в проекте «{target_label}»"
        return SkillResult(
            summary=summary,
            payload={"project_id": str(target_id), "name": target_label, "already": True},
        )
    if context.conversation.mode == "flow":
        raise SkillError("чат «Флоу» нельзя перенести в проект")

    # Files policy (Stage B): a chat with attachments must not silently merge
    # into a project that already has its own files/folders. Ask once, then move
    # with the chosen strategy.
    from app.models.workspace import WorkspaceFile
    from app.services.conversations import pending_chat_files
    from app.services.workspace import current_version_condition

    chat_files = await pending_chat_files(context.session, context.conversation)
    strategy = _string_arg(data, "files") or "auto"
    if strategy not in ("auto", "root", "chat_folder", "sort"):
        raise SkillError("files должен быть auto, root, chat_folder или sort")
    mapping = data.get("mapping")
    project_paths: list[str] = []
    if chat_files:
        project_paths = list(
            (
                await context.session.scalars(
                    select(WorkspaceFile.path).where(
                        WorkspaceFile.project_id == project.id,
                        current_version_condition(),
                    )
                )
            ).all()
        )
    project_folders = sorted(
        {
            "/".join(path.split("/")[:index])
            for path in project_paths
            for index in range(1, len(path.split("/")))
        }
    )
    top_folders = sorted({p.split("/", 1)[0] for p in project_paths if "/" in p})
    if not chat_files:
        strategy = "root"
    elif strategy == "auto":
        if project_paths:
            names = ", ".join(chat_files[:10]) + ("…" if len(chat_files) > 10 else "")
            folder_note = f" (папки: {', '.join(top_folders[:10])})" if top_folders else ""
            raise SkillError(
                f"в проекте «{target_label}» уже есть файлы{folder_note}, а в чате файлов: "
                f"{len(chat_files)} ({names}). Как поступить с файлами чата: 1) разложить по "
                "папкам проекта — предложу схему, 2) положить в корень проекта, 3) сохранить "
                "отдельной папкой чата, 4) предложить свой вариант? Пока ничего не изменено."
            )
        strategy = "root"
    elif strategy == "sort":
        if not isinstance(mapping, dict) or not mapping:
            raise SkillError("для files=sort нужен mapping: файл чата → папка проекта")
        if not all(isinstance(key, str) and isinstance(val, str) for key, val in mapping.items()):
            raise SkillError("mapping должен быть объектом строка → строка")
        missing = [
            rel
            for rel in chat_files
            if rel not in mapping and rel.rsplit("/", 1)[-1] not in mapping
        ]
        if missing:
            raise SkillError("в mapping нет файлов: " + ", ".join(missing[:10]))
        unknown = sorted({val for val in mapping.values() if val and val not in project_folders})
        if unknown:
            available = ", ".join(project_folders[:10]) or "папок нет"
            raise SkillError(
                f"папки нет в проекте: {', '.join(unknown)}. Доступные папки: {available}"
            )

    try:
        await update_conversation(
            context.session,
            settings,
            context.user,
            context.conversation,
            ConversationUpdate(project_id=target_id),
            chat_files_strategy=strategy,
            chat_file_map=mapping if strategy == "sort" else None,
        )
    except Exception as exc:  # Flow conflict / path plan / validation -> model-facing message
        raise SkillError(f"не удалось перенести чат: {exc}") from exc
    summary = f"чат перенесён в проект «{target_label}»"
    await _record_skill_run(context, "move_chat_to_project", data, "ok", result=summary)
    return SkillResult(
        summary=summary,
        payload={
            "project_id": str(target_id),
            "name": target_label,
            "files": strategy,
            "files_moved": len(chat_files),
        },
    )


# --- assistant: tasks / goals / events / notes (Step 4.5.1) ------------------
#
# The secretary agent's tools: a personal journal (tasks, goals, events, notes)
# scoped to the current user. Read/create are `safe`; update/delete/complete are
# `confirm` (the tool loop records them and waits for the user's approval).


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SkillError(f"некорректная дата/время: '{value}'") from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _task_summary(task) -> dict[str, Any]:
    return {
        "id": str(task.id),
        "title": task.title,
        "status": task.status,
        "priority": task.priority,
        "due_at": task.due_at.isoformat() if task.due_at else None,
        "due_window": task.due_window,
    }


def _event_summary(event) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "title": event.title,
        "starts_at": event.starts_at.isoformat(),
        "ends_at": event.ends_at.isoformat() if event.ends_at else None,
        "location": event.location,
    }


def _note_summary(note) -> dict[str, Any]:
    return {"id": str(note.id), "title": note.title, "tags": note.tags or []}


async def assistant_create_task(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.assistant import TaskCreate
    from app.services import assistant as service

    data = _as_object(arguments)
    fields: dict[str, Any] = {"title": _string_arg(data, "title", required=True)}
    for key in ("description", "due_note", "category"):
        value = _string_arg(data, key)
        if value is not None:
            fields[key] = value
    for key in ("priority", "due_window"):
        value = _string_arg(data, key)
        if value is not None:
            fields[key] = value
    fields["due_at"] = _parse_dt(_string_arg(data, "due_at"))
    for key in ("goal_id", "event_id", "list_id"):
        value = _uuid_arg(data, key)
        if value is not None:
            fields[key] = value
    kind = _string_arg(data, "kind")
    if kind is not None:
        fields["kind"] = kind
    try:
        payload = TaskCreate.model_validate(fields)
    except PydanticValidationError as exc:
        raise SkillError(str(exc)) from exc
    task = await service.create_task(context.session, context.user, payload)
    return SkillResult(
        summary=f"Создано дело «{task.title}»",
        payload={"task": _task_summary(task)},
    )


async def assistant_create_task_list(
    context: SkillContext, arguments: dict[str, Any]
) -> SkillResult:
    from app.schemas.assistant import TaskListCreate
    from app.services import assistant as service

    data = _as_object(arguments)
    fields: dict[str, Any] = {"title": _string_arg(data, "title", required=True)}
    description = _string_arg(data, "description")
    if description is not None:
        fields["description"] = description
    try:
        payload = TaskListCreate.model_validate(fields)
    except PydanticValidationError as exc:
        raise SkillError(str(exc)) from exc
    row = await service.create_task_list(context.session, context.user, payload)
    return SkillResult(
        summary=f"Создан список «{row.title}»",
        payload={"list": {"id": str(row.id), "title": row.title}},
    )


async def assistant_list_task_lists(
    context: SkillContext, arguments: dict[str, Any]
) -> SkillResult:
    from app.services import assistant as service

    rows = await service.list_task_lists(context.session, context.user)
    return SkillResult(
        summary=f"Списков: {len(rows)}",
        payload={
            "items": [
                {"id": str(row.id), "title": row.title, "description": row.description}
                for row in rows
            ]
        },
    )


async def create_chart(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Draw a line/bar chart from a compact data spec and attach the SVG."""
    from app.skills.charts import render_chart_svg

    data = _as_object(arguments)
    title = _string_arg(data, "title", required=True)
    if len(title) > 120:
        raise SkillError("title must be at most 120 characters")
    chart_type = (_string_arg(data, "chart_type") or "line").lower()
    if chart_type not in ("line", "bar"):
        raise SkillError("chart_type must be 'line' or 'bar'")

    raw_labels = data.get("labels")
    if not isinstance(raw_labels, list) or not (2 <= len(raw_labels) <= 60):
        raise SkillError("labels must be an array of 2..60 strings")
    labels = [str(label)[:40] for label in raw_labels]

    raw_series = data.get("series")
    if not isinstance(raw_series, list) or not (1 <= len(raw_series) <= 5):
        raise SkillError("series must be an array of 1..5 objects")
    series: list[dict[str, Any]] = []
    for item in raw_series:
        if not isinstance(item, dict):
            raise SkillError("each series item must be an object {name, values}")
        values = item.get("values")
        if not isinstance(values, list) or len(values) != len(labels):
            raise SkillError("series[].values must be a numeric array matching labels")
        numeric: list[float] = []
        for value in values:
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise SkillError("series[].values must contain numbers only")
            numeric.append(float(value))
        series.append({"name": str(item.get("name") or "Ряд")[:40], "values": numeric})

    svg = render_chart_svg(
        title=title,
        chart_type=chart_type,
        labels=labels,
        series=series,
        y_label=_string_arg(data, "y_label"),
        x_label=_string_arg(data, "x_label"),
    )
    name = _diagram_svg_filename(title)
    attachment = await _store_generated_attachment(context, svg.encode("utf-8"), name, _CD_MIME)
    return SkillResult(
        summary=f"График «{title}»: {len(series)} ряд(ов), {len(labels)} точек",
        payload={
            "attachment_id": str(attachment.id),
            "filename": name,
            "chart_type": chart_type,
        },
    )


async def browser_read(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Render a public page in the isolated browser and return text/errors/screenshot."""
    from urllib.parse import urlsplit

    from app.services.browser_render import BrowserError, render_page

    data = _as_object(arguments)
    url = _string_arg(data, "url", required=True, max_length=2000) or ""
    max_chars = _int_arg(data, "max_chars", default=6000, minimum=500, maximum=20_000)
    screenshot = bool(_bool_arg(data, "screenshot"))
    settings = context.settings or get_settings()
    try:
        result = await render_page(
            url,
            max_chars=max_chars,
            screenshot=screenshot,
            settings=settings,
        )
    except BrowserError as exc:
        raise SkillError(str(exc)) from exc

    text = str(result.get("text") or "")
    raw_errors = result.get("console_errors")
    console_errors = [str(item) for item in raw_errors] if isinstance(raw_errors, list) else []
    final_url = str(result.get("final_url") or result.get("url") or url)
    payload: dict[str, Any] = {
        "url": final_url,
        "title": str(result.get("title") or ""),
        "content": text,
        "console_errors": console_errors,
        "truncated": bool(result.get("truncated")),
    }
    suffix = ""
    if screenshot:
        raw_screenshot = result.get("screenshot_base64")
        if isinstance(raw_screenshot, str) and raw_screenshot.strip():
            try:
                png = base64.b64decode(raw_screenshot, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise SkillError("некорректный скриншот страницы") from exc
            if len(png) > 3 * 1024 * 1024:
                raise SkillError("скриншот страницы больше 3 МБ")
            if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                raise SkillError("скриншот страницы не в формате PNG")
            host = urlsplit(final_url).hostname or "page"
            safe_host = re.sub(r"[^A-Za-z0-9._-]+", "-", host).strip(".-")[:80] or "page"
            filename = f"browser-{safe_host}.png"
            attachment = await _store_generated_attachment(context, png, filename, "image/png")
            payload["attachment_id"] = str(attachment.id)
            payload["filename"] = filename
            payload["screenshot"] = True
            suffix = ", скриншот приложен"
    return SkillResult(
        summary=f"Страница открыта: {len(text)} символов{suffix}",
        payload=payload,
    )


def _browser_fallback_allowed(message: str) -> bool:
    """Use the isolated browser when a plain fetch is blocked/unavailable (not 404)."""
    low = message.lower()
    return any(
        token in low
        for token in (
            "http 401",
            "http 403",
            "http 429",
            "http 5",
            "не удалось загрузить страницу",
        )
    )


async def _fetch_public_with_fallback(
    context: SkillContext,
    url: str,
    *,
    max_chars: int,
    offset: int,
    settings: Settings,
) -> dict[str, Any]:
    """Fetch a public URL; on 401/403/429/5xx/network failure render via browser."""
    from app.services.errors import ValidationError
    from app.services.url_fetch import fetch_url as fetch_public_url

    try:
        return await fetch_public_url(url, max_chars=max_chars, offset=offset)
    except ValidationError as exc:
        if offset != 0 or not settings.browser_ready or not _browser_fallback_allowed(str(exc)):
            raise
        from app.services.browser_render import BrowserError, render_page

        try:
            rendered = await render_page(
                url,
                max_chars=max_chars,
                screenshot=False,
                settings=settings,
            )
        except BrowserError:
            raise exc from None
        text = str(rendered.get("text") or "")
        return {
            "url": rendered.get("final_url") or rendered.get("url") or url,
            "title": rendered.get("title") or "",
            "content_type": "text/html",
            "text": text,
            "offset": 0,
            "truncated": bool(rendered.get("truncated")) or len(text) >= max_chars,
            "next_offset": None,
            "fallback": "browser",
        }


async def fetch_url(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Fetch public http(s) URL(s) as readable text (SSRF-safe, charset/paging).

    Single `url` keeps the historical payload shape. `urls` (2–5 addresses)
    fetches pages concurrently in one tool round and returns `{results: [...]}`.
    """
    from app.services.errors import ValidationError
    from app.services.fetch_rate_limit import FetchRateLimitError, enforce_fetch_rate_limit

    data = _as_object(arguments)
    raw_urls = data.get("urls")
    url = _string_arg(data, "url")
    max_chars = _int_arg(data, "max_chars", default=6000, minimum=500, maximum=20_000)
    offset = _int_arg(data, "offset", default=0, minimum=0, maximum=10_000_000)
    settings = context.settings or get_settings()

    def consume_limit() -> None:
        try:
            enforce_fetch_rate_limit(context.user, settings)
        except FetchRateLimitError as exc:
            raise SkillError(str(exc)) from exc

    if raw_urls is not None:
        if url:
            raise SkillError("укажи либо url, либо urls — не оба сразу")
        if not isinstance(raw_urls, list) or not raw_urls:
            raise SkillError("urls должен быть непустым массивом строк (1–5)")
        if len(raw_urls) > 5:
            raise SkillError("urls: не более 5 адресов за один вызов")
        urls: list[str] = []
        for item in raw_urls:
            if not isinstance(item, str) or not item.strip():
                raise SkillError("каждый элемент urls должен быть непустой строкой")
            if len(item) > 2000:
                raise SkillError("url длиннее 2000 символов")
            urls.append(item.strip())
        for _ in urls:
            consume_limit()

        async def fetch_one(item_url: str) -> dict[str, Any]:
            try:
                result = await _fetch_public_with_fallback(
                    context,
                    item_url,
                    max_chars=max_chars,
                    offset=offset,
                    settings=settings,
                )
            except ValidationError as exc:
                return {"url": item_url, "error": str(exc)}
            except Exception as exc:  # noqa: BLE001 - one URL must not break the batch
                return {"url": item_url, "error": f"ошибка загрузки: {type(exc).__name__}"}
            text = str(result.get("text") or "")
            payload: dict[str, Any] = {
                "url": result.get("url") or item_url,
                "title": result.get("title") or "",
                "content_type": result.get("content_type") or "text/plain",
                "content": text,
                "offset": result.get("offset", offset),
                "truncated": bool(result.get("truncated")),
                "next_offset": result.get("next_offset"),
                "error": None,
            }
            if result.get("fallback"):
                payload["fallback"] = result["fallback"]
            return payload

        items = await asyncio.gather(*(fetch_one(item_url) for item_url in urls))
        ok = sum(1 for item in items if not item.get("error"))
        if ok == 0:
            raise SkillError(str(items[0].get("error") or "не удалось загрузить страницы"))
        return SkillResult(
            summary=f"Загружено страниц: {ok}/{len(items)}",
            payload={"results": items},
        )

    if not url:
        raise SkillError("нужен url или urls")
    consume_limit()
    try:
        result = await _fetch_public_with_fallback(
            context,
            url,
            max_chars=max_chars,
            offset=offset,
            settings=settings,
        )
    except ValidationError as exc:
        raise SkillError(str(exc)) from exc
    text = str(result.get("text") or "")
    next_offset = result.get("next_offset")
    suffix = ""
    if next_offset is not None:
        suffix = f" (продолжение: offset={next_offset})"
    if result.get("fallback"):
        suffix += " (через резервный браузер)"
    payload: dict[str, Any] = {
        "url": result.get("url") or url,
        "title": result.get("title") or "",
        "content_type": result.get("content_type") or "text/plain",
        "content": text,
        "offset": result.get("offset", offset),
        "truncated": bool(result.get("truncated")),
        "next_offset": next_offset,
    }
    if result.get("fallback"):
        payload["fallback"] = result["fallback"]
    return SkillResult(
        summary=f"Загружено {len(text)} символов{suffix}",
        payload=payload,
    )


async def research(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Search the web with several queries and return sources with page excerpts."""
    from app.services.fetch_rate_limit import FetchRateLimitError, enforce_fetch_rate_limit
    from app.services.research import ResearchError, run_research
    from app.services.web_search import WebSearchError, run_web_search_for_user

    data = _as_object(arguments)
    query = _string_arg(data, "query", required=True, max_length=400)
    raw_queries = data.get("queries")
    extra_queries: list[str] = []
    if raw_queries is not None:
        if not isinstance(raw_queries, list):
            raise SkillError("queries должен быть массивом строк")
        # Models occasionally send more than the schema's three extra queries;
        # clamping is friendlier than failing the whole research call.
        if len(raw_queries) > 3:
            logger.info("research: clamped %d extra queries to 3", len(raw_queries) - 3)
        for item in raw_queries[:3]:
            if not isinstance(item, str) or not item.strip():
                raise SkillError("каждый запрос в queries должен быть непустой строкой")
            cleaned = item.strip()
            if len(cleaned) > 400:
                raise SkillError("запрос в queries длиннее 400 символов")
            extra_queries.append(cleaned)
    max_sources = _int_arg(data, "max_sources", default=3, minimum=1, maximum=5)
    settings = context.settings or get_settings()
    try:
        enforce_fetch_rate_limit(context.user, settings)
    except FetchRateLimitError as exc:
        raise SkillError(str(exc)) from exc
    if not settings.web_search_ready:
        raise SkillError("веб-поиск не настроен")

    user_id = str(context.user.id) if context.user is not None else None

    async def search_fn(search_query: str, limit: int) -> list[dict[str, Any]]:
        return await run_web_search_for_user(settings, search_query, limit, user_id=user_id)

    async def fetch_fn(page_url: str, *, max_chars: int = 6000, offset: int = 0) -> dict[str, Any]:
        return await _fetch_public_with_fallback(
            context,
            page_url,
            max_chars=max_chars,
            offset=offset,
            settings=settings,
        )

    try:
        result = await run_research(
            query or "",
            extra_queries,
            max_sources=max_sources,
            search_fn=search_fn,
            fetch_fn=fetch_fn,
        )
    except ResearchError as exc:
        raise SkillError(str(exc)) from exc
    except WebSearchError as exc:
        message = str(exc)
        if "not configured" in message.lower():
            message = "веб-поиск не настроен"
        raise SkillError(message) from exc
    sources = result.get("sources") or []
    return SkillResult(
        summary=f"источников {len(sources)}, страниц {result.get('pages_fetched', 0)}",
        payload=result,
    )


async def update_plan(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Replace the chat's persistent plan (Focus Chain)."""
    conversation = context.conversation
    if conversation is None:
        raise SkillError("план доступен только внутри чата")
    data = _as_object(arguments)
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, list) or not (1 <= len(raw_steps) <= 20):
        raise SkillError("steps must be an array of 1..20 items")
    cleaned: list[dict[str, str]] = []
    for item in raw_steps:
        if not isinstance(item, dict):
            raise SkillError("each step must be an object {text, status}")
        text = str(item.get("text") or "").strip()
        if not text:
            raise SkillError("step text must not be empty")
        status = str(item.get("status") or "pending")
        if status not in ("pending", "in_progress", "done"):
            raise SkillError("step status must be pending, in_progress or done")
        cleaned.append({"text": text[:200], "status": status})
    conversation.plan = cleaned
    await context.session.commit()
    return SkillResult(
        summary=f"План обновлён: {len(cleaned)} шаг(ов)",
        payload={"steps": cleaned},
    )


async def run_subagent(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Run one isolated role as a subagent and return only its final result.

    OpenCode-style ``task`` tool: the subagent gets its own system prompt and
    sees only ``task`` (no main-thread history); usage is recorded as ``subagent``
    aux usage and no extra messages are written into the current chat.
    """
    from app.catalog.loader import get_agent
    from app.models.chat import CONVERSATION_MODE_FLOW
    from app.services.provider_resolution import resolve_conversation_provider
    from app.services.role_chain import run_role_chain as _run_chain

    if context.conversation.mode == CONVERSATION_MODE_FLOW:
        raise SkillError("в режиме «Флоу» субагент недоступен")
    data = _as_object(arguments)
    task = _string_arg(data, "task", required=True, max_length=8000)
    if task is None:  # pragma: no cover - _string_arg raises for missing/empty
        raise SkillError("argument 'task' is required")
    role = _string_arg(data, "role", max_length=64) or "researcher"
    if get_agent(role) is None:
        raise SkillError(f"неизвестная роль субагента: {role}")
    settings = context.settings or get_settings()
    try:
        resolved = await resolve_conversation_provider(
            context.session, settings, context.conversation
        )
    except Exception as exc:  # ProviderConfigurationError et al.
        raise SkillError(f"провайдер недоступен: {exc}") from exc

    final_text = ""
    input_tokens = 0
    output_tokens = 0
    cost_rub = 0.0
    async for event in _run_chain(
        context.session,
        resolved.provider,
        settings,
        context.user,
        context.conversation,
        task,
        roles=[role],
        persist=False,
    ):
        if event.kind == "error":
            raise SkillError(event.error or "ошибка субагента")
        if event.kind == "done":
            final_text = event.text or ""
            input_tokens = event.input_tokens
            output_tokens = event.output_tokens
            cost_rub = event.cost_rub
    if not final_text.strip():
        raise SkillError("субагент вернул пустой ответ")
    max_chars = 8000
    truncated = len(final_text) > max_chars
    summary = f"субагент «{role}»: {len(final_text)} симв."
    return SkillResult(
        summary=summary,
        payload={
            "role": role,
            "text": final_text[:max_chars],
            "truncated": truncated,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_rub": cost_rub,
            },
        },
    )


_UI_INTERACTION_GUIDE = """Спецификация взаимодействия (заполни до кода):
1. State: покой, ввод, промежуточные состояния, условие завершения, отмена, фокус после.
2. Layout: что остаётся неподвижным; границы, обрезка, выравнивание и переносы в начале и конце.
3. Motion: отдельно отслеживание жеста/ввода и анимация отпускания; старт, пик, затухание.
4. Style: привязка к нашим токенам/компонентам, контраст, оригинальные ассеты.
5. Accessibility: альтернатива жесту клавиатурой/кнопкой, фокус, объявление изменений,
   prefers-reduced-motion.
6. Resilience: прерванный ввод, быстрое повторение, длинные подписи, медленный/ошибочный ответ.

Проверка перед завершением: narrow/wide размеры, клавиатура, reduced-motion, повторное действие;
не блокируй главное действие декоративной анимацией; не копируй чужие видео/ассеты/брендинг."""


async def read_skill_resource(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Read one bundled resource of a bound user skill on demand."""
    from app.services.user_skills import list_user_skills_for_agent

    data = _as_object(arguments)
    skill_ref = _string_arg(data, "skill", required=True, max_length=120) or ""
    path = (_string_arg(data, "path", required=True, max_length=200) or "").replace("\\", "/")
    path = path.strip().lstrip("/")
    skills = await list_user_skills_for_agent(
        context.session, context.user.id, context.conversation.agent_key
    )
    match = next(
        (
            item
            for item in skills
            if item.key.lower() == skill_ref.lower() or item.name.lower() == skill_ref.lower()
        ),
        None,
    )
    if match is None:
        raise SkillError("навык не найден среди подключённых к этому чату")
    resources = match.resources if isinstance(match.resources, dict) else {}
    content = resources.get(path)
    if content is None:
        raise SkillError(f"ресурс не найден: {path}")
    limit = 12_000
    return SkillResult(
        summary=f"{match.name}: {path} ({len(content)} симв.)",
        payload={
            "skill": match.key,
            "path": path,
            "content": content[:limit],
            "truncated": len(content) > limit,
        },
    )


async def ui_interaction_design(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Return the interaction-design checklist for UI/animation tasks."""
    data = _as_object(arguments)
    task = _string_arg(data, "task", max_length=2000) or ""
    return SkillResult(
        summary="Чек-лист взаимодействия и шаблон спецификации",
        payload={"task": task, "checklist": _UI_INTERACTION_GUIDE},
    )


async def assistant_list_news(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import news as news_service

    data = _as_object(arguments)
    topic = _string_arg(data, "topic")
    unread_only = bool(data.get("unread_only", False))
    items, total = await news_service.list_items(
        context.session, context.user, topic=topic, unread_only=unread_only, limit=50
    )
    return SkillResult(
        summary=f"Новостей: {len(items)}",
        payload={
            "items": [
                {
                    "id": str(item.id),
                    "title": item.title,
                    "url": item.url,
                    "published_at": item.published_at.isoformat() if item.published_at else None,
                    "topics": list(item.topics) if item.topics else [],
                    "read": item.read,
                }
                for item in items
            ],
            "total": total,
        },
    )


async def assistant_news_digest(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import news as news_service

    data = _as_object(arguments)
    raw_topics = data.get("topics")
    topics: list[str] | None = None
    if isinstance(raw_topics, list):
        topics = [str(topic) for topic in raw_topics if str(topic).strip()]
    digest = await news_service.build_digest(context.session, context.user, topics=topics)
    return SkillResult(
        summary=f"Дайджест: разделов {len(digest.sections)}, новостей {digest.total}",
        payload={
            "sections": [
                {
                    "topic": section.topic,
                    "items": [{"title": item.title, "url": item.url} for item in section.items],
                }
                for section in digest.sections
            ],
            "total": digest.total,
        },
    )


async def assistant_add_news_source(
    context: SkillContext, arguments: dict[str, Any]
) -> SkillResult:
    from app.schemas.news import NewsSourceCreate
    from app.services import news as news_service

    data = _as_object(arguments)
    fields: dict[str, Any] = {
        "name": _string_arg(data, "name", required=True),
        "url": _string_arg(data, "url", required=True),
    }
    kind = _string_arg(data, "kind")
    if kind is not None:
        fields["kind"] = kind
    raw_topics = data.get("topics")
    if isinstance(raw_topics, list):
        fields["topics"] = [str(topic) for topic in raw_topics if str(topic).strip()]
    try:
        payload = NewsSourceCreate.model_validate(fields)
    except PydanticValidationError as exc:
        raise SkillError(str(exc)) from exc
    row = await news_service.create_source(context.session, context.user, payload)
    return SkillResult(
        summary=f"Добавлен источник новостей «{row.name}»",
        payload={"source": {"id": str(row.id), "name": row.name, "url": row.url}},
    )


async def assistant_remove_news_source(
    context: SkillContext, arguments: dict[str, Any]
) -> SkillResult:
    from app.services import news as news_service

    data = _as_object(arguments)
    source_id = _string_arg(data, "source_id", required=True)
    try:
        uuid_value = uuid.UUID(source_id)
    except ValueError as exc:
        raise SkillError("source_id must be a UUID") from exc
    await news_service.delete_source(context.session, context.user, uuid_value)
    return SkillResult(summary="Источник новостей удалён", payload={"source_id": source_id})


async def assistant_list_tasks(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import assistant as service

    data = _as_object(arguments)
    items, total = await service.list_tasks(
        context.session,
        context.user,
        status=_string_arg(data, "status"),
        category=_string_arg(data, "category"),
        due_from=_parse_dt(_string_arg(data, "due_from")),
        due_to=_parse_dt(_string_arg(data, "due_to")),
        q=_string_arg(data, "q"),
        limit=_int_arg(data, "limit", default=20, minimum=1, maximum=100),
    )
    return SkillResult(
        summary=f"Дел найдено: {total}",
        payload={"total": total, "items": [_task_summary(item) for item in items]},
    )


async def assistant_get_task(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import assistant as service

    data = _as_object(arguments)
    task = await service.get_task(
        context.session, context.user, _uuid_arg(data, "task_id", required=True)
    )
    return SkillResult(summary=f"Дело «{task.title}»", payload={"task": _task_summary(task)})


async def assistant_update_task(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.assistant import TaskUpdate
    from app.services import assistant as service

    data = _as_object(arguments)
    fields: dict[str, Any] = {}
    for key in ("title", "description", "priority", "due_window", "due_note", "status", "category"):
        value = _string_arg(data, key)
        if value is not None:
            fields[key] = value
    if "due_at" in data:
        fields["due_at"] = _parse_dt(_string_arg(data, "due_at"))
    for key in ("goal_id", "event_id"):
        if key in data:
            fields[key] = _uuid_arg(data, key)
    try:
        payload = TaskUpdate.model_validate(fields)
    except PydanticValidationError as exc:
        raise SkillError(str(exc)) from exc
    task = await service.update_task(
        context.session, context.user, _uuid_arg(data, "task_id", required=True), payload
    )
    return SkillResult(
        summary=f"Дело «{task.title}» обновлено", payload={"task": _task_summary(task)}
    )


async def assistant_complete_task(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import assistant as service

    data = _as_object(arguments)
    task = await service.complete_task(
        context.session, context.user, _uuid_arg(data, "task_id", required=True)
    )
    return SkillResult(
        summary=f"Дело «{task.title}» выполнено", payload={"task": _task_summary(task)}
    )


async def assistant_delete_task(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import assistant as service

    data = _as_object(arguments)
    await service.delete_task(
        context.session, context.user, _uuid_arg(data, "task_id", required=True)
    )
    return SkillResult(summary="Дело удалено", payload={"deleted": True})


async def assistant_create_goal(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.assistant import GoalCreate
    from app.services import assistant as service

    data = _as_object(arguments)
    fields: dict[str, Any] = {"title": _string_arg(data, "title", required=True)}
    for key in ("description", "horizon", "status"):
        value = _string_arg(data, key)
        if value is not None:
            fields[key] = value
    try:
        payload = GoalCreate.model_validate(fields)
    except PydanticValidationError as exc:
        raise SkillError(str(exc)) from exc
    goal = await service.create_goal(context.session, context.user, payload)
    return SkillResult(
        summary=f"Создан план «{goal.title}»",
        payload={"goal": {"id": str(goal.id), "title": goal.title, "horizon": goal.horizon}},
    )


async def assistant_list_goals(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import assistant as service

    data = _as_object(arguments)
    goals = await service.list_goals(
        context.session,
        context.user,
        status=_string_arg(data, "status"),
        horizon=_string_arg(data, "horizon"),
    )
    return SkillResult(
        summary=f"Планов: {len(goals)}",
        payload={
            "items": [
                {
                    "id": str(goal.id),
                    "title": goal.title,
                    "status": goal.status,
                    "horizon": goal.horizon,
                }
                for goal in goals
            ]
        },
    )


async def assistant_create_event(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.assistant import EventCreate
    from app.services import assistant as service

    data = _as_object(arguments)
    starts_at = _parse_dt(_string_arg(data, "starts_at", required=True))
    if starts_at is None:
        raise SkillError("starts_at is required")
    fields: dict[str, Any] = {
        "title": _string_arg(data, "title", required=True),
        "starts_at": starts_at,
        "ends_at": _parse_dt(_string_arg(data, "ends_at")),
        "location": _string_arg(data, "location"),
        "note": _string_arg(data, "note"),
    }
    reminder = _optional_int(data, "reminder_minutes", minimum=0, maximum=10080)
    if reminder is not None:
        fields["reminder_minutes"] = reminder
    try:
        payload = EventCreate.model_validate(fields)
    except PydanticValidationError as exc:
        raise SkillError(str(exc)) from exc
    event = await service.create_event(context.session, context.user, payload)
    return SkillResult(
        summary=f"Создано событие «{event.title}»", payload={"event": _event_summary(event)}
    )


async def assistant_list_events(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import assistant as service

    data = _as_object(arguments)
    events = await service.list_events(
        context.session,
        context.user,
        date_from=_parse_dt(_string_arg(data, "from")),
        date_to=_parse_dt(_string_arg(data, "to")),
    )
    return SkillResult(
        summary=f"Событий: {len(events)}",
        payload={"items": [_event_summary(event) for event in events]},
    )


async def assistant_update_event(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.assistant import EventUpdate
    from app.services import assistant as service

    data = _as_object(arguments)
    fields: dict[str, Any] = {}
    for key in ("title", "location", "note"):
        value = _string_arg(data, key)
        if value is not None:
            fields[key] = value
    for key in ("starts_at", "ends_at"):
        if key in data:
            fields[key] = _parse_dt(_string_arg(data, key))
    reminder = _optional_int(data, "reminder_minutes", minimum=0, maximum=10080)
    if reminder is not None:
        fields["reminder_minutes"] = reminder
    try:
        payload = EventUpdate.model_validate(fields)
    except PydanticValidationError as exc:
        raise SkillError(str(exc)) from exc
    event = await service.update_event(
        context.session, context.user, _uuid_arg(data, "event_id", required=True), payload
    )
    return SkillResult(
        summary=f"Событие «{event.title}» обновлено", payload={"event": _event_summary(event)}
    )


async def assistant_delete_event(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import assistant as service

    data = _as_object(arguments)
    await service.delete_event(
        context.session, context.user, _uuid_arg(data, "event_id", required=True)
    )
    return SkillResult(summary="Событие удалено", payload={"deleted": True})


async def assistant_create_note(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.assistant import NoteCreate
    from app.services import assistant as service

    data = _as_object(arguments)
    raw_tags = data.get("tags")
    tags = [str(item) for item in raw_tags] if isinstance(raw_tags, list) else []
    try:
        payload = NoteCreate.model_validate(
            {
                "title": _string_arg(data, "title"),
                "body": _string_arg(data, "body", required=True),
                "tags": tags,
            }
        )
    except PydanticValidationError as exc:
        raise SkillError(str(exc)) from exc
    note = await service.create_note(context.session, context.user, payload)
    return SkillResult(summary="Заметка сохранена", payload={"note": _note_summary(note)})


async def assistant_search_notes(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import assistant as service

    data = _as_object(arguments)
    notes = await service.list_notes(
        context.session,
        context.user,
        q=_string_arg(data, "q"),
        tag=_string_arg(data, "tag"),
    )
    return SkillResult(
        summary=f"Заметок: {len(notes)}",
        payload={"items": [_note_summary(note) for note in notes]},
    )


async def assistant_update_note(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.schemas.assistant import NoteUpdate
    from app.services import assistant as service

    data = _as_object(arguments)
    fields: dict[str, Any] = {}
    for key in ("title", "body"):
        value = _string_arg(data, key)
        if value is not None:
            fields[key] = value
    raw_tags = data.get("tags")
    if isinstance(raw_tags, list):
        fields["tags"] = [str(item) for item in raw_tags]
    try:
        payload = NoteUpdate.model_validate(fields)
    except PydanticValidationError as exc:
        raise SkillError(str(exc)) from exc
    note = await service.update_note(
        context.session, context.user, _uuid_arg(data, "note_id", required=True), payload
    )
    return SkillResult(summary="Заметка обновлена", payload={"note": _note_summary(note)})


async def assistant_delete_note(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import assistant as service

    data = _as_object(arguments)
    await service.delete_note(
        context.session, context.user, _uuid_arg(data, "note_id", required=True)
    )
    return SkillResult(summary="Заметка удалена", payload={"deleted": True})


async def assistant_extract_promises(
    context: SkillContext, arguments: dict[str, Any]
) -> SkillResult:
    from app.services.promises import extract_promises

    data = _as_object(arguments)
    text = _string_arg(data, "text", required=True)
    hits = extract_promises(text)
    return SkillResult(
        summary=f"Найдено обещаний: {len(hits)}",
        payload={
            "items": [
                {
                    "text": hit.text,
                    "kind": hit.kind,
                    "due_at": hit.due_at,
                    "due_hint": hit.due_hint,
                }
                for hit in hits
            ]
        },
    )


async def assistant_daily_digest(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import assistant as service
    from app.services import news as news_service

    agenda = await service.agenda_today(context.session, context.user)
    news_items, _ = await news_service.list_items(
        context.session, context.user, unread_only=True, limit=5
    )
    summary = (
        f"Сегодня: дел {len(agenda.tasks_today)}, просрочено {len(agenda.tasks_overdue)}, "
        f"событий {len(agenda.events_today)}, новостей {len(news_items)}"
    )
    return SkillResult(
        summary=summary,
        payload={
            "date": agenda.date,
            "tasks_today": [_task_summary(item) for item in agenda.tasks_today],
            "tasks_overdue": [_task_summary(item) for item in agenda.tasks_overdue],
            "events_today": [_event_summary(item) for item in agenda.events_today],
            "news": [
                {"title": item.title, "url": item.url, "topics": list(item.topics or [])}
                for item in news_items
            ],
        },
    )


# --- business tools: unit economics, reconciliation, diff, positioning, matrix -
#
# Deterministic, pure-computation skills for the business roles (accountant,
# documentalist, lawyer, marketer, strategist). No DB writes, no files, no
# network: the model passes the numbers/texts and gets a computed answer back.


def _first_separator_index(line: str) -> int | None:
    positions = [index for index in (line.find(":"), line.find("="), line.find("\t")) if index >= 0]
    return min(positions) if positions else None


def _md_cell(text: str) -> str:
    """Make text safe inside a markdown table cell (escape pipes, flatten newlines)."""
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def _parse_amount(text: str) -> float | None:
    """Parse a money amount: drop currency noise, allow "," as a decimal point."""
    cleaned = text.strip()
    for token in ("₽", "руб", "р."):
        cleaned = cleaned.replace(token, "")
    cleaned = cleaned.replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if not cleaned:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _parse_reconcile_side(text: str) -> tuple[dict[str, float], list[str]]:
    """Parse ``key: amount`` rows (newline or ``;`` separated) into key->amount.

    Rows without a separator, or whose amount is not a number, are returned as
    unparsed strings so the user can see what was skipped.
    """
    entries: dict[str, float] = {}
    unparsed: list[str] = []
    for raw_line in re.split(r"[\n;]", text):
        line = raw_line.strip()
        if not line:
            continue
        index = _first_separator_index(line)
        if index is None:
            unparsed.append(line)
            continue
        key = line[:index].strip()
        amount = _parse_amount(line[index + 1 :])
        if not key or amount is None:
            unparsed.append(line)
            continue
        entries[key] = amount
    return entries, unparsed


async def unit_economics(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Compute contribution, margin, break-even and optional revenue/profit."""
    data = _as_object(arguments)
    price = _number_arg(data, "price", required=True, maximum=1_000_000_000_000)
    variable_cost = _number_arg(
        data, "variable_cost", required=True, minimum=0, maximum=1_000_000_000_000
    )
    fee_percent = _number_arg(data, "fee_percent", default=0.0, minimum=0, maximum=100)
    fixed_costs = _number_arg(
        data, "fixed_costs", default=0.0, minimum=0, maximum=1_000_000_000_000
    )
    units = _optional_int(data, "units", minimum=0, maximum=100_000_000)
    if price is None:  # pragma: no cover - _number_arg raises when required
        raise SkillError("argument 'price' is required")
    if price <= 0:
        raise SkillError("argument 'price' must be greater than 0")
    if variable_cost is None or fee_percent is None or fixed_costs is None:  # pragma: no cover
        raise SkillError("arguments 'variable_cost', 'fee_percent', 'fixed_costs' are invalid")

    fee = price * fee_percent / 100
    contribution = price - variable_cost - fee
    margin_percent = round(contribution / price * 100, 1)
    if contribution > 0 and fixed_costs > 0:
        break_even_units: int | None = math.ceil(fixed_costs / contribution)
    elif fixed_costs == 0:
        break_even_units = 0
    else:
        break_even_units = None

    if units is not None:
        revenue: float | None = round(price * units, 2)
        profit: float | None = round(contribution * units - fixed_costs, 2)
    else:
        revenue = None
        profit = None

    # Safety net: never surface inf/nan to the model even if inputs slip past the
    # bounds above (e.g. a huge product of price and units).
    if not math.isfinite(contribution) or any(
        value is not None and not math.isfinite(value) for value in (revenue, profit)
    ):
        raise SkillError("числа слишком большие")

    summary = f"маржа {margin_percent}%"
    if break_even_units is None:
        summary += ", безубыточность не достижима (маржа <= 0)"
    else:
        summary += f", безубыточность {break_even_units} ед."
    return SkillResult(
        summary=summary,
        payload={
            "price": price,
            "variable_cost": variable_cost,
            "fee_percent": fee_percent,
            "fee": round(fee, 2),
            "contribution": round(contribution, 2),
            "margin_percent": margin_percent,
            "fixed_costs": fixed_costs,
            "break_even_units": break_even_units,
            "units": units,
            "revenue": revenue,
            "profit": profit,
        },
    )


_RECONCILE_LIST_CAP = 100


async def reconcile_lists(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Cross-check two ``key: amount`` lists and report matches and differences."""
    data = _as_object(arguments)
    left = _string_arg(data, "left", required=True)
    right = _string_arg(data, "right", required=True)
    label_left = _string_arg(data, "label_left", max_length=40) or "слева"
    label_right = _string_arg(data, "label_right", max_length=40) or "справа"
    tolerance = _number_arg(data, "tolerance", default=0.0, minimum=0)
    if left is None or right is None:  # pragma: no cover - _string_arg raises when required
        raise SkillError("arguments 'left' and 'right' are required")
    if tolerance is None:  # pragma: no cover - default is always set
        tolerance = 0.0
    if len(left) > 50_000 or len(right) > 50_000:
        raise SkillError("each list must be at most 50000 characters")

    entries_left, unparsed_left = _parse_reconcile_side(left)
    entries_right, unparsed_right = _parse_reconcile_side(right)

    matched: list[dict[str, Any]] = []
    mismatch: list[dict[str, Any]] = []
    only_left: list[dict[str, Any]] = []
    only_right: list[dict[str, Any]] = []
    for key, left_value in entries_left.items():
        if key not in entries_right:
            only_left.append({"key": key, "value": round(left_value, 2)})
            continue
        right_value = entries_right[key]
        if abs(left_value - right_value) <= tolerance:
            matched.append(
                {"key": key, "left": round(left_value, 2), "right": round(right_value, 2)}
            )
        else:
            mismatch.append(
                {
                    "key": key,
                    "left": round(left_value, 2),
                    "right": round(right_value, 2),
                    "diff": round(left_value - right_value, 2),
                }
            )
    for key, right_value in entries_right.items():
        if key not in entries_left:
            only_right.append({"key": key, "value": round(right_value, 2)})

    counts = {
        "matched": len(matched),
        "mismatch": len(mismatch),
        "only_left": len(only_left),
        "only_right": len(only_right),
    }
    summary = (
        f"«{label_left}» ↔ «{label_right}»: совпало {counts['matched']}, "
        f"расхождения {counts['mismatch']}, только слева {counts['only_left']}, "
        f"только справа {counts['only_right']}"
    )
    return SkillResult(
        summary=summary,
        payload={
            "label_left": label_left,
            "label_right": label_right,
            "tolerance": tolerance,
            "matched": matched[:_RECONCILE_LIST_CAP],
            "mismatch": mismatch[:_RECONCILE_LIST_CAP],
            "only_left": only_left[:_RECONCILE_LIST_CAP],
            "only_right": only_right[:_RECONCILE_LIST_CAP],
            "unparsed_left": unparsed_left[:_RECONCILE_LIST_CAP],
            "unparsed_right": unparsed_right[:_RECONCILE_LIST_CAP],
            "counts": counts,
        },
    )


async def doc_diff(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Return a unified diff between two texts plus added/removed line counts."""
    data = _as_object(arguments)
    left = _string_arg(data, "left", required=True)
    right = _string_arg(data, "right", required=True)
    context_lines = _int_arg(data, "context", default=0, minimum=0, maximum=5)
    max_lines = _int_arg(data, "max_lines", default=200, minimum=1, maximum=1000)
    if left is None or right is None:  # pragma: no cover - _string_arg raises when required
        raise SkillError("arguments 'left' and 'right' are required")
    if len(left) > 200_000 or len(right) > 200_000:
        raise SkillError("each text must be at most 200000 characters")

    diff_lines = list(
        difflib.unified_diff(
            left.splitlines(),
            right.splitlines(),
            lineterm="",
            n=context_lines,
        )
    )
    added = sum(1 for line in diff_lines if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff_lines if line.startswith("-") and not line.startswith("---"))
    return SkillResult(
        summary=f"добавлено {added}, удалено {removed} строк",
        payload={
            "added": added,
            "removed": removed,
            "diff": "\n".join(diff_lines[:max_lines]),
        },
    )


async def positioning_statement(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Assemble a positioning statement and a markdown field table."""
    data = _as_object(arguments)
    target = _string_arg(data, "target", required=True, max_length=300)
    need = _string_arg(data, "need", required=True, max_length=500)
    product = _string_arg(data, "product", required=True, max_length=300)
    benefit = _string_arg(data, "benefit", required=True, max_length=500)
    alternative = _string_arg(data, "alternative", max_length=300)
    proof = _string_arg(data, "proof", max_length=500)
    if target is None or need is None or product is None or benefit is None:
        raise SkillError("arguments 'target', 'need', 'product' and 'benefit' are required")

    statement = f"Для {target}, которые {need}, {product} даёт {benefit}"
    statement += f", в отличие от {alternative}." if alternative else "."

    rows = [
        ("Для кого", target),
        ("Проблема", need),
        ("Категория", product),
        ("Выгода", benefit),
        ("Отличие", alternative or "—"),
        ("Подтверждение", proof or "—"),
    ]
    markdown_lines = ["| Поле | Значение |", "| --- | --- |"]
    markdown_lines.extend(f"| {label} | {_md_cell(value)} |" for label, value in rows)
    return SkillResult(
        summary=f"позиционирование собрано: {product}",
        payload={"statement": statement, "markdown": "\n".join(markdown_lines)},
    )


async def competency_matrix(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Score candidates against weighted criteria and rank them."""
    data = _as_object(arguments)
    role = _string_arg(data, "role", required=True, max_length=200)
    raw_criteria = data.get("criteria")
    if not isinstance(raw_criteria, list) or not (1 <= len(raw_criteria) <= 20):
        raise SkillError("criteria must be an array of 1..20 items")

    criteria: list[dict[str, Any]] = []
    total_weight = 0.0
    for index, raw in enumerate(raw_criteria):
        if not isinstance(raw, dict):
            raise SkillError(f"criteria[{index}] must be an object")
        name = _string_arg(raw, "name", required=True, max_length=120)
        weight = _number_arg(raw, "weight", required=True)
        if weight is None:  # pragma: no cover - _number_arg raises when required
            raise SkillError(f"criteria[{index}].weight is required")
        if weight <= 0:
            raise SkillError(f"criteria[{index}].weight must be greater than 0")
        criteria.append({"name": name, "weight": weight})
        total_weight += weight
    if total_weight <= 0:  # pragma: no cover - weights are all > 0 above
        raise SkillError("criteria weights must sum to a positive value")
    for item in criteria:
        item["weight_percent"] = round(item["weight"] / total_weight * 100, 1)

    raw_candidates = data.get("candidates")
    if raw_candidates is None:
        raw_candidates = []
    if not isinstance(raw_candidates, list):
        raise SkillError("candidates must be an array")
    if len(raw_candidates) > 30:
        raise SkillError("candidates must contain at most 30 items")

    scored: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_candidates):
        if not isinstance(raw, dict):
            raise SkillError(f"candidates[{index}] must be an object")
        name = _string_arg(raw, "name", required=True, max_length=120)
        raw_scores = raw.get("scores")
        if raw_scores is None:
            raw_scores = []
        if not isinstance(raw_scores, list):
            raise SkillError(f"candidates[{index}].scores must be an array")
        if len(raw_scores) > len(criteria):
            raise SkillError(f"candidates[{index}] has more scores than criteria")
        scores: list[float] = []
        for score in raw_scores:
            if isinstance(score, bool) or not isinstance(score, (int, float)):
                raise SkillError(f"candidates[{index}].scores must be numbers")
            value = float(score)
            if not math.isfinite(value) or value < 0 or value > 10:
                raise SkillError(f"candidates[{index}].scores must be between 0 and 10")
            scores.append(value)
        weighted = sum(
            score * criterion["weight"] for score, criterion in zip(scores, criteria, strict=False)
        )
        scored.append({"name": name, "score": round(weighted / total_weight, 2), "scores": scores})

    ranked = sorted(scored, key=lambda candidate: candidate["score"], reverse=True)
    candidates_out: list[dict[str, Any]] = []
    for rank, candidate in enumerate(ranked, start=1):
        candidates_out.append(
            {"name": candidate["name"], "score": candidate["score"], "rank": rank}
        )

    header = ["Кандидат", *[_md_cell(item["name"]) for item in criteria], "Итог"]
    total_percent = round(sum(item["weight_percent"] for item in criteria), 1)
    markdown_lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
        "| "
        + " | ".join(
            ["Вес, %", *[str(item["weight_percent"]) for item in criteria], str(total_percent)]
        )
        + " |",
    ]
    for candidate in ranked:
        cells = [_md_cell(candidate["name"])]
        cells.extend(
            str(candidate["scores"][i]) if i < len(candidate["scores"]) else "—"
            for i in range(len(criteria))
        )
        cells.append(str(candidate["score"]))
        markdown_lines.append("| " + " | ".join(cells) + " |")

    summary = f"матрица «{role}»: {len(criteria)} критериев, {len(candidates_out)} кандидатов"
    if candidates_out:
        best = candidates_out[0]
        summary += f", лучший — {best['name']} ({best['score']})"
    return SkillResult(
        summary=summary,
        payload={
            "role": role,
            "criteria": [
                {
                    "name": item["name"],
                    "weight": item["weight"],
                    "weight_percent": item["weight_percent"],
                }
                for item in criteria
            ],
            "candidates": candidates_out,
            "markdown": "\n".join(markdown_lines),
        },
    )


# --- SSH server management (Step 3.7, S1) ------------------------------------
#
# Owner-only remote servers. Auth material never leaves the backend: skills take
# a profile id, the secret is decrypted per call inside ssh_client and is never
# printed, logged or returned. All remote actions are confirm-gated; dangerous
# commands (reboot/rm -rf/systemctl stop/firewall/docker rm -f) still run after
# confirmation but the UI renders the confirm card as critical (red) and the run
# is logged with the command masked.

_SSH_MAX_COMMAND_CHARS = 4000
_SSH_MAX_FILE_CHARS = 512_000


async def _ssh_connection_arg(context: SkillContext, arguments: dict[str, Any]):
    from app.services.server_connections import find_connection

    data = _as_object(arguments)
    connection_id = _uuid_arg(data, "connection_id", required=True)
    if connection_id is None:  # pragma: no cover - _uuid_arg raises for missing
        raise SkillError("argument 'connection_id' is required")
    connection = await find_connection(context.session, context.user.id, connection_id)
    if connection is None:
        # Same message for missing and foreign profiles: no existence leak.
        raise SkillError("профиль сервера не найден")
    return connection


def _ssh_mask_values(connection, settings) -> dict[str, str]:
    from app.services.ssh_client import mask_values

    return mask_values(connection, settings.secrets_key)


def _ssh_log_args(connection, command: str, values: dict[str, str]) -> dict[str, Any]:
    from app.services.ssh_client import masked_command

    return {
        "connection_id": str(connection.id),
        "host": connection.host,
        "command": masked_command(command, values),
    }


async def ssh_list(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    _as_object(arguments)
    from app.services.server_connections import list_connections

    items = [
        {
            "id": str(item.id),
            "name": item.name,
            "host": item.host,
            "port": item.port,
            "username": item.username,
            "auth_kind": item.auth_kind,
            "has_auth": item.has_auth,
        }
        for item in await list_connections(context.session, context.user)
    ]
    return SkillResult(
        summary=f"серверов: {len(items)}",
        payload={"items": items},
    )


async def ssh_run(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services.ssh_client import (
        SSHError,
        is_dangerous_command,
        masked_command,
        masked_text,
        run_ssh_command,
    )

    data = await _confirm_gate(context, _as_object(arguments), "ssh_run")
    connection = await _ssh_connection_arg(context, data)
    command = _string_arg(data, "command", required=True) or ""
    if len(command) > _SSH_MAX_COMMAND_CHARS:
        raise SkillError(f"command не длиннее {_SSH_MAX_COMMAND_CHARS} символов")
    timeout = _int_arg(data, "timeout", default=30, minimum=1, maximum=120)
    settings = context.settings or get_settings()
    values = _ssh_mask_values(connection, settings)
    dangerous = is_dangerous_command(command)
    try:
        result = await run_ssh_command(connection, settings.secrets_key, command, float(timeout))
    except SSHError as exc:
        await _record_skill_run(
            context,
            "ssh_run",
            _ssh_log_args(connection, command, values),
            "error",
            error=str(exc),
        )
        raise SkillError(str(exc)) from exc
    masked = masked_command(command, values)
    stdout = masked_text(result.stdout, values)
    stderr = masked_text(result.stderr, values)
    summary = f"SSH {connection.name}: код {result.exit_code}, {result.duration} с" + (
        " (таймаут)" if result.timed_out else ""
    )
    await _record_skill_run(
        context,
        "ssh_run",
        _ssh_log_args(connection, command, values),
        "ok" if result.exit_code == 0 and not result.timed_out else "error",
        result=f"exit={result.exit_code} duration={result.duration}s",
        error=None if result.exit_code == 0 else f"stderr: {stderr[:500]}",
    )
    return SkillResult(
        summary=summary,
        payload={
            "connection": connection.name,
            "command": masked,
            "exit_code": result.exit_code,
            "stdout": stdout,
            "stderr": stderr,
            "duration": result.duration,
            "timed_out": result.timed_out,
            "dangerous": dangerous,
        },
    )


async def ssh_write_file(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services.ssh_client import SSHError, write_ssh_file

    data = await _confirm_gate(context, _as_object(arguments), "ssh_write_file")
    connection = await _ssh_connection_arg(context, data)
    path = _string_arg(data, "path", required=True) or ""
    content = _string_arg(data, "content", required=True) or ""
    if len(content) > _SSH_MAX_FILE_CHARS:
        raise SkillError(f"content не длиннее {_SSH_MAX_FILE_CHARS} символов")
    settings = context.settings or get_settings()
    allowed_root = None
    if isinstance(connection.restrictions, dict):
        allowed_root = connection.restrictions.get("sftp_root")
    try:
        await write_ssh_file(
            connection,
            settings.secrets_key,
            path,
            content,
            str(allowed_root) if allowed_root else None,
        )
    except SSHError as exc:
        await _record_skill_run(
            context,
            "ssh_write_file",
            {"connection_id": str(connection.id), "path": path},
            "error",
            error=str(exc),
        )
        raise SkillError(str(exc)) from exc
    summary = f"Файл записан на {connection.name}: {path}"
    await _record_skill_run(
        context,
        "ssh_write_file",
        {"connection_id": str(connection.id), "path": path},
        "ok",
        result=f"{len(content.encode('utf-8'))} bytes",
    )
    return SkillResult(
        summary=summary,
        payload={"connection": connection.name, "path": path, "bytes": len(content)},
    )


async def ssh_daemon(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Run a long-lived service in the background (nohup or a systemd unit)."""
    import shlex

    from app.services.ssh_client import SSHError, masked_text, run_ssh_command, write_ssh_file

    data = await _confirm_gate(context, _as_object(arguments), "ssh_daemon")
    connection = await _ssh_connection_arg(context, data)
    mode = _string_arg(data, "mode", required=True) or ""
    settings = context.settings or get_settings()
    values = _ssh_mask_values(connection, settings)
    try:
        if mode == "nohup":
            command = _string_arg(data, "command", required=True) or ""
            if not command.strip() or "\n" in command:
                raise SkillError("command должен быть одной строкой")
            log_path = (_string_arg(data, "log_path") or f"/var/log/{connection.name}.log").strip()
            wrapped = f"nohup {command} >> {shlex.quote(log_path)} 2>&1 & echo $!"
            result = await run_ssh_command(connection, settings.secrets_key, wrapped, 30.0)
            pid = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
            summary = f"Запущено в фоне на {connection.name} (PID {pid or '?'}), лог: {log_path}"
            payload: dict[str, Any] = {
                "mode": mode,
                "pid": pid or None,
                "log": log_path,
                "exit_code": result.exit_code,
            }
        elif mode == "unit":
            unit = (_string_arg(data, "unit_name", required=True) or "").strip()
            if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", unit):
                raise SkillError("unit_name: латиница/цифры/дефис, начинается с буквы или цифры")
            exec_start = _string_arg(data, "exec_start") or _string_arg(data, "command")
            if not exec_start or "\n" in exec_start:
                raise SkillError("нужна одна строка запуска (exec_start или command)")
            workdir = _string_arg(data, "workdir") or f"/opt/{unit}"
            user = _string_arg(data, "user") or "root"
            unit_text = _ss_systemd(unit, exec_start, workdir, user)
            unit_path = f"/etc/systemd/system/{unit}.service"
            await write_ssh_file(connection, settings.secrets_key, unit_path, unit_text)
            reload_cmd = "systemctl daemon-reload && systemctl enable --now " + shlex.quote(
                f"{unit}.service"
            )
            result = await run_ssh_command(connection, settings.secrets_key, reload_cmd, 60.0)
            stderr = masked_text(result.stderr, values)
            if result.exit_code != 0:
                raise SkillError(f"systemctl завершился с кодом {result.exit_code}: {stderr[:500]}")
            summary = f"Юнит {unit}.service установлен и запущен на {connection.name}"
            payload = {"mode": mode, "unit": unit, "path": unit_path}
        else:
            raise SkillError("mode должен быть 'nohup' или 'unit'")
    except SSHError as exc:
        await _record_skill_run(
            context,
            "ssh_daemon",
            {"connection_id": str(connection.id), "mode": mode},
            "error",
            error=str(exc),
        )
        raise SkillError(str(exc)) from exc
    await _record_skill_run(
        context,
        "ssh_daemon",
        {"connection_id": str(connection.id), "mode": mode},
        "ok",
        result=summary,
    )
    return SkillResult(summary=summary, payload=payload)


# --- automations (Stage 7) ----------------------------------------------------
#
# The secretary can schedule a prompt to run later (one-shot or repeating). The
# server enqueues it as a normal durable turn, so it fires even with no browser
# open. Creating and cancelling require confirmation; listing is safe.


def _automation_summary(row) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "title": row.title,
        "next_run_at": row.next_run_at.isoformat(),
        "interval_seconds": row.interval_seconds,
        "enabled": row.enabled,
    }


async def schedule_prompt(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import automations
    from app.services.errors import ValidationError as _ValidationError

    if context.settings is None or not automations.enabled(context.settings):
        raise SkillError("автоматизации выключены на сервере")
    data = await _confirm_gate(context, _as_object(arguments), "schedule_prompt")
    content = _string_arg(data, "content") or _string_arg(data, "prompt")
    if not content:
        raise SkillError("нужен content — текст поручения, которое выполнить по расписанию")
    run_at = _parse_dt(_string_arg(data, "run_at"))
    if run_at is None:
        raise SkillError(
            "нужен run_at — дата/время запуска в ISO 8601 (например 2026-12-05T09:00:00+03:00)"
        )
    interval: int | None = None
    if data.get("interval_seconds") is not None:
        interval = _int_arg(data, "interval_seconds", default=0, minimum=60, maximum=7 * 24 * 3600)
    title = _string_arg(data, "title") or content[:60]
    model = _string_arg(data, "model")
    try:
        row = await automations.create_prompt(
            context.session,
            context.user,
            context.conversation,
            title=title,
            content=content,
            run_at=run_at,
            interval_seconds=interval,
            model=model,
            created_by="assistant",
        )
    except _ValidationError as exc:
        raise SkillError(str(exc)) from exc
    repeat = f", повтор каждые {row.interval_seconds} с" if row.interval_seconds else ""
    return SkillResult(
        summary=f"Запланировано «{row.title}» на {row.next_run_at.isoformat()}{repeat}",
        payload={"automation": _automation_summary(row)},
    )


async def list_automations(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import automations

    if context.settings is None or not automations.enabled(context.settings):
        raise SkillError("автоматизации выключены на сервере")
    rows = await automations.list_prompts(
        context.session, context.user, conversation_id=context.conversation.id
    )
    items = [_automation_summary(row) for row in rows]
    return SkillResult(
        summary=f"Запланированных поручений: {len(items)}",
        payload={"items": items},
    )


async def cancel_automation(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    from app.services import automations

    if context.settings is None or not automations.enabled(context.settings):
        raise SkillError("автоматизации выключены на сервере")
    data = await _confirm_gate(context, _as_object(arguments), "cancel_automation")
    prompt_id = _uuid_arg(data, "id")
    if prompt_id is None:
        title = _string_arg(data, "title")
        if not title:
            raise SkillError("нужен id или title запланированного поручения")
        rows = await automations.list_prompts(
            context.session, context.user, conversation_id=context.conversation.id
        )
        matches = [row for row in rows if row.title == title]
        if not matches:
            raise SkillError(f"поручение «{title}» не найдено")
        if len(matches) > 1:
            raise SkillError("несколько поручений с таким названием — уточните id")
        prompt_id = matches[0].id
    await automations.delete_prompt(context.session, context.user, prompt_id)
    return SkillResult(summary="Запланированное поручение отменено", payload={"id": str(prompt_id)})


HANDLERS: dict[str, SkillHandler] = {
    "search_history": search_history,
    "search_documents": search_documents,
    "list_project_chats": list_project_chats,
    "get_current_time": get_current_time,
    "web_search": web_search,
    "research": research,
    "get_chat_settings": get_chat_settings,
    "rename_chat": rename_chat,
    "set_chat_preset": set_chat_preset,
    "set_chat_model": set_chat_model,
    "set_chat_pinned": set_chat_pinned,
    "set_chat_archived": set_chat_archived,
    "list_presets": list_presets,
    "list_skills": list_skills,
    "list_models": list_models,
    "create_diagram": create_diagram,
    "render_svg": render_svg,
    "create_chart": create_chart,
    "browser_read": browser_read,
    "fetch_url": fetch_url,
    "update_plan": update_plan,
    "run_subagent": run_subagent,
    "read_skill_resource": read_skill_resource,
    "ui_interaction_design": ui_interaction_design,
    "apply_diff": apply_diff,
    "list_files": list_files,
    "find_files": find_files,
    "search_files": search_files,
    "read_lines": read_lines,
    "edit_file": edit_file,
    "spreadsheet_read": spreadsheet_read,
    "spreadsheet_edit": spreadsheet_edit,
    "doc_read": doc_read,
    "doc_edit": doc_edit,
    "create_folder": create_folder,
    "move_file": move_file,
    "read_chat_file": read_chat_file,
    "delete_file": delete_file,
    "create_checkpoint": create_checkpoint,
    "list_checkpoints": list_checkpoints,
    "restore_checkpoint": restore_checkpoint,
    "git_status": git_status,
    "git_commit": git_commit,
    "run_project_tests": run_project_tests,
    "run_project_build": run_project_build,
    "code_diagnostics": code_diagnostics,
    "doc_generate": doc_generate,
    "generate_image": generate_image,
    "create_drawio": create_drawio,
    "webapp_generate": webapp_generate,
    "server_setup": server_setup,
    "ssh_list": ssh_list,
    "ssh_run": ssh_run,
    "ssh_write_file": ssh_write_file,
    "ssh_daemon": ssh_daemon,
    "run_python": run_python,
    "write_file": write_file,
    "read_file": read_file,
    "sandbox_import": sandbox_import,
    "sandbox_export": sandbox_export,
    "send_file": send_file,
    "list_user_presets": list_user_presets,
    "get_user_preset": get_user_preset,
    "create_user_preset": create_user_preset,
    "update_user_preset": update_user_preset,
    "add_user_role": add_user_role,
    "set_role_skills": set_role_skills,
    "set_preset_overrides": set_preset_overrides,
    "apply_preset_to_chat": apply_preset_to_chat,
    "run_role_chain": run_role_chain,
    "schedule_prompt": schedule_prompt,
    "list_automations": list_automations,
    "cancel_automation": cancel_automation,
    "create_project": create_project,
    "list_projects": list_projects,
    "move_chat_to_project": move_chat_to_project,
    "create_task": assistant_create_task,
    "list_tasks": assistant_list_tasks,
    "get_task": assistant_get_task,
    "update_task": assistant_update_task,
    "complete_task": assistant_complete_task,
    "delete_task": assistant_delete_task,
    "create_goal": assistant_create_goal,
    "list_goals": assistant_list_goals,
    "create_event": assistant_create_event,
    "list_events": assistant_list_events,
    "update_event": assistant_update_event,
    "delete_event": assistant_delete_event,
    "create_note": assistant_create_note,
    "search_notes": assistant_search_notes,
    "update_note": assistant_update_note,
    "delete_note": assistant_delete_note,
    "daily_digest": assistant_daily_digest,
    "create_task_list": assistant_create_task_list,
    "list_task_lists": assistant_list_task_lists,
    "extract_promises": assistant_extract_promises,
    "list_news": assistant_list_news,
    "news_digest": assistant_news_digest,
    "add_news_source": assistant_add_news_source,
    "remove_news_source": assistant_remove_news_source,
    "unit_economics": unit_economics,
    "reconcile_lists": reconcile_lists,
    "doc_diff": doc_diff,
    "positioning_statement": positioning_statement,
    "competency_matrix": competency_matrix,
}


def get_handler(key: str) -> SkillHandler | None:
    return HANDLERS.get(key)
