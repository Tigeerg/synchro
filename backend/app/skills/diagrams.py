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

# draw.io cell styles per role (used by render_drawio_xml). fontFamily keeps the
# editor's text close to the SVG house style (Inter / system sans).
_FONT = "fontFamily=Inter, Helvetica, sans-serif;"
ROLE_STYLE: dict[str, str] = {
    "terminator": (
        "rounded=1;whiteSpace=wrap;html=1;fillColor=#d1e9ff;strokeColor=#9fc6e8;"
        "fontColor=#00477a;fontSize=13;fontStyle=1;align=center;verticalAlign=middle;arcSize=50;"
        + _FONT
    ),
    "decision": (
        "rhombus;whiteSpace=wrap;html=1;fillColor=#fbeea3;strokeColor=#e3d27a;"
        "fontColor=#7a5900;fontSize=13;fontStyle=1;align=center;verticalAlign=middle;"
        + _FONT
    ),
    "process": (
        "rounded=1;whiteSpace=wrap;html=1;fillColor=#cbf1d8;strokeColor=#9ed4b2;"
        "fontColor=#0e5927;fontSize=13;align=center;verticalAlign=middle;arcSize=8;"
        + _FONT
    ),
}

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
# Edges that carry explicit waypoints (baked route): disable draw.io's own
# orthogonal router so the editor draws our exact bends; keep rounded corners.
EDGE_STYLE_WAYPOINTS = (
    "edgeStyle=none;rounded=1;html=1;strokeColor=#64748b;strokeWidth=2;"
    "endArrow=block;endFill=1;"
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
def render_svg_diagram(
    title: str,
    nodes: list[dict[str, object]],
    edges: list[dict[str, object]],
    direction: str,
) -> tuple[str, int, int]:
    """Layered, editorial-style SVG (flow top-down, parallel branches side by side)."""
    pal = PALETTE
    # Same geometry constants as render_drawio_xml so both formats align exactly.
    block_w = BLOCK_W
    block_h = BLOCK_H
    gap_y = GAP_Y
    gap_x = GAP_X
    margin = MARGIN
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
    leftmost = min(boxes[n]["x"] for n in boxes)

    # Lane bookkeeping so several back-loops on either side never overlap.
    right_lane = [0]
    left_lane = [0]

    marker_id = "cd-arrow"
    out: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" '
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
                    d = rounded_path([(x1, y1), (mid, y1), (mid, cy(dst)), (x2 - 2, cy(dst))])
                    lx, ly = mid, (y1 + cy(dst)) // 2
            else:
                lane = right_lane[0]
                right_lane[0] += 1
                exit_y = max(bottom(n) for n in boxes) + 16 + lane * 16
                x1, y1 = cx(src), bottom(src)
                x2, y2 = cx(dst), bottom(dst)
                d = rounded_path([(x1, y1), (x1, exit_y), (x2, exit_y), (x2, y2 + 2)])
                lx, ly = (x1 + x2) // 2, exit_y + 12
        elif forward:
            x1, y1 = cx(src), bottom(src)
            x2, y2 = cx(dst), top(dst)
            if x1 == x2:
                d = f"M{x1},{y1} L{x2},{y2 - 4}"
                lx, ly = x1, (y1 + y2) // 2
            else:
                mid = (y1 + y2) // 2
                d = rounded_path([(x1, y1), (x1, mid), (x2, mid), (x2, y2 - 4)])
                lx, ly = (x1 + x2) // 2, mid
        else:  # back edge / same layer: orthogonal lane on the nearer side
            # Route the loop on the side closest to the target so the return
            # path stays short (no long tail across the whole canvas).
            # Route the loop on the side where the source block sits: a source in
            # the left half loops left, one in the right half loops right. Keeps
            # the return path short and avoids crossing sibling blocks.
            go_right = (boxes[src]["x"] + block_w // 2) > (width // 2)
            if go_right:
                lane = right_lane[0]
                right_lane[0] += 1
                lane_x = rightmost + 20 + lane * 16
                x1, y1 = boxes[src]["x"] + block_w, cy(src)
                x2, y2 = boxes[dst]["x"] + block_w, cy(dst)
                d = rounded_path([(x1, y1), (lane_x, y1), (lane_x, y2), (x2 + 4, y2)])
            else:
                lane = left_lane[0]
                left_lane[0] += 1
                lane_x = max(8, leftmost - 20 - lane * 16)
                x1, y1 = boxes[src]["x"], cy(src)
                x2, y2 = boxes[dst]["x"], cy(dst)
                d = rounded_path([(x1, y1), (lane_x, y1), (lane_x, y2), (x2 - 4, y2)])
            lx, ly = lane_x, (y1 + y2) // 2
        out.append(
            f'<path d="{d}" fill="none" stroke="{pal["arrow"]}" stroke-width="1.6" '
            f'marker-end="url(#{marker_id})"/>'
        )
        if label:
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
        lines = wrap_label(str(node["label"]), per_line=20 if role == "decision" else 24)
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

    layout = layered_layout(nodes, edges)
    layer_cols: dict[int, int] = {}
    for layer_index, col in layout.values():
        layer_cols[layer_index] = max(layer_cols.get(layer_index, 0), col + 1)
    total_cols = max(layer_cols.values()) if layer_cols else 1
    diagram_width = MARGIN * 2 + total_cols * BLOCK_W + (total_cols - 1) * GAP_X

    total = len(nodes)
    boxes: dict[str, tuple[int, int, int, int]] = {}
    for order, node in enumerate(nodes):
        node_id = str(node["id"])
        cell_id = f"n{order}"
        node_to_cell[node_id] = cell_id
        has_xy = isinstance(node.get("x"), int) and isinstance(node.get("y"), int)
        width = int(node["w"]) if isinstance(node.get("w"), int) else BLOCK_W
        height = int(node["h"]) if isinstance(node.get("h"), int) else BLOCK_H
        if has_xy:
            # Explicit geometry from the model: exact, editable positions.
            x = int(node["x"])
            y = int(node["y"])
        else:
            layer_index, col = layout[node_id]
            cols_in_layer = layer_cols[layer_index]
            row_width = cols_in_layer * BLOCK_W + (cols_in_layer - 1) * GAP_X
            x = MARGIN + (diagram_width - MARGIN * 2 - row_width) // 2 + col * (BLOCK_W + GAP_X)
            y = MARGIN + layer_index * (BLOCK_H + GAP_Y)
        boxes[node_id] = (x, y, width, height)
        label = escape_xml(str(node["label"]))
        role = node_role(str(node["label"]), order, total)
        style = ROLE_STYLE[role]
        cell_lines.append(
            f'<mxCell id="{cell_id}" value="{label}" style="{style}" '
            f'vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{width}" '
            f'height="{height}" as="geometry"/>'
            f"</mxCell>"
        )

    # Bake our orthogonal edge route as explicit waypoints so draw.io draws the
    # SAME bends as our SVG instead of re-routing with its own edge router.
    rightmost = max((bx + bw for (bx, _by, bw, _bh) in boxes.values()), default=diagram_width)
    leftmost = min((bx for (bx, _by, _bw, _bh) in boxes.values()), default=0)
    diagram_center = diagram_width // 2
    right_lane = [0]
    left_lane = [0]

    def _geom(box: tuple[int, int, int, int]) -> tuple[int, int, int, int, int, int]:
        bx, by, bw, bh = box
        return bx, by, bw, bh, bx + bw // 2, by + bh // 2

    for index, edge in enumerate(edges):
        src, dst = str(edge["from"]), str(edge["to"])
        edge_label = str(edge.get("label") or "")
        value_attr = f' value="{escape_xml(edge_label)}"' if edge_label else ""
        points: list[tuple[int, int]] = []
        src_box = boxes.get(src)
        dst_box = boxes.get(dst)
        if src_box is not None and dst_box is not None and src in layout and dst in layout:
            sx, sy, sw, sh, scx, scy = _geom(src_box)
            dx, dy, dw, dh, dcx, dcy = _geom(dst_box)
            forward = layout[dst][0] > layout[src][0]
            if forward:
                x1, y1 = scx, sy + sh
                x2, y2 = dcx, dy
                if x1 == x2:
                    points = []
                else:
                    mid = (y1 + y2) // 2
                    points = [(x1, y1), (x1, mid), (x2, mid), (x2, y2)]
            else:
                # Back/same-layer loop: short lane on the source's side.
                go_right = scx > diagram_center
                if go_right:
                    lane = right_lane[0]
                    right_lane[0] += 1
                    lane_x = rightmost + 20 + lane * 16
                    points = [(sx + sw, scy), (lane_x, scy), (lane_x, dcy), (dx + dw, dcy)]
                else:
                    lane = left_lane[0]
                    left_lane[0] += 1
                    lane_x = max(8, leftmost - 20 - lane * 16)
                    points = [(sx, scy), (lane_x, scy), (lane_x, dcy), (dx, dcy)]
        if points:
            waypoints = "".join(
                f'<mxPoint x="{px}" y="{py}"/>' for px, py in points
            )
            geometry = (
                f'<mxGeometry relative="1" as="geometry">'
                f'<Array as="points">{waypoints}</Array></mxGeometry>'
            )
        else:
            geometry = '<mxGeometry relative="1" as="geometry"/>'
        cell_lines.append(
            f'<mxCell id="e{index}"{value_attr} style="{EDGE_STYLE_WAYPOINTS}" '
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
