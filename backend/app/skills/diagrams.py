"""Shared block-diagram model, layout and renderers (SVG + .drawio).

Single source of truth for diagram geometry in the Synchro "house style", so
the SVG generator (``create_diagram``) and the draw.io generator
(``create_drawio``) always agree for the same input. No network access, no model
calls; rendering is deterministic and offline.

Canonical data model (dicts produced by the validated skills in handlers.py):

    DiagramNode: {
        "id": str,
        "label": str,
        "x" | "y" | "w" | "h"?: int,   # explicit geometry wins over layout
    }
    DiagramEdge: {
        "from": str,
        "to": str,
        "label"?: str,
    }
"""

from __future__ import annotations

# Canonical data model (runtime values are plain dicts).
DiagramNode = dict[str, object]
DiagramEdge = dict[str, object]

# --- Shared geometry (single source, reused by both renderers) ---------------
BLOCK_W = 240
BLOCK_H = 70
GAP_X = 60
GAP_Y = 50
MARGIN = 40

# --- Palette / styles ---------------------------------------------------------

# Role-based pastel palette (Synchro house style): (fill, stroke, text) per role.
# The generator decides a node's role deterministically from its label, so the
# same input from the model renders with visual structure (terminators, decisions,
# steps) instead of a flat grid.
ROLE_COLORS: dict[str, tuple[str, str, str]] = {
    # start/end terminator
    "terminator": ("#d1e9ff", "#9fc6e8", "#00477a"),
    # decision / condition
    "decision": ("#fbeea3", "#e3d27a", "#7a5900"),
    # ordinary step (default)
    "process": ("#cbf1d8", "#9ed4b2", "#0e5927"),
}

# draw.io cell styles per role (used by render_drawio_xml), DERIVED from the same
# ROLE_COLORS as the SVG renderer — so changing a colour in one place (ROLE_COLORS)
# updates BOTH formats. fontFamily keeps the editor text close to the SVG style.
_FONT = "fontFamily=Inter, Helvetica, sans-serif;"


def _drawio_role_style(role: str) -> str:
    fill, stroke, text = ROLE_COLORS[role]
    body = (
        f"whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};"
        f"fontColor={text};fontSize=13;align=center;verticalAlign=middle;"
    )
    if role == "terminator":
        return "rounded=1;arcSize=50;fontStyle=1;" + body + _FONT
    if role == "decision":
        # Explicit perimeter (per the draw.io reference) so connector anchors
        # land on the rhombus boundary, not the bounding box.
        return "rhombus;perimeter=rhombusPerimeter;fontStyle=1;" + body + _FONT
    # arcSize≈17% of the 70px height ~= 12px radius, matching the SVG rx=12.
    return "rounded=1;arcSize=17;" + body + _FONT


ROLE_STYLE: dict[str, str] = {role: _drawio_role_style(role) for role in ROLE_COLORS}

# Node style referenced by callers that want the plain default (kept for parity
# with the historical _DIO_NODE_STYLE; the renderer itself uses ROLE_STYLE).
NODE_STYLE = (
    "rounded=1;whiteSpace=wrap;html=1;fillColor=#cbf1d8;strokeColor=#9ed4b2;"
    "fontColor=#0e5927;fontSize=14;align=center;verticalAlign=middle;arcSize=8;"
)
EDGE_STYLE = (
    "edgeStyle=orthogonalEdgeStyle;rounded=1;orthogonalLoop=1;jettySize=auto;"
    "html=1;strokeColor=#64748b;strokeWidth=2;"
)
# Native draw.io connector style (official guidance for flowcharts): let draw.io
# route the orthogonal wires; label background cuts the line (page shows through).
EDGE_STYLE_NATIVE = (
    "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;strokeColor=#64748b;"
    "strokeWidth=1.5;endArrow=block;endFill=1;endSize=10;endWidth=8;"
    "labelBackgroundColor=default;defaultLabelBackgroundColor=page;"
)

# Flat SVG palette accents (mapped into PALETTE below so the renderer reads them
# by key, exactly as the historical _CD_PALETTE did).
ARROW_COLOR = "#64748b"
BG = "#f9fafb"
EDGE_TEXT = "#334155"
TITLE_COLOR = "#0f172a"

PALETTE = {
    "block_fill": ROLE_COLORS["process"][0],
    "block_stroke": ROLE_COLORS["process"][1],
    "block_text": ROLE_COLORS["process"][2],
    "title": TITLE_COLOR,
    "arrow": ARROW_COLOR,
    "background": BG,
    "edge_text": EDGE_TEXT,
    "group_fill": "#eef2f7",
    "group_stroke": "#cbd5e1",
    "group_text": "#475569",
}

_TERMINATOR_HINTS = (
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
_DECISION_HINTS = (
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


# --- Helpers -------------------------------------------------------------------
def escape_xml(text: str) -> str:
    """Escape XML special characters so a label cannot corrupt the output."""
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def round_up_10(value: int) -> int:
    return ((value + 9) // 10) * 10


def diagram_block_width(nodes: list[dict[str, object]]) -> int:
    label_len = 0
    for node in nodes:
        label_len = max(label_len, len(str(node["label"])))
    return max(200, min(360, round_up_10(label_len * 8 + 56)))


def wrap_label(label: str, per_line: int = 24) -> list[str]:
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


def rounded_path(points: list[tuple[int, int]], radius: int = 10) -> str:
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


# --- Shared layout --------------------------------------------------------------
def layered_layout(
    nodes: list[dict[str, object]], edges: list[dict[str, object]]
) -> dict[str, tuple[int, int]]:
    """Assign each node to (layer, column) following the forward edge flow.

    A layered/hierarchical layout keeps a linear sequence vertical (step → step)
    instead of scattering it across a square matrix, so arrows stay short. Back
    edges (loop-backs such as "нет → ещё раз") are detected with DFS and ignored
    for layering, so a decision loop does not drag its target to the top. Every
    other node sits one layer below its deepest forward predecessor.

    Returns a mapping of ``node_id -> (layer_index, column)``.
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


def node_role(label: str, order: int, total: int) -> str:
    """Pick a visual role for a node deterministically from its label and position.

    Matches the pastel palette in ``ROLE_STYLE`` so a flat list renders with
    readable structure (terminator → decision → steps) instead of one uniform box.
    """
    low = label.lower()
    if any(d in low for d in _DECISION_HINTS):
        return "decision"
    if order == 0 or order == total - 1 or any(h in low for h in _TERMINATOR_HINTS):
        return "terminator"
    return "process"


# --- SVG renderer ---------------------------------------------------------------
def plan_edges(
    boxes: dict[str, tuple[int, int, int, int]],
    layout: dict[str, tuple[int, int]],
    edges: list[dict[str, object]],
    direction: str,
    width: int,
) -> list[dict[str, object]]:
    """Single source of edge geometry for BOTH renderers.

    Returns, per edge, the orthogonal polyline points (absolute coordinates) and
    the label anchor. `render_svg_diagram` draws these points as a rounded path;
    `render_drawio_xml` bakes them as explicit draw.io waypoints. Changing the
    routing here (one place) affects SVG and .drawio identically.
    """
    horizontal = direction == "horizontal"
    rightmost = max((x + w for (x, _y, w, _h) in boxes.values()), default=width)
    leftmost = min((x for (x, _y, _w, _h) in boxes.values()), default=0)
    bottommost = max((y + h for (_x, y, _w, h) in boxes.values()), default=0)
    right_lane = [0]
    left_lane = [0]
    result: list[dict[str, object]] = []

    for index, edge in enumerate(edges):
        src, dst = str(edge["from"]), str(edge["to"])
        if src not in boxes or dst not in boxes or src not in layout or dst not in layout:
            continue
        label = str(edge.get("label") or "")
        sx, sy, sw, sh = boxes[src]
        dx, dy, dw, dh = boxes[dst]
        scx, scy = sx + sw // 2, sy + sh // 2
        dcx, dcy = dx + dw // 2, dy + dh // 2
        sbot = sy + sh
        forward = layout[dst][0] > layout[src][0]

        if horizontal:
            if forward:
                x1, y1 = sx + sw, scy
                x2 = dx
                mid = (x1 + x2) // 2
                if y1 == dcy:
                    pts = [(x1, y1), (x2, dcy)]
                    lx, ly = mid, y1
                else:
                    pts = [(x1, y1), (mid, y1), (mid, dcy), (x2, dcy)]
                    lx, ly = mid, (y1 + dcy) // 2
            else:
                lane = right_lane[0]
                right_lane[0] += 1
                exit_y = bottommost + 16 + lane * 16
                x1, y1 = scx, sbot
                x2, y2 = dcx, dy + dh
                pts = [(x1, y1), (x1, exit_y), (x2, exit_y), (x2, y2)]
                lx, ly = (x1 + x2) // 2, exit_y + 12
        elif forward:
            x1, y1 = scx, sbot
            x2, y2 = dcx, dy
            # A forward edge that skips a layer in the same column would draw a
            # straight line straight THROUGH the intermediate block (hidden behind
            # it in SVG, overlapping it in the editor). Detect it and route around
            # via a side lane instead — same idea as a back edge.
            blocked = x1 == x2 and any(
                bid not in (src, dst) and bx <= x1 <= bx + bw and by < y2 - 1 and by + bh > y1 + 1
                for bid, (bx, by, bw, bh) in boxes.items()
            )
            if blocked:
                # Start from the SIDE face (like a back edge), not the bottom
                # centre — the branch must visibly leave the rhombus sideways.
                if dcx >= width // 2:
                    lane = right_lane[0]
                    right_lane[0] += 1
                    lane_x = rightmost + 30 + lane * 16
                    pts = [(sx + sw, scy), (lane_x, scy), (lane_x, dcy), (dx + dw, dcy)]
                else:
                    lane = left_lane[0]
                    left_lane[0] += 1
                    lane_x = max(8, leftmost - 36 - lane * 16)
                    pts = [(sx, scy), (lane_x, scy), (lane_x, dcy), (dx, dcy)]
                lx, ly = lane_x, (scy + dcy) // 2
            elif x1 == x2:
                pts = [(x1, y1), (x2, y2)]
                lx, ly = x1, (y1 + y2) // 2
            else:
                mid = (y1 + y2) // 2
                pts = [(x1, y1), (x1, mid), (x2, mid), (x2, y2)]
                lx, ly = (x1 + x2) // 2, mid
        else:  # back edge / same layer: short lane on the source's side
            go_right = scx > width // 2
            if go_right:
                lane = right_lane[0]
                right_lane[0] += 1
                lane_x = rightmost + 20 + lane * 16
                pts = [(sx + sw, scy), (lane_x, scy), (lane_x, dcy), (dx + dw, dcy)]
            else:
                lane = left_lane[0]
                left_lane[0] += 1
                lane_x = max(8, leftmost - 40 - lane * 16)
                pts = [(sx, scy), (lane_x, scy), (lane_x, dcy), (dx, dcy)]
            lx, ly = lane_x, (scy + dcy) // 2

        result.append(
            {
                "index": index,
                "src": src,
                "dst": dst,
                "points": pts,
                "label": label,
                "label_xy": (lx, ly),
            }
        )
    return result


def compute_layout(
    nodes: list[dict[str, object]],
    edges: list[dict[str, object]],
    direction: str,
) -> dict[str, object]:
    """Compute the diagram geometry ONCE, in one coordinate space.

    Returns width/height, node boxes ({id: {x,y}}), order/total, the layout map
    and the edge geometry (from the shared `plan_edges`). BOTH renderers consume
    this so SVG and .drawio get identical node positions, branch sides and edge
    route (previously each computed its own space -> different "да/нет" sides,
    positions and touch points).
    """
    block_w, block_h = BLOCK_W, BLOCK_H
    gap_x, gap_y, margin = GAP_X, GAP_Y, MARGIN
    title_area = 56
    horizontal = direction == "horizontal"
    has_explicit = any(isinstance(n.get("x"), int) and isinstance(n.get("y"), int) for n in nodes)

    layout = layered_layout(nodes, edges)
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
        max_x = max(int(n.get("x", 0)) + block_w for n in nodes)
        max_y = max(int(n.get("y", 0)) + block_h for n in nodes)
        width = max(width, max_x + margin)
        height = max(title_area + margin + block_h, max_y + margin)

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

    edge_geom = plan_edges(
        {nid: (b["x"], b["y"], block_w, block_h) for nid, b in boxes.items()},
        layout,
        edges,
        direction,
        width,
    )
    return {
        "width": width,
        "height": height,
        "boxes": boxes,
        "order": order,
        "total": total,
        "layout": layout,
        "edge_geom": edge_geom,
        "horizontal": horizontal,
    }


def render_svg_diagram(
    title: str,
    nodes: list[dict[str, object]],
    edges: list[dict[str, object]],
    direction: str,
) -> tuple[str, int, int]:
    """Layered, editorial-style SVG (flow top-down, parallel branches side by side)."""
    pal = PALETTE
    block_w = BLOCK_W
    block_h = BLOCK_H
    geom = compute_layout(nodes, edges, direction)
    width = int(geom["width"])
    height = int(geom["height"])
    boxes = geom["boxes"]
    order = geom["order"]
    total = geom["total"]
    edge_geom = geom["edge_geom"]

    marker_id = "cd-arrow"
    out: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" '
        f"font-family=\"'Inter','Segoe UI',system-ui,sans-serif\">",
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="10" fill="{pal["background"]}"/>',
        "<defs>"
        f'<marker id="{marker_id}" markerWidth="16" markerHeight="16" refX="13" refY="4" '
        f'orient="auto" markerUnits="userSpaceOnUse">'
        f'<path d="M0,0 L13,4 L0,8 Z" fill="{pal["arrow"]}"/></marker>'
        '<filter id="cd-shadow" x="-20%" y="-20%" width="140%" height="140%">'
        '<feDropShadow dx="0" dy="3" stdDeviation="4" flood-color="#a0b0c0" '
        'flood-opacity="0.18"/></filter>'
        "</defs>",
    ]

    # Edges first (behind blocks): geometry from the shared compute_layout.
    for item in edge_geom:
        d = rounded_path(item["points"])  # type: ignore[arg-type]
        out.append(
            f'<path d="{d}" fill="none" stroke="{pal["arrow"]}" stroke-width="1.6" '
            f'marker-end="url(#{marker_id})"/>'
        )
        label = item["label"]
        if label:
            lx, ly = item["label_xy"]  # type: ignore[misc]
            out.append(
                f'<text x="{lx}" y="{ly - 6}" text-anchor="middle" font-size="11.5" '
                f'fill="{pal["edge_text"]}" stroke="{pal["background"]}" stroke-width="3" '
                f'paint-order="stroke">{escape_xml(label)}</text>'
            )

    # Group containers behind blocks would need edges ordering; draw a subtle label only.
    # Blocks.
    for node in nodes:
        node_id = str(node["id"])
        x, y = boxes[node_id]["x"], boxes[node_id]["y"]
        role = node_role(str(node["label"]), order[node_id], total)
        fill, stroke, text_color = ROLE_COLORS[role]
        cx_mid = x + block_w // 2
        cy_mid = y + block_h // 2
        if role == "decision":
            # Diamond (rhombus) so it matches the draw.io `rhombus` shape.
            points = f"{cx_mid},{y} {x + block_w},{cy_mid} {cx_mid},{y + block_h} {x},{cy_mid}"
            out.append(
                f'<polygon points="{points}" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="1.5" filter="url(#cd-shadow)"/>'
            )
        elif role == "terminator":
            # Full pill (arcSize=50 in draw.io): radius = half the block height.
            out.append(
                f'<rect x="{x}" y="{y}" width="{block_w}" height="{block_h}" '
                f'rx="{block_h // 2}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1.5" filter="url(#cd-shadow)"/>'
            )
        else:
            out.append(
                f'<rect x="{x}" y="{y}" width="{block_w}" height="{block_h}" rx="12" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1.5" filter="url(#cd-shadow)"/>'
            )
        lines = wrap_label(
            str(node["label"]),
            per_line=max(8, int((block_w - 16) / (13 * (0.62 if role == "decision" else 0.55)))),
        )
        line_h = 18
        start_y = y + block_h // 2 - (len(lines) - 1) * line_h // 2 + 4
        bold = ' font-weight="600"' if role == "decision" else ""
        for i, line in enumerate(lines):
            out.append(
                f'<text x="{cx_mid}" y="{start_y + i * line_h}" text-anchor="middle" '
                f'font-size="13" fill="{text_color}"{bold}>{escape_xml(line)}</text>'
            )

    # Title.
    out.append(
        f'<text x="{width // 2}" y="32" text-anchor="middle" font-size="19" '
        f'font-weight="600" fill="{pal["title"]}">{escape_xml(title)}</text>'
    )
    out.append("</svg>")
    return "".join(out), width, height


# --- draw.io renderer -----------------------------------------------------------
def render_drawio_xml(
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

    # SAME geometry as the SVG renderer (one source): identical node positions,
    # branch sides and edge route, only the serialization differs.
    layout_geom = compute_layout(nodes, edges, "vertical")
    boxes = layout_geom["boxes"]  # {id: {x, y}}
    order_map = layout_geom["order"]
    total = layout_geom["total"]

    for node in nodes:
        node_id = str(node["id"])
        order = int(order_map[node_id])  # type: ignore[index]
        cell_id = f"n{order}"
        node_to_cell[node_id] = cell_id
        box = boxes[node_id]  # type: ignore[index]
        x = int(box["x"])  # type: ignore[index]
        y = int(box["y"])  # type: ignore[index]
        label = escape_xml(str(node["label"])).replace("\n", "&#xa;")
        role = node_role(str(node["label"]), order, int(total))  # type: ignore[arg-type]
        style = ROLE_STYLE[role]
        cell_lines.append(
            f'<mxCell id="{cell_id}" value="{label}" style="{style}" '
            f'vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{BLOCK_W}" '
            f'height="{BLOCK_H}" as="geometry"/>'
            f"</mxCell>"
        )

    # draw.io with OUR exact branch geometry. We pass the endpoints the shared
    # plan_edges computed for the SVG as exitX/exitY/entryX/entryY, AND the interior
    # bend points as explicit waypoints, so draw.io draws the SAME orthogonal route
    # (same sides, same lane offsets) instead of inventing its own. This is the
    # documented "specific geometric intent" case; the old "draw.io re-lays out"
    # bug was the `layout:verticalFlow` param (removed in 0.138), not waypoints.
    geom_by_index = {int(g["index"]): g for g in layout_geom["edge_geom"]}  # type: ignore[index]
    for index, edge in enumerate(edges):
        src, dst = str(edge["from"]), str(edge["to"])
        edge_label = str(edge.get("label") or "")
        value_attr = (
            f' value="{escape_xml(edge_label).replace(chr(10), "&#xa;")}"' if edge_label else ""
        )
        style = EDGE_STYLE_NATIVE
        geom = geom_by_index.get(index)
        points = list(geom["points"]) if geom else []
        inner_points: list[tuple[int, int]] = []
        if points and src in boxes and dst in boxes:
            sb = boxes[src]  # type: ignore[index]
            db = boxes[dst]  # type: ignore[index]
            x0, y0 = points[0]
            xn, yn = points[-1]

            def _rel(value: int, origin: int, size: int) -> float:
                return round(min(1.0, max(0.0, (value - origin) / size)), 3)

            style += (
                f"exitX={_rel(x0, int(sb['x']), BLOCK_W)};"
                f"exitY={_rel(y0, int(sb['y']), BLOCK_H)};"
                f"entryX={_rel(xn, int(db['x']), BLOCK_W)};"
                f"entryY={_rel(yn, int(db['y']), BLOCK_H)};"
            )
            # Interior bend points only (draw.io derives the ends from exit/entry).
            inner_points = [(int(px), int(py)) for px, py in points[1:-1]]
        if inner_points:
            wp = "".join(f'<mxPoint x="{px}" y="{py}"/>' for px, py in inner_points)
            geometry = (
                f'<mxGeometry relative="1" as="geometry">'
                f'<Array as="points">{wp}</Array></mxGeometry>'
            )
        else:
            geometry = '<mxGeometry relative="1" as="geometry"/>'
        cell_lines.append(
            f'<mxCell id="e{index}"{value_attr} style="{style}" '
            f'edge="1" parent="1" source="{node_to_cell[src]}" '
            f'target="{node_to_cell[dst]}">{geometry}</mxCell>'
        )

    root = "\n".join(cell_lines)
    return (
        '<mxfile host="app.diagrams.net" type="device">'
        f'<diagram id="diagram-1" name="{escape_xml(title)}">'
        '<mxGraphModel dx="850" dy="800" grid="1" gridSize="10" guides="1" '
        'tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" '
        'pageWidth="850" pageHeight="1100" math="0" shadow="0">'
        f"<root>{root}</root>"
        "</mxGraphModel>"
        "</diagram>"
        "</mxfile>"
    )
