from __future__ import annotations

import csv
import uuid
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
    return cleaned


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


def _bool_arg(arguments: dict[str, Any], name: str, *, required: bool = False) -> bool | None:
    value = arguments.get(name)
    if value is None:
        if required:
            raise SkillError(f"argument '{name}' is required")
        return None
    if not isinstance(value, bool):
        raise SkillError(f"argument '{name}' must be a boolean")
    return value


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
    from app.services.web_search import WebSearchError, run_web_search

    data = _as_object(arguments)
    query = _string_arg(data, "query", required=True)
    limit = _int_arg(data, "limit", default=5, minimum=1, maximum=10)
    settings = context.settings or get_settings()
    try:
        results = await run_web_search(settings, query or "", limit)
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


async def set_chat_preset(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    data = _as_object(arguments)
    key = _string_arg(data, "preset_key", required=True)
    if get_preset(key) is None:
        raise SkillError(f"unknown preset key: {key}")
    context.conversation.preset_key = key
    await context.session.commit()
    return SkillResult(summary=f"пресет чата: {key}", payload={"preset_key": key})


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

_CD_BLOCK_H = 60
_CD_GAP = 40
_CD_STEP = _CD_BLOCK_H + _CD_GAP  # 100; between-block gap is always >= 30
_CD_MARGIN_X = 40
_CD_MARGIN_BOTTOM = 40
_CD_TITLE_Y = 30
_CD_TITLE_GAP = 60
_CD_MIN_BLOCK_W = 180

# The SVG is delivered as a real attachment (like doc_generate), not inside the
# tool payload, so it is never subject to the transport's 4000-char result cap.
_CD_EXT = ".svg"
_CD_MIME = "image/svg+xml"
_CD_FALLBACK_NAME = "схема"

_CD_PALETTE = {
    "block_fill": "#cbf1d8",
    "block_stroke": "#9ed4b2",
    "block_text": "#0e5927",
    "title": "#0f172a",
    "arrow": "#64748b",
    "background": "#f9fafb",
    "edge_text": "#334155",
    "group_fill": "#eef2f7",
    "group_stroke": "#cbd5e1",
    "group_text": "#475569",
}


def _escape_xml(text: str) -> str:
    """Escape XML special characters so a label cannot corrupt the SVG."""
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def _round_up_10(value: int) -> int:
    return ((value + 9) // 10) * 10


def _diagram_block_width(nodes: list[dict[str, object]]) -> int:
    label_len = 0
    for node in nodes:
        label_len = max(label_len, len(str(node["label"])))
    return max(200, min(360, _round_up_10(label_len * 8 + 56)))


_CD_ROLE_COLORS = {
    "terminator": ("#d1e9ff", "#9fc6e8", "#00477a"),
    "decision": ("#fbeea3", "#e3d27a", "#7a5900"),
    "process": ("#cbf1d8", "#9ed4b2", "#0e5927"),
}


def _wrap_label(label: str, per_line: int = 24) -> list[str]:
    """Greedy word-wrap; SVG does not wrap text on its own."""
    words = str(label).split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) > per_line and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines or [""]


def _rounded_path(points: list[tuple[int, int]], radius: int = 10) -> str:
    """SVG path through orthogonal points with small rounded corners."""
    if not points:
        return ""
    if len(points) == 1:
        return f"M{points[0][0]},{points[0][1]}"
    parts = [f"M{points[0][0]},{points[0][1]}"]
    for index in range(1, len(points) - 1):
        px, py = points[index - 1]
        cx_, cy_ = points[index]
        nx, ny = points[index + 1]

        # Unit vectors toward each neighbour.
        def unit(ax: int, ay: int, bx: int, by: int) -> tuple[float, float]:
            dx, dy = bx - ax, by - ay
            length = (dx * dx + dy * dy) ** 0.5 or 1.0
            return dx / length, dy / length

        in_x, in_y = unit(px, py, cx_, cy_)
        out_x, out_y = unit(cx_, cy_, nx, ny)
        a_x, a_y = cx_ - in_x * radius, cy_ - in_y * radius
        b_x, b_y = cx_ + out_x * radius, cy_ + out_y * radius
        parts.append(f"L{a_x:.0f},{a_y:.0f}")
        parts.append(f"Q{cx_},{cy_} {b_x:.0f},{b_y:.0f}")
    last_x, last_y = points[-1]
    parts.append(f"L{last_x},{last_y}")
    return " ".join(parts)


def _render_diagram_svg(
    title: str,
    nodes: list[dict[str, object]],
    edges: list[dict[str, object]],
    direction: str,
) -> tuple[str, int, int]:
    """Layered, editorial-style SVG (flow top-down, parallel branches side by side)."""
    pal = _CD_PALETTE
    # Same geometry constants as create_drawio so both formats align exactly.
    block_w = _DIO_BLOCK_W
    block_h = _DIO_BLOCK_H
    gap_y = _DIO_GAP_Y
    gap_x = _DIO_GAP_X
    margin = _DIO_MARGIN
    title_area = 56
    horizontal = direction == "horizontal"
    has_explicit = any(isinstance(n.get("x"), int) and isinstance(n.get("y"), int) for n in nodes)

    layout = _drawio_layers(nodes, edges)
    layer_cols: dict[int, int] = {}
    for layer_index, col in layout.values():
        layer_cols[layer_index] = max(layer_cols.get(layer_index, 0), col + 1)
    max_cols = max(layer_cols.values()) if layer_cols else 1
    max_layer = max(layer_cols) if layer_cols else 0

    if horizontal:
        content_w = (max_layer + 1) * (block_w + gap_x) - gap_x
        content_h = max_cols * (block_h + gap_y) - gap_y
    else:
        content_w = max_cols * (block_w + gap_x) - gap_x
        content_h = (max_layer + 1) * (block_h + gap_y) - gap_y
    width = max(content_w + margin * 2, 360)
    height = title_area + margin + content_h + margin

    if has_explicit:
        # Explicit coordinates: canvas hugs the placed blocks (same as drawio).
        max_x = max(int(n.get("x", 0)) + block_w for n in nodes)
        max_y = max(int(n.get("y", 0)) + block_h for n in nodes)
        width = max(width, max_x + margin)
        height = max(title_area + margin + block_h, max_y + margin)

    # Reserve room on the right for back-edge lanes so loops never leave the canvas.
    back_edges = 0
    for edge in edges:
        src, dst = str(edge["from"]), str(edge["to"])
        if src in layout and dst in layout and layout[dst][0] <= layout[src][0] and src != dst:
            back_edges += 1
    if not horizontal and back_edges and not has_explicit:
        width += 24 + back_edges * 16

    order = {str(n["id"]): i for i, n in enumerate(nodes)}
    total = len(nodes)
    boxes: dict[str, dict[str, int]] = {}
    for node in nodes:
        node_id = str(node["id"])
        if isinstance(node.get("x"), int) and isinstance(node.get("y"), int):
            boxes[node_id] = {"x": int(node["x"]), "y": int(node["y"])}
            continue
        layer_index, col = layout[node_id]
        cols_in_layer = layer_cols[layer_index]
        if horizontal:
            row_h = cols_in_layer * block_h + (cols_in_layer - 1) * gap_y
            x = margin + layer_index * (block_w + gap_x)
            y = title_area + margin + (content_h - row_h) // 2 + col * (block_h + gap_y)
        else:
            row_w = cols_in_layer * block_w + (cols_in_layer - 1) * gap_x
            x = margin + (width - 2 * margin - row_w) // 2 + col * (block_w + gap_x)
            y = title_area + margin + layer_index * (block_h + gap_y)
        boxes[node_id] = {"x": x, "y": y}

    def cx(node_id: str) -> int:
        return boxes[node_id]["x"] + block_w // 2

    def cy(node_id: str) -> int:
        return boxes[node_id]["y"] + block_h // 2

    def top(node_id: str) -> int:
        return boxes[node_id]["y"]

    def bottom(node_id: str) -> int:
        return boxes[node_id]["y"] + block_h

    rightmost = max(boxes[n]["x"] + block_w for n in boxes)

    # Lane bookkeeping so several back-loops on the same side never overlap.
    right_lane = [0]

    marker_id = "cd-arrow"
    out: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="100%" height="auto" role="img" '
        f"font-family=\"'Inter','Segoe UI',system-ui,sans-serif\">",
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="10" fill="{pal["background"]}"/>',
        "<defs>"
        f'<marker id="{marker_id}" markerWidth="10" markerHeight="10" refX="9" refY="3" '
        f'orient="auto" markerUnits="userSpaceOnUse">'
        f'<path d="M0,0 L9,3 L0,6 Z" fill="{pal["arrow"]}"/></marker>'
        '<filter id="cd-shadow" x="-20%" y="-20%" width="140%" height="140%">'
        '<feDropShadow dx="0" dy="3" stdDeviation="4" flood-color="#a0b0c0" '
        'flood-opacity="0.18"/></filter>'
        "</defs>",
    ]

    # Edges first (behind blocks).
    for edge in edges:
        src, dst = str(edge["from"]), str(edge["to"])
        label = str(edge.get("label") or "")
        forward = layout[dst][0] > layout[src][0]
        if horizontal:
            if forward:
                x1, y1 = boxes[src]["x"] + block_w, cy(src)
                x2 = boxes[dst]["x"]
                mid = (x1 + x2) // 2
                if y1 == cy(dst):
                    d = f"M{x1},{y1} L{x2 - 2},{cy(dst)}"
                    lx, ly = mid, y1
                else:
                    d = _rounded_path([(x1, y1), (mid, y1), (mid, cy(dst)), (x2 - 2, cy(dst))])
                    lx, ly = mid, (y1 + cy(dst)) // 2
            else:
                lane = right_lane[0]
                right_lane[0] += 1
                exit_y = max(bottom(n) for n in boxes) + 16 + lane * 16
                x1, y1 = cx(src), bottom(src)
                x2, y2 = cx(dst), bottom(dst)
                d = _rounded_path([(x1, y1), (x1, exit_y), (x2, exit_y), (x2, y2 + 2)])
                lx, ly = (x1 + x2) // 2, exit_y + 12
        elif forward:
            x1, y1 = cx(src), bottom(src)
            x2, y2 = cx(dst), top(dst)
            if x1 == x2:
                d = f"M{x1},{y1} L{x2},{y2 - 4}"
                lx, ly = x1, (y1 + y2) // 2
            else:
                mid = (y1 + y2) // 2
                d = _rounded_path([(x1, y1), (x1, mid), (x2, mid), (x2, y2 - 4)])
                lx, ly = (x1 + x2) // 2, mid
        else:  # back edge / same layer: orthogonal lane on the right side
            lane = right_lane[0]
            right_lane[0] += 1
            lane_x = rightmost + 20 + lane * 16
            x1, y1 = boxes[src]["x"] + block_w, cy(src)
            x2, y2 = boxes[dst]["x"] + block_w, cy(dst)
            d = _rounded_path([(x1, y1), (lane_x, y1), (lane_x, y2), (x2 + 4, y2)])
            lx, ly = lane_x, (y1 + y2) // 2
        out.append(
            f'<path d="{d}" fill="none" stroke="{pal["arrow"]}" stroke-width="1.6" '
            f'marker-end="url(#{marker_id})"/>'
        )
        if label:
            out.append(
                f'<text x="{lx}" y="{ly - 6}" text-anchor="middle" font-size="11.5" '
                f'fill="{pal["edge_text"]}" stroke="{pal["background"]}" stroke-width="3" '
                f'paint-order="stroke">{_escape_xml(label)}</text>'
            )

    # Group containers behind blocks would need edges ordering; draw a subtle label only.
    # Blocks.
    for node in nodes:
        node_id = str(node["id"])
        x, y = boxes[node_id]["x"], boxes[node_id]["y"]
        role = _drawio_role(str(node["label"]), order[node_id], total)
        fill, stroke, text_color = _CD_ROLE_COLORS[role]
        out.append(
            f'<rect x="{x}" y="{y}" width="{block_w}" height="{block_h}" rx="12" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.5" filter="url(#cd-shadow)"/>'
        )
        lines = _wrap_label(str(node["label"]))
        line_h = 18
        start_y = y + block_h // 2 - (len(lines) - 1) * line_h // 2 + 4
        bold = ' font-weight="600"' if role == "decision" else ""
        for i, line in enumerate(lines):
            out.append(
                f'<text x="{x + block_w // 2}" y="{start_y + i * line_h}" text-anchor="middle" '
                f'font-size="13" fill="{text_color}"{bold}>{_escape_xml(line)}</text>'
            )

    # Title.
    out.append(
        f'<text x="{width // 2}" y="32" text-anchor="middle" font-size="19" '
        f'font-weight="600" fill="{pal["title"]}">{_escape_xml(title)}</text>'
    )
    out.append("</svg>")
    return "".join(out), width, height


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


async def create_diagram(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Draw a block diagram as an SVG attachment from a title, nodes and edges."""
    data = _as_object(arguments)
    title = _string_arg(data, "title", required=True)
    if len(title) > 120:
        raise SkillError("title must be at most 120 characters")
    direction = _string_arg(data, "direction") or "vertical"
    if direction not in ("vertical", "horizontal"):
        raise SkillError("direction must be 'vertical' or 'horizontal'")

    raw_nodes = data.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise SkillError("argument 'nodes' is required and must be a non-empty array")
    if len(raw_nodes) > 20:
        raise SkillError("nodes must contain at most 20 items")

    nodes: list[dict[str, object]] = []
    node_ids: set[str] = set()
    for index, raw in enumerate(raw_nodes):
        if not isinstance(raw, dict):
            raise SkillError(f"nodes[{index}] must be an object")
        node_id = _string_arg(raw, "id", required=True)
        if node_id is None:  # pragma: no cover - _string_arg raises for empty
            continue
        if node_id in node_ids:
            raise SkillError(f"duplicate node id: '{node_id}'")
        node_ids.add(node_id)
        label = _string_arg(raw, "label", required=True)
        if label is None:  # pragma: no cover - _string_arg raises for empty
            continue
        if len(label) > 80:
            raise SkillError(f"node '{node_id}' label must be at most 80 characters")
        group = _string_arg(raw, "group")
        if group is not None and len(group) > 40:
            raise SkillError(f"node '{node_id}' group must be at most 40 characters")
        entry: dict[str, object] = {"id": node_id, "label": label, "group": group}
        for key in ("x", "y", "w", "h"):
            value = raw.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 5000:
                entry[key] = value
        nodes.append(entry)

    raw_edges = data.get("edges") or []
    if not isinstance(raw_edges, list):
        raise SkillError("argument 'edges' must be an array")
    if len(raw_edges) > 40:
        raise SkillError("edges must contain at most 40 items")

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
        if label is not None and len(label) > 60:
            raise SkillError(f"edge {index} label must be at most 60 characters")
        edges.append({"from": from_id, "to": to_id, "label": label})

    svg, width, height = _render_diagram_svg(title, nodes, edges, direction)
    name = _diagram_svg_filename(title)
    attachment = await _store_generated_attachment(context, svg.encode("utf-8"), name, _CD_MIME)
    summary = f"Схема «{title}»: {len(nodes)} бл., {len(edges)} связ."
    return SkillResult(
        summary=summary,
        payload={
            "attachment_id": str(attachment.id),
            "filename": name,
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
    "javascript:",
    " on",
    'href="http',
    "href='http",
    'xlink:href="http',
    "xlink:href='http",
    "<image",
)


def _sanitize_svg(svg: str) -> str:
    """Reject SVG that could script or phone home; keep pure vector markup."""
    low = svg.lower()
    if "<svg" not in low:
        raise SkillError("SVG должен содержать корневой элемент <svg>")
    for token in _SVG_FORBIDDEN:
        if token in low:
            raise SkillError("SVG содержит недопустимый элемент или ссылку")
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


def _build_docx(title: str, content: str) -> bytes:
    from docx import Document

    document = Document()
    document.add_heading(title, level=0)
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(("- ", "* ", "• ")):
            document.add_paragraph(line[2:].strip(), style="List Bullet")
        elif line.startswith("# "):
            document.add_heading(line[2:].strip(), level=1)
        else:
            document.add_paragraph(line)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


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
        row = [cell.strip() for cell in raw]
        if not any(row):  # skip blank rows
            continue
        sheet.append(row)
        if first:
            # Style AFTER appending: indexing an un-appended row would
            # materialize an empty row and skew max_row.
            for cell in sheet[sheet.max_row]:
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

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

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
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(("- ", "* ", "• ")):
            story.append(Paragraph(escape("• " + line[2:].strip()), bullet))
        else:
            story.append(Paragraph(escape(line), body))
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
    from app.services.workspace import delete_file

    rows = (
        await session.execute(
            select(ConversationAttachment, WorkspaceFile)
            .join(WorkspaceFile, WorkspaceFile.id == ConversationAttachment.file_id)
            .where(
                ConversationAttachment.conversation_id == conversation.id,
                ConversationAttachment.user_id == user.id,
                WorkspaceFile.name == filename,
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
            await detach_attachment(session, user, conversation, attachment.id)
            await delete_file(session, user, settings, project.id, file_row.id)
        except Exception:  # pragma: no cover - best effort cleanup
            continue


async def _store_generated_attachment(
    context: SkillContext, data: bytes, filename: str, mime: str
) -> Any:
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
        folder: str | None = f"chat-{conversation.id}"
    else:
        project = await get_owned_project(session, user, conversation.project_id)
        folder = None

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
        return attachment
    raise SkillError("не удалось создать файл: имя занято")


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
# Layered layout: layers stack top-down; each layer is centred. Wider blocks keep
# labels from being clipped.
_DIO_BLOCK_W = 240
_DIO_BLOCK_H = 70
_DIO_GAP_X = 60
_DIO_GAP_Y = 50
_DIO_MARGIN = 40
_DIO_FALLBACK_NAME = "схема"

_DIO_NODE_STYLE = (
    "rounded=1;whiteSpace=wrap;html=1;fillColor=#cbf1d8;strokeColor=#9ed4b2;"
    "fontColor=#0e5927;fontSize=14;align=center;verticalAlign=middle;arcSize=8;"
)
_DIO_EDGE_STYLE = (
    "edgeStyle=orthogonalEdgeStyle;rounded=1;orthogonalLoop=1;jettySize=auto;"
    "html=1;strokeColor=#64748b;strokeWidth=2;"
)

# Role-based pastel palette (Synchro house style). The generator decides a node's
# role deterministically from its label, so the same input from the model renders
# with visual structure (terminators, decisions, steps) instead of a flat grid.
_DIO_ROLE_STYLE: dict[str, str] = {
    # start/end terminator
    "terminator": (
        "rounded=1;whiteSpace=wrap;html=1;fillColor=#d1e9ff;strokeColor=#9fc6e8;"
        "fontColor=#00477a;fontSize=13;fontStyle=1;align=center;verticalAlign=middle;arcSize=50;"
    ),
    # decision / condition
    "decision": (
        "rounded=1;whiteSpace=wrap;html=1;fillColor=#fbeea3;strokeColor=#e3d27a;"
        "fontColor=#7a5900;fontSize=13;fontStyle=1;align=center;verticalAlign=middle;arcSize=8;"
    ),
    # ordinary step (default)
    "process": (
        "rounded=1;whiteSpace=wrap;html=1;fillColor=#cbf1d8;strokeColor=#9ed4b2;"
        "fontColor=#0e5927;fontSize=13;align=center;verticalAlign=middle;arcSize=8;"
    ),
}

_DIO_TERMINATOR_HINTS = (
    "начало",
    "конец",
    "старт",
    "финиш",
    "start",
    "end",
    "готово",
    "пода",
    "результат",
)
_DIO_DECISION_HINTS = (
    "?",
    "если",
    "готов ",
    "готово?",
    "да/нет",
    "yes",
    "no",
    "проверк",
    "решение",
)


def _drawio_layers(
    nodes: list[dict[str, object]], edges: list[dict[str, object]]
) -> dict[str, tuple[int, int]]:
    """Assign each node to (layer, column) following the forward edge flow.

    A layered/hierarchical layout keeps a linear sequence vertical (step → step)
    instead of scattering it across a square matrix, so arrows stay short. Back
    edges (loop-backs such as "нет → ещё раз") are detected with DFS and ignored
    for layering, so a decision loop does not drag its target to the top. Every
    other node sits one layer below its deepest forward predecessor.
    """
    order = [str(n["id"]) for n in nodes]
    known = set(order)
    succ: dict[str, list[str]] = {node_id: [] for node_id in order}
    for edge in edges:
        src, dst = str(edge["from"]), str(edge["to"])
        if src in known and dst in known and src != dst:
            succ[src].append(dst)

    # Classify back edges with DFS (edge to a node currently on the stack).
    WHITE, GRAY, BLACK = 0, 1, 2
    color = dict.fromkeys(order, WHITE)
    back: set[tuple[str, str]] = set()

    def dfs(node_id: str) -> None:
        color[node_id] = GRAY
        for nxt in succ[node_id]:
            if color[nxt] == GRAY:
                back.add((node_id, nxt))
            elif color[nxt] == WHITE:
                dfs(nxt)
        color[node_id] = BLACK

    for node_id in order:
        if color[node_id] == WHITE:
            dfs(node_id)

    preds: dict[str, list[str]] = {node_id: [] for node_id in order}
    for src in order:
        for dst in succ[src]:
            if (src, dst) not in back:
                preds[dst].append(src)

    layer_of: dict[str, int] = {}

    def layer(node_id: str) -> int:
        # preds form a DAG (back edges removed), so a plain memoised recursion
        # over deepest-predecessor terminates without extra cycle handling.
        if node_id in layer_of:
            return layer_of[node_id]
        value = 0 if not preds.get(node_id) else max(layer(p) for p in preds[node_id]) + 1
        layer_of[node_id] = value
        return value

    for node_id in order:
        layer(node_id)

    by_layer: dict[int, list[str]] = {}
    for node_id in order:
        by_layer.setdefault(layer_of[node_id], []).append(node_id)

    result: dict[str, tuple[int, int]] = {}
    for layer_index in sorted(by_layer):
        for col, node_id in enumerate(by_layer[layer_index]):
            result[node_id] = (layer_index, col)
    return result


def _drawio_role(label: str, order: int, total: int) -> str:
    """Pick a visual role for a node deterministically from its label and position.

    Matches the pastel palette in `_DIO_ROLE_STYLE` so a flat list renders with
    readable structure (terminator → decision → steps) instead of one uniform box.
    """
    low = label.lower()
    if any(d in low for d in _DIO_DECISION_HINTS):
        return "decision"
    if order == 0 or order == total - 1 or any(h in low for h in _DIO_TERMINATOR_HINTS):
        return "terminator"
    return "process"


def _render_drawio_xml(
    title: str,
    nodes: list[dict[str, object]],
    edges: list[dict[str, object]],
) -> str:
    """Build a well-formed mxGraph XML document for the diagram."""
    node_to_cell: dict[str, str] = {}
    cell_lines: list[str] = []
    # Root cells: id="0" (default parent chain) and id="1" as the model root.
    cell_lines.append('<mxCell id="0"/>')
    cell_lines.append('<mxCell id="1" parent="0"/>')

    layout = _drawio_layers(nodes, edges)
    layer_cols: dict[int, int] = {}
    for layer_index, col in layout.values():
        layer_cols[layer_index] = max(layer_cols.get(layer_index, 0), col + 1)
    total_cols = max(layer_cols.values()) if layer_cols else 1
    diagram_width = _DIO_MARGIN * 2 + total_cols * _DIO_BLOCK_W + (total_cols - 1) * _DIO_GAP_X

    total = len(nodes)
    for order, node in enumerate(nodes):
        node_id = str(node["id"])
        cell_id = f"n{order}"
        node_to_cell[node_id] = cell_id
        has_xy = isinstance(node.get("x"), int) and isinstance(node.get("y"), int)
        if has_xy:
            # Explicit geometry from the model: exact, editable positions.
            x = int(node["x"])
            y = int(node["y"])
        else:
            layer_index, col = layout[node_id]
            cols_in_layer = layer_cols[layer_index]
            row_width = cols_in_layer * _DIO_BLOCK_W + (cols_in_layer - 1) * _DIO_GAP_X
            x = (
                _DIO_MARGIN
                + (diagram_width - _DIO_MARGIN * 2 - row_width) // 2
                + col * (_DIO_BLOCK_W + _DIO_GAP_X)
            )
            y = _DIO_MARGIN + layer_index * (_DIO_BLOCK_H + _DIO_GAP_Y)
        label = _escape_xml(str(node["label"]))
        role = _drawio_role(str(node["label"]), order, total)
        style = _DIO_ROLE_STYLE[role]
        width = int(node["w"]) if isinstance(node.get("w"), int) else _DIO_BLOCK_W
        height = int(node["h"]) if isinstance(node.get("h"), int) else _DIO_BLOCK_H
        cell_lines.append(
            f'<mxCell id="{cell_id}" value="{label}" style="{style}" '
            f'vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{width}" '
            f'height="{height}" as="geometry"/>'
            f"</mxCell>"
        )

    for index, edge in enumerate(edges):
        edge_label = str(edge.get("label") or "")
        value_attr = f' value="{_escape_xml(edge_label)}"' if edge_label else ""
        cell_lines.append(
            f'<mxCell id="e{index}"{value_attr} style="{_DIO_EDGE_STYLE}" '
            f'edge="1" parent="1" source="{node_to_cell[str(edge["from"])]}" '
            f'target="{node_to_cell[str(edge["to"])]}">'
            f'<mxGeometry relative="1" as="geometry"/>'
            f"</mxCell>"
        )

    root = "\n".join(cell_lines)
    return (
        '<mxfile host="app.diagrams.net" type="device">'
        f'<diagram id="diagram-1" name="{_escape_xml(title)}">'
        '<mxGraphModel dx="850" dy="800" grid="1" gridSize="10" guides="1" '
        'tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" '
        'pageWidth="850" pageHeight="1100" math="0" shadow="0">'
        f"<root>{root}</root>"
        "</mxGraphModel>"
        "</diagram>"
        "</mxfile>"
    )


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
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise SkillError("argument 'nodes' is required and must be a non-empty array")
    if len(raw_nodes) > _DIO_MAX_NODES:
        raise SkillError(f"nodes must contain at most {_DIO_MAX_NODES} items")

    nodes: list[dict[str, object]] = []
    node_ids: set[str] = set()
    for index, raw in enumerate(raw_nodes):
        if not isinstance(raw, dict):
            raise SkillError(f"nodes[{index}] must be an object")
        node_id = _string_arg(raw, "id", required=True)
        if node_id is None:  # pragma: no cover - _string_arg raises for empty
            continue
        if len(node_id) > _DIO_MAX_NODE_CHARS:
            raise SkillError(
                f"node id '{node_id}' must be at most {_DIO_MAX_NODE_CHARS} characters"
            )
        if node_id in node_ids:
            raise SkillError(f"duplicate node id: '{node_id}'")
        node_ids.add(node_id)
        label = _string_arg(raw, "label", required=True)
        if label is None:  # pragma: no cover - _string_arg raises for empty
            continue
        if len(label) > _DIO_MAX_LABEL_CHARS:
            raise SkillError(
                f"node '{node_id}' label must be at most {_DIO_MAX_LABEL_CHARS} characters"
            )
        entry: dict[str, object] = {"id": node_id, "label": label}
        for key in ("x", "y", "w", "h"):
            value = raw.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 5000:
                entry[key] = value
        nodes.append(entry)

    raw_edges = data.get("edges") or []
    if not isinstance(raw_edges, list):
        raise SkillError("argument 'edges' must be an array")
    if len(raw_edges) > _DIO_MAX_EDGES:
        raise SkillError(f"edges must contain at most {_DIO_MAX_EDGES} items")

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
        if label is not None and len(label) > _DIO_MAX_EDGE_LABEL_CHARS:
            raise SkillError(
                f"edge {index} label must be at most {_DIO_MAX_EDGE_LABEL_CHARS} characters"
            )
        edges.append({"from": from_id, "to": to_id, "label": label})

    payload_bytes = _render_drawio_xml(title, nodes, edges).encode("utf-8")
    if len(payload_bytes) > _DIO_MAX_BYTES:
        raise SkillError("сгенерированная диаграмма превышает лимит размера")

    filename = _string_arg(data, "filename")
    name = _drawio_filename(title, filename)
    attachment = await _store_generated_attachment(context, payload_bytes, name, _DIO_MIME)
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
    result = run_in_sandbox(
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
    result = write_workspace_file(_sandbox_workspace(context), path, content, runner_url=runner_url)
    if result.get("status") != "ok":
        raise SkillError(result.get("error") or "не удалось записать файл")
    return SkillResult(
        summary=f"Записан файл {result.get('path', path)} ({result.get('bytes', 0)} Б)",
        payload={"path": result.get("path", path), "bytes": result.get("bytes", 0)},
    )


async def read_file(context: SkillContext, arguments: dict[str, Any]) -> SkillResult:
    """Read a file from the chat's sandbox workspace."""
    from app.services.code_sandbox import read_workspace_file

    data = _as_object(arguments)
    path = _string_arg(data, "path", required=True)
    if path is None:  # pragma: no cover
        raise SkillError("path is required")
    runner_url = context.settings.sandbox_url if context.settings is not None else ""
    result = read_workspace_file(_sandbox_workspace(context), path, runner_url=runner_url)
    if result.get("status") != "ok":
        raise SkillError(result.get("error") or "не удалось прочитать файл")
    content = result.get("content", "")
    return SkillResult(
        summary=f"Прочитан файл {path} ({len(content)} символов)",
        payload={"path": path, "content": content, "truncated": result.get("truncated", False)},
    )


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
    """Extract the role identifier (exactly one of role_key / user_role_key / position)."""
    role_key = _string_arg(arguments, "role_key")
    user_role_key = _string_arg(arguments, "user_role_key")
    present = [key for key in ("role_key", "user_role_key", "position") if key in arguments]
    if len(present) != 1:
        raise SkillError(
            "укажите ровно один идентификатор роли: role_key, user_role_key или position"
        )
    position = -1
    if "position" in arguments:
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

    ident = _role_identifier_args(data)
    role = _find_preset_role(preset, ident)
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
    role.extra_skills = seen
    await context.session.commit()
    refreshed = await get_user_preset(context.session, context.user, preset_id)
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
    for role in preset.roles:
        if ident["role_key"] is not None and role.role_key == ident["role_key"]:
            return role
        if ident["user_role_key"] is not None and role.user_role_key == ident["user_role_key"]:
            return role
        if ident["position"] >= 0 and role.position == ident["position"]:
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


HANDLERS: dict[str, SkillHandler] = {
    "search_history": search_history,
    "list_project_chats": list_project_chats,
    "get_current_time": get_current_time,
    "web_search": web_search,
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
    "doc_generate": doc_generate,
    "generate_image": generate_image,
    "create_drawio": create_drawio,
    "webapp_generate": webapp_generate,
    "run_python": run_python,
    "write_file": write_file,
    "read_file": read_file,
    "send_file": send_file,
    "list_user_presets": list_user_presets,
    "get_user_preset": get_user_preset,
    "create_user_preset": create_user_preset,
    "update_user_preset": update_user_preset,
    "add_user_role": add_user_role,
    "set_role_skills": set_role_skills,
    "set_preset_overrides": set_preset_overrides,
    "apply_preset_to_chat": apply_preset_to_chat,
}


def get_handler(key: str) -> SkillHandler | None:
    return HANDLERS.get(key)
