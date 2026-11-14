"""Canonical diagram model parsing and validation (D3).

The canonical model is the single source of truth for a diagram attachment:

    { "title": str, "direction": "vertical" | "horizontal",
      "nodes": [ {"id","label","group"?,"x"?,"y"?,"w"?,"h"?} ],
      "edges":  [ {"from","to","label"?} ] }

``parse_drawio_to_model`` loads the ``.drawio`` (mxGraph XML) files that
``render_drawio_xml`` produces back into this canonical shape, so edits made in
draw.io can be round-tripped into the store. Mirroring the writer, a vertex's
mxCell ``value`` is treated as the original node ``id`` (and its label), and an
edge's ``source``/``target`` cell references are mapped through the vertex cell
ids back to those node ids.

Validation mirrors the limits enforced by ``create_drawio`` so a round-tripped
or user-supplied model can always be re-rendered.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

# Limits kept in lock-step with create_drawio (handlers.py) so anything that
# passes here is guaranteed renderable by render_drawio_xml / render_svg_diagram.
FALLBACK_TITLE = "схема"
MAX_TITLE_CHARS = 120
MAX_NODE_ID_CHARS = 120
MAX_NODE_LABEL_CHARS = 200
MAX_NODE_GROUP_CHARS = 40
MAX_EDGE_LABEL_CHARS = 120
MAX_NODES = 200
MAX_EDGES = 400
MAX_GEOM = 5000


class DiagramParseError(ValueError):
    """Raised on malformed drawio XML or an invalid canonical model."""


# --- draw.io -> canonical -------------------------------------------------------


def parse_drawio_to_model(drawio_xml: str) -> dict:
    """Parse a ``.drawio`` mxGraph document into the canonical model.

    Only the structure our own writer produces is required to load back
    faithfully; the parser is tolerant of the root cells (id="0"/"1") and any
    extra draw.io metadata. Invalid XML, a missing diagram/model root, or a
    stream with no vertex cells raises ``DiagramParseError``.
    """
    if not isinstance(drawio_xml, str) or not drawio_xml.strip():
        raise DiagramParseError("drawio XML is required")
    try:
        root = ET.fromstring(drawio_xml)
    except ET.ParseError as exc:
        raise DiagramParseError(f"invalid drawio XML: {exc}") from exc
    if root.tag != "mxfile":
        raise DiagramParseError("root element must be <mxfile>")

    diagram = root.find("diagram")
    if diagram is None:
        raise DiagramParseError("no <diagram> element found")
    title = (diagram.get("name") or "").strip() or FALLBACK_TITLE

    graph_model = diagram.find("mxGraphModel")
    graph_root = graph_model.find("root") if graph_model is not None else None
    if graph_root is None:
        raise DiagramParseError("no <mxGraphModel><root> found")
    cells = list(graph_root.iter("mxCell"))

    # Vertex cells map cell id -> original node id (the mxCell value).
    cell_to_node: dict[str, str] = {}
    nodes: list[dict] = []
    for cell in cells:
        if cell.get("vertex") != "1":
            continue
        cell_id = cell.get("id")
        label = (cell.get("value") or "").strip()
        if not cell_id or not label:
            continue
        cell_to_node[cell_id] = label
        entry: dict = {"id": label, "label": label}
        geometry = cell.find("mxGeometry")
        if geometry is not None:
            for key, attr in (("x", "x"), ("y", "y"), ("w", "width"), ("h", "height")):
                value = _int_or_none(geometry.get(attr))
                if value is not None:
                    entry[key] = value
        nodes.append(entry)

    edges: list[dict] = []
    for cell in cells:
        if cell.get("edge") != "1":
            continue
        src = cell_to_node.get(cell.get("source") or "")
        dst = cell_to_node.get(cell.get("target") or "")
        if not src or not dst:
            continue
        edge: dict = {"from": src, "to": dst}
        label = (cell.get("value") or "").strip()
        if label:
            edge["label"] = label
        edges.append(edge)

    if not nodes:
        raise DiagramParseError("diagram has no vertex cells")
    return {"title": title, "direction": "vertical", "nodes": nodes, "edges": edges}


# --- canonical validation -------------------------------------------------------


def normalize_model(model: object) -> dict:
    """Validate and normalize a canonical model dict.

    Accepts the output of ``parse_drawio_to_model`` or a user-supplied
    ``{model: ...}`` body. Enforces the same structural and length limits as
    ``create_drawio`` and returns a clean canonical dict with the optional
    geometry/group/edge-label keys present only when meaningful.
    """
    if not isinstance(model, dict):
        raise DiagramParseError("model must be an object")

    title = str(model.get("title") or FALLBACK_TITLE).strip()
    if len(title) > MAX_TITLE_CHARS:
        raise DiagramParseError(f"title must be at most {MAX_TITLE_CHARS} characters")
    if not title:
        title = FALLBACK_TITLE

    direction = str(model.get("direction") or "vertical").strip()
    if direction not in ("vertical", "horizontal"):
        raise DiagramParseError("direction must be 'vertical' or 'horizontal'")

    raw_nodes = model.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise DiagramParseError("nodes must be a non-empty array")
    if len(raw_nodes) > MAX_NODES:
        raise DiagramParseError(f"nodes must contain at most {MAX_NODES} items")

    nodes: list[dict] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(raw_nodes):
        if not isinstance(raw, dict):
            raise DiagramParseError(f"nodes[{index}] must be an object")
        node_id = str(raw.get("id") or "").strip()
        label = str(raw.get("label") or "").strip()
        if not node_id or not label:
            raise DiagramParseError(f"nodes[{index}] requires non-empty id and label")
        if len(node_id) > MAX_NODE_ID_CHARS:
            raise DiagramParseError(
                f"node id at nodes[{index}] must be at most {MAX_NODE_ID_CHARS} characters"
            )
        if len(label) > MAX_NODE_LABEL_CHARS:
            raise DiagramParseError(
                f"node 'id' label must be at most {MAX_NODE_LABEL_CHARS} characters"
            )
        if node_id in seen_ids:
            raise DiagramParseError(f"duplicate node id: '{node_id}'")
        seen_ids.add(node_id)

        entry: dict = {"id": node_id, "label": label}
        group = raw.get("group")
        if isinstance(group, str) and group.strip():
            cleaned = group.strip()
            if len(cleaned) > MAX_NODE_GROUP_CHARS:
                raise DiagramParseError(
                    f"node '{node_id}' group must be at most {MAX_NODE_GROUP_CHARS} characters"
                )
            entry["group"] = cleaned
        for key in ("x", "y", "w", "h"):
            value = raw.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_GEOM:
                entry[key] = value
        nodes.append(entry)

    raw_edges = model.get("edges") or []
    if not isinstance(raw_edges, list):
        raise DiagramParseError("edges must be an array")
    if len(raw_edges) > MAX_EDGES:
        raise DiagramParseError(f"edges must contain at most {MAX_EDGES} items")

    edges: list[dict] = []
    for index, raw in enumerate(raw_edges):
        if not isinstance(raw, dict):
            raise DiagramParseError(f"edges[{index}] must be an object")
        from_id = str(raw.get("from") or "").strip()
        to_id = str(raw.get("to") or "").strip()
        if not from_id or not to_id:
            raise DiagramParseError(f"edges[{index}] requires non-empty from and to")
        if from_id not in seen_ids:
            raise DiagramParseError(f"edge {index} references unknown node 'from': '{from_id}'")
        if to_id not in seen_ids:
            raise DiagramParseError(f"edge {index} references unknown node 'to': '{to_id}'")
        edge: dict = {"from": from_id, "to": to_id}
        label = str(raw.get("label") or "").strip()
        if label:
            if len(label) > MAX_EDGE_LABEL_CHARS:
                raise DiagramParseError(
                    f"edge {index} label must be at most {MAX_EDGE_LABEL_CHARS} characters"
                )
            edge["label"] = label
        edges.append(edge)

    return {"title": title, "direction": direction, "nodes": nodes, "edges": edges}


def _int_or_none(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
