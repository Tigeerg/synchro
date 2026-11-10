from __future__ import annotations

from xml.dom import minidom

import pytest

from app.skills.handlers import (
    SkillContext,
    SkillError,
    create_diagram,
    get_handler,
)
from app.skills.registry import load_skills, skills_for_agent

# The handler is pure (no DB access), so a bare context is enough.
_CONTEXT = SkillContext(session=None, user=None, conversation=None)

_BASIC_NODES = [
    {"id": "a", "label": "Получить данные"},
    {"id": "b", "label": "Обработать"},
    {"id": "c", "label": "Показать результат"},
]


async def test_create_diagram_builds_valid_svg_with_counts() -> None:
    result = await create_diagram(
        _CONTEXT,
        {
            "title": "Пайплайн",
            "nodes": _BASIC_NODES,
            "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c", "label": "затем"}],
        },
    )
    assert "3 бл." in result.summary
    assert "2 связ." in result.summary
    assert result.payload is not None
    assert result.payload["title"] == "Пайплайн"
    assert result.payload["width"] > 0 and result.payload["height"] > 0

    svg = result.payload["svg"]
    # Must be well-formed XML with a viewBox and every block label present.
    parsed = minidom.parseString(svg)
    root = parsed.documentElement
    assert root.tagName == "svg"
    assert root.getAttribute("viewBox")
    assert root.getAttribute("width") == "100%"
    for node in _BASIC_NODES:
        assert node["label"] in svg
    assert "getAttribute" not in root.getAttribute("viewBox")  # sanity: real coords


async def test_horizontal_layout_differs_from_vertical() -> None:
    arguments = {
        "title": "Поток",
        "nodes": _BASIC_NODES,
        "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}],
    }
    vertical = await create_diagram(_CONTEXT, {**arguments, "direction": "vertical"})
    horizontal = await create_diagram(_CONTEXT, {**arguments, "direction": "horizontal"})
    assert vertical.payload is not None and horizontal.payload is not None
    # Vertical stacks blocks top-down (tall), horizontal lays them side-by-side (wide).
    assert vertical.payload["height"] > horizontal.payload["height"]
    assert horizontal.payload["width"] > vertical.payload["width"]


async def test_create_diagram_requires_title() -> None:
    with pytest.raises(SkillError):
        await create_diagram(_CONTEXT, {"nodes": _BASIC_NODES})
    with pytest.raises(SkillError):
        await create_diagram(_CONTEXT, {"title": "  ", "nodes": _BASIC_NODES})


async def test_create_diagram_requires_non_empty_nodes() -> None:
    with pytest.raises(SkillError):
        await create_diagram(_CONTEXT, {"title": "Схема"})
    with pytest.raises(SkillError):
        await create_diagram(_CONTEXT, {"title": "Схема", "nodes": []})


async def test_create_diagram_rejects_unknown_edge_ref() -> None:
    with pytest.raises(SkillError, match="from"):
        await create_diagram(
            _CONTEXT,
            {
                "title": "Схема",
                "nodes": _BASIC_NODES,
                "edges": [{"from": "ghost", "to": "b"}],
            },
        )
    with pytest.raises(SkillError, match="to"):
        await create_diagram(
            _CONTEXT,
            {
                "title": "Схема",
                "nodes": _BASIC_NODES,
                "edges": [{"from": "a", "to": "ghost"}],
            },
        )


async def test_create_diagram_rejects_duplicate_node_ids() -> None:
    with pytest.raises(SkillError, match="duplicate"):
        await create_diagram(
            _CONTEXT,
            {
                "title": "Схема",
                "nodes": [
                    {"id": "a", "label": "Первый"},
                    {"id": "a", "label": "Дубль"},
                ],
            },
        )


async def test_create_diagram_escapes_xml() -> None:
    result = await create_diagram(
        _CONTEXT,
        {
            "title": "Тест <one>",
            "nodes": [{"id": "a", "label": "A & B <x>"}],
            "edges": [],
        },
    )
    assert result.payload is not None
    svg = result.payload["svg"]
    # Still parses, and the raw special chars are escaped.
    minidom.parseString(svg)
    assert "A &amp; B &lt;x&gt;" in svg
    assert "Тест &lt;one&gt;" in svg


def test_create_diagram_is_registered_everywhere() -> None:
    from app.skills.handlers import HANDLERS

    assert "create_diagram" in HANDLERS
    assert get_handler("create_diagram") is create_diagram
    assert any(skill.key == "create_diagram" for skill in load_skills())
    assert any(skill.key == "create_diagram" for skill in skills_for_agent("documentalist"))


# --- size guard (transport truncates tool results at 4000 chars) ----------------


async def _make_big_nodes(count: int, label: str | None = None) -> list[dict[str, str]]:
    """Build `count` nodes with (optionally) long identical labels."""
    if label is None:
        label = "Лабораторная работа по анализу данных и машинному обучению №42"
    return [{"id": f"n{i}", "label": label} for i in range(count)]


async def test_size_guard_small_diagram_succeeds() -> None:
    # 3 blocks with modest labels: well under the 4000-char transport limit.
    result = await create_diagram(
        _CONTEXT,
        {
            "title": "Пайплайн",
            "nodes": _BASIC_NODES,
            "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}],
        },
    )
    assert result.payload is not None
    assert result.payload["svg"].endswith("</svg>")  # complete, not truncated


async def test_size_guard_big_diagram_raises_skillerror() -> None:
    # 15 blocks with long labels -> serialized JSON would exceed 4000 chars and
    # get truncated by the transport; the handler must fail honestly instead.
    with pytest.raises(SkillError, match="Схема слишком большая"):
        await create_diagram(
            _CONTEXT,
            {
                "title": "Очень длинное название схемы про обработку документов и вызовы",
                "nodes": await _make_big_nodes(15),
                "edges": [],
            },
        )


# --- schema limits ---------------------------------------------------------------


async def test_too_many_nodes_rejected() -> None:
    with pytest.raises(SkillError, match="at most 20"):
        await create_diagram(
            _CONTEXT,
            {"title": "Схема", "nodes": await _make_big_nodes(21, label="Блок")},
        )


async def test_too_many_edges_rejected() -> None:
    nodes = await _make_big_nodes(20, label="Блок")
    # 41 edges (all referencing valid nodes) pushes past the 40-item limit.
    edges = [{"from": "n0", "to": "n1"} for _ in range(41)]
    with pytest.raises(SkillError, match="at most 40"):
        await create_diagram(_CONTEXT, {"title": "Схема", "nodes": nodes, "edges": edges})


async def test_overlong_title_rejected() -> None:
    node = {"id": "a", "label": "A"}
    with pytest.raises(SkillError, match="title"):
        await create_diagram(_CONTEXT, {"title": "т" * 121, "nodes": [node]})


async def test_overlong_node_label_and_group_rejected() -> None:
    with pytest.raises(SkillError, match="label"):
        await create_diagram(
            _CONTEXT,
            {"title": "Схема", "nodes": [{"id": "a", "label": "т" * 81}]},
        )
    with pytest.raises(SkillError, match="group"):
        await create_diagram(
            _CONTEXT,
            {"title": "Схема", "nodes": [{"id": "a", "label": "A", "group": "г" * 41}]},
        )


async def test_overlong_edge_label_rejected() -> None:
    node = {"id": "a", "label": "A"}
    with pytest.raises(SkillError, match="label"):
        await create_diagram(
            _CONTEXT,
            {
                "title": "Схема",
                "nodes": [node, {"id": "b", "label": "B"}],
                "edges": [{"from": "a", "to": "b", "label": "п" * 61}],
            },
        )


async def test_invalid_direction_rejected() -> None:
    with pytest.raises(SkillError, match="direction"):
        await create_diagram(
            _CONTEXT,
            {"title": "Схема", "nodes": [{"id": "a", "label": "A"}], "direction": "diagonal"},
        )


async def test_non_object_node_and_non_string_id_rejected() -> None:
    # A node that isn't an object.
    with pytest.raises(SkillError, match=r"nodes\[0\]"):
        await create_diagram(_CONTEXT, {"title": "Схема", "nodes": ["not-an-object"]})
    # A non-string node id.
    with pytest.raises(SkillError, match="id"):
        await create_diagram(_CONTEXT, {"title": "Схема", "nodes": [{"id": 7, "label": "A"}]})


async def test_non_object_edge_rejected() -> None:
    with pytest.raises(SkillError, match=r"edges\[0\]"):
        await create_diagram(
            _CONTEXT,
            {"title": "Схема", "nodes": [{"id": "a", "label": "A"}], "edges": ["x"]},
        )


async def test_edge_label_is_escaped_and_quotes_in_label_escaped() -> None:
    result = await create_diagram(
        _CONTEXT,
        {
            "title": "Схема",
            "nodes": [{"id": "a", "label": 'A "quoted"'}],  # quotes in the label
            # edge label with chars that would break SVG if not escaped
            "edges": [{"from": "a", "to": "a", "label": 'then <"x"> &'}],
        },
    )
    assert result.payload is not None
    svg = result.payload["svg"]
    minidom.parseString(svg)  # must still be well-formed
    assert "A &quot;quoted&quot;" in svg
    assert "then &lt;&quot;x&quot;&gt; &amp;" in svg
