from __future__ import annotations

import xml.etree.ElementTree as ET
from xml.dom import minidom

from app.skills.diagrams import (
    ROLE_COLORS,
    layered_layout,
    node_role,
    render_drawio_xml,
    render_svg_diagram,
)

# --- layout correctness ---------------------------------------------------------


def test_linear_chain_assigns_strictly_increasing_layers() -> None:
    nodes = [{"id": x, "label": x} for x in ("a", "b", "c", "d")]
    edges = [
        {"from": "a", "to": "b"},
        {"from": "b", "to": "c"},
        {"from": "c", "to": "d"},
    ]
    layout = layered_layout(nodes, edges)
    assert layout["a"][0] == 0
    assert layout["b"][0] == 1
    assert layout["c"][0] == 2
    assert layout["d"][0] == 3


def test_parallel_branches_land_on_the_same_layer() -> None:
    nodes = [{"id": x, "label": x} for x in ("root", "p1", "p2", "join")]
    edges = [
        {"from": "root", "to": "p1"},
        {"from": "root", "to": "p2"},
        {"from": "p1", "to": "join"},
        {"from": "p2", "to": "join"},
    ]
    layout = layered_layout(nodes, edges)
    assert layout["p1"][0] == layout["p2"][0] == 1  # same layer
    assert layout["join"][0] == 2


def test_decision_loop_back_edge_is_ignored_for_layering() -> None:
    # c -> b is a back edge ("нет → ещё раз"); it must not pull b up to the top.
    nodes = [{"id": x, "label": x} for x in ("a", "b", "c")]
    edges = [
        {"from": "a", "to": "b"},
        {"from": "b", "to": "c"},
        {"from": "c", "to": "b"},  # loop back
    ]
    layout = layered_layout(nodes, edges)
    assert layout["a"][0] == 0
    assert layout["b"][0] == 1
    assert layout["c"][0] == 2


def _node_boxes(svg: str) -> list[tuple[int, int, int, int]]:
    """Locate node rects (rx="12") in SVG output, in document (node) order."""
    doc = minidom.parseString(svg)
    boxes: list[tuple[int, int, int, int]] = []
    for rect in doc.getElementsByTagName("rect"):
        if rect.getAttribute("rx") == "12":
            boxes.append(
                (
                    int(rect.getAttribute("x")),
                    int(rect.getAttribute("y")),
                    int(rect.getAttribute("width")),
                    int(rect.getAttribute("height")),
                )
            )
    return boxes


def _rects_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    # Strict interior overlap; touching edges/touching corners are allowed.
    return not (ax + aw <= bx or bx + bw <= ax or ay + ah <= by or by + bh <= ay)


def test_auto_layout_boxes_never_overlap() -> None:
    nodes = [{"id": f"n{i}", "label": "Блок с тестом " * 3 + str(i)} for i in range(8)]
    edges = [
        {"from": "n0", "to": "n1"},
        {"from": "n0", "to": "n2"},
        {"from": "n1", "to": "n3"},
        {"from": "n2", "to": "n3"},
        {"from": "n3", "to": "n4"},
        {"from": "n3", "to": "n5"},
        {"from": "n4", "to": "n6"},
        {"from": "n5", "to": "n7"},
        {"from": "n6", "to": "n7"},
    ]
    svg, _, _ = render_svg_diagram("Схема", nodes, edges, "vertical")
    boxes = _node_boxes(svg)
    assert len(boxes) == len(nodes)
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            assert not _rects_overlap(boxes[i], boxes[j]), (boxes[i], boxes[j])


# --- rendering quality / well-formedness ----------------------------------------


def test_svg_is_well_formed_with_positive_size() -> None:
    nodes = [{"id": x, "label": x} for x in ("a", "b", "c")]
    edges = [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]
    svg, width, height = render_svg_diagram("Пайплайн", nodes, edges, "vertical")
    doc = minidom.parseString(svg)  # raises on malformed XML
    assert doc.documentElement.tagName == "svg"
    assert width > 0 and height > 0


def test_svg_contains_svg_marker_and_role_fills() -> None:
    nodes = [
        {"id": "s", "label": "Начало"},
        {"id": "q", "label": "Готово?"},
        {"id": "p", "label": "Варить бульон"},
        {"id": "e", "label": "Конец"},
    ]
    edges = [{"from": "s", "to": "q"}, {"from": "q", "to": "p"}, {"from": "p", "to": "e"}]
    svg, _, _ = render_svg_diagram("Схема", nodes, edges, "vertical")
    doc = minidom.parseString(svg)

    assert doc.getElementsByTagName("svg")
    markers = doc.getElementsByTagName("marker")
    assert markers and markers[0].getAttribute("id")

    rects = [r for r in doc.getElementsByTagName("rect") if r.getAttribute("rx") == "12"]
    assert len(rects) == len(nodes)
    fills = {rect.getAttribute("fill") for rect in rects}
    # terminator / decision / process fills all make it into the SVG.
    assert ROLE_COLORS["terminator"][0] in fills  # #d1e9ff
    assert ROLE_COLORS["decision"][0] in fills  # #fbeea3
    assert ROLE_COLORS["process"][0] in fills  # #cbf1d8


def test_drawio_is_well_formed_with_matching_counts() -> None:
    nodes = [{"id": x, "label": x} for x in ("a", "b", "c")]
    edges = [{"from": "a", "to": "b", "label": "затем"}, {"from": "b", "to": "c"}]
    xml_data = render_drawio_xml("Пайплайн", nodes, edges)
    root = ET.fromstring(xml_data)  # raises on malformed XML
    assert root.tag == "mxfile"

    vertices = [c for c in root.iter("mxCell") if c.get("vertex") == "1"]
    edge_cells = [c for c in root.iter("mxCell") if c.get("edge") == "1"]
    assert len(vertices) == 3
    assert len(edge_cells) == 2

    # Every vertex carries an mxGeometry with x/y.
    for vertex in vertices:
        geometry = vertex.find("mxGeometry")
        assert geometry is not None
        assert geometry.get("x") is not None and geometry.get("y") is not None

    # Edges reference existing vertex ids; edge labels land in value.
    cell_ids = {c.get("id") for c in vertices}
    for edge in edge_cells:
        assert edge.get("source") in cell_ids
        assert edge.get("target") in cell_ids
    assert any(edge.get("value") == "затем" for edge in edge_cells)


# --- geometry agreement (single source of truth) --------------------------------


def _svg_positions(svg: str) -> list[tuple[int, int]]:
    return [(x, y) for x, y, _, _ in _node_boxes(svg)]


def _drawio_positions(xml_data: str) -> list[tuple[int, int]]:
    root = ET.fromstring(xml_data)
    vertices = [
        c for c in root.iter("mxCell") if c.get("vertex") == "1" and c.get("id", "").startswith("n")
    ]
    vertices.sort(key=lambda c: int(c.get("id")[1:]))  # n<order>
    positions: list[tuple[int, int]] = []
    for vertex in vertices:
        geometry = vertex.find("mxGeometry")
        assert geometry is not None
        positions.append((int(geometry.get("x")), int(geometry.get("y"))))
    return positions


_AUTO_NODES = [
    {"id": "root", "label": "Начало"},
    {"id": "p1", "label": "Ветка один"},
    {"id": "p2", "label": "Ветка два"},
    {"id": "join", "label": "Собрать"},
]
_AUTO_EDGES = [
    {"from": "root", "to": "p1"},
    {"from": "root", "to": "p2"},
    {"from": "p1", "to": "join"},
    {"from": "p2", "to": "join"},
]


def test_svg_and_drawio_agree_on_block_positions() -> None:
    svg, _, _ = render_svg_diagram("Схема", _AUTO_NODES, _AUTO_EDGES, "vertical")
    xml_data = render_drawio_xml("Схема", _AUTO_NODES, _AUTO_EDGES)
    svg_pos = _svg_positions(svg)
    dio_pos = _drawio_positions(xml_data)
    assert len(svg_pos) == len(dio_pos) == len(_AUTO_NODES)
    # Absolute positions may carry format-specific offset (SVG reserves a title
    # band), but consecutive-node deltas must match: proves the shared layout.
    for i in range(1, len(_AUTO_NODES)):
        assert svg_pos[i][0] - svg_pos[i - 1][0] == dio_pos[i][0] - dio_pos[i - 1][0]
        assert svg_pos[i][1] - svg_pos[i - 1][1] == dio_pos[i][1] - dio_pos[i - 1][1]


def test_explicit_coordinates_win_in_both() -> None:
    nodes = [
        {"id": "a", "label": "A", "x": 120, "y": 200},
        {"id": "b", "label": "B", "x": 420, "y": 200},
    ]
    edges = [{"from": "a", "to": "b"}]
    svg, _, _ = render_svg_diagram("Схема", nodes, edges, "vertical")
    xml_data = render_drawio_xml("Схема", nodes, edges)
    assert _svg_positions(svg) == [(120, 200), (420, 200)]
    assert _drawio_positions(xml_data) == [(120, 200), (420, 200)]


# --- determinism & safety -------------------------------------------------------


def test_same_input_yields_identical_output() -> None:
    nodes = [{"id": x, "label": x} for x in ("a", "b", "c")]
    edges = [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]
    svg1, _, _ = render_svg_diagram("Схема", nodes, edges, "vertical")
    svg2, _, _ = render_svg_diagram("Схема", nodes, edges, "vertical")
    assert svg1 == svg2
    assert render_drawio_xml("Схема", nodes, edges) == render_drawio_xml("Схема", nodes, edges)


def test_svg_escapes_script_and_attribute_injection() -> None:
    # Markup specials are escaped (escape_xml), so no real <script> element and
    # no user-controlled attribute (event handler / javascript: href) can be
    # smuggled in — a label may only ever appear as inert escaped text content.
    nasty = '<script>alert(1)</script> javascript:alert(2)" onmouseover="alert(3)'
    nodes = [{"id": "a", "label": nasty}]
    edges = [{"from": "a", "to": "a"}]
    svg, _, _ = render_svg_diagram(nasty, nodes, edges, "vertical")
    assert "<script" not in svg
    assert 'href="javascript:' not in svg
    assert "xlink:href=" not in svg
    minidom.parseString(svg)  # still well-formed, no attribute breakout


def test_labels_with_specials_are_escaped_in_both() -> None:
    nodes = [{"id": "a", "label": "A & B <x>"}]
    edges = [{"from": "a", "to": "a", "label": "then <x> &"}]

    svg, _, _ = render_svg_diagram('S <t> & "q"', nodes, edges, "vertical")
    assert "A &amp; B &lt;x&gt;" in svg
    assert "S &lt;t&gt; &amp;" in svg
    minidom.parseString(svg)  # still well-formed

    xml_data = render_drawio_xml('S <t> & "q"', nodes, edges)
    assert "A &amp; B &lt;x&gt;" in xml_data
    ET.fromstring(xml_data)  # still well-formed


def test_node_role_picks_same_roles_as_handlers() -> None:
    # Mirrors the historical contract exercised via the thin handler aliases.
    assert node_role("Начало", 0, 3) == "terminator"
    assert node_role("Конец", 2, 3) == "terminator"
    assert node_role("Готово?", 1, 3) == "decision"
    assert node_role("Варить бульон", 1, 3) == "process"
