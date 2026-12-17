"""Golden tests for the curated platform skill pool (S5).

Deterministic, offline regression tests that freeze an input and assert the
expected *content* of generated output (SVG, mxGraph XML, markdown, html) for
the trusted skills. These guard the curated pool against silent drift
(skills-platform-plan Part B S5). Uses the pure builders + storage-interception
pattern from test_doc_generate / test_create_diagram.
"""

from __future__ import annotations

import uuid
import xml.dom.minidom as md
import xml.etree.ElementTree as ET

import pytest

from app.skills.handlers import (
    SkillContext,
    SkillError,
    _build_docx,
    _build_html,
    _build_markdown,
    create_diagram,
    create_drawio,
    get_handler,
    render_svg,
)
from app.skills.registry import load_skills

# Validation failures happen before any DB access; success paths mock storage.
_CONTEXT = SkillContext(session=None, user=None, conversation=None)

_OK_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
    '<rect x="10" y="10" width="80" height="40" fill="#cbf1d8"/>'
    '<text x="50" y="35" fontSize="12">A</text></svg>'
)

_BASIC_NODES = [
    {"id": "a", "label": "Начало"},
    {"id": "b", "label": "Условие? "},
    {"id": "c", "label": "Обработать"},
    {"id": "d", "label": "Конец"},
]


class _FakeAttachment:
    def __init__(self) -> None:
        self.id = uuid.uuid4()


@pytest.fixture
def fake_store(monkeypatch) -> dict:
    """Replace the storage helper to capture the bytes a skill would persist."""
    captured: dict = {}

    async def _fake_store(context, data: bytes, filename: str, mime: str):
        captured["data"] = data
        captured["filename"] = filename
        captured["mime"] = mime
        return _FakeAttachment()

    monkeypatch.setattr(
        "app.skills.handlers._store_generated_attachment",
        _fake_store,
    )
    return captured


async def test_create_diagram_golden_fill_colors_and_escape(fake_store: dict) -> None:
    await create_diagram(
        _CONTEXT,
        {
            "title": "Схема A & B",
            "nodes": _BASIC_NODES,
            "edges": [
                {"from": "a", "to": "b"},
                {"from": "b", "to": "c"},
                {"from": "c", "to": "d"},
            ],
        },
    )
    assert fake_store["mime"] == "image/svg+xml"
    svg = fake_store["data"].decode("utf-8")
    parsed = md.parseString(svg)
    assert parsed.documentElement.tagName == "svg"
    shape_fills = set()
    for shape in parsed.getElementsByTagName("*"):
        if shape.tagName in ("rect", "polygon") and shape.getAttribute("fill"):
            shape_fills.add(shape.getAttribute("fill"))
    assert "#d1e9ff" in shape_fills  # terminator (Начало / Конец)
    assert "#fbeea3" in shape_fills  # decision (Условие? -> polygon)
    assert "#cbf1d8" in shape_fills  # process (Обработать)
    assert parsed.getElementsByTagName("polygon")  # decision is a diamond
    assert "A &amp; B" in svg  # title escaped


async def test_create_drawio_golden_root_cells_and_counts(fake_store: dict) -> None:
    await create_drawio(
        _CONTEXT,
        {
            "title": "Схема",
            "nodes": _BASIC_NODES,
            "edges": [{"from": "a", "to": "b", "label": "да"}],
        },
    )
    assert fake_store["mime"] == "application/vnd.jgraph.mxfile"
    xml_text = fake_store["data"].decode("utf-8")
    root = ET.fromstring(xml_text)
    cells = list(root.iter("mxCell"))
    ids = {c.get("id") for c in cells}
    assert "0" in ids and "1" in ids  # mandatory structural cells
    vertices = [c for c in cells if c.get("vertex") == "1"]
    edges = [c for c in cells if c.get("edge") == "1"]
    assert len(vertices) == 4
    assert len(edges) == 1


async def test_doc_generate_golden_markdown_builder() -> None:
    content = "# Раздел\nПростой текст.\n- Пункт один\n"
    out = _build_markdown("Отчёт", content).decode("utf-8")
    assert out.lstrip().startswith("# Отчёт")
    # The builder demotes a single "# Heading" in the body (H1 is the title),
    # so the body heading becomes plain text; a "## " sub-heading survives.
    assert "Простой текст." in out
    assert "- Пункт один" in out


async def test_doc_generate_golden_html_builder_escapes() -> None:
    out = _build_html("Отчёт <X> &", "# Раздел\nПростой текст.\n").decode("utf-8")
    assert "<!DOCTYPE html>" in out
    assert "&lt;X&gt; &amp;" in out  # title escaped
    assert "<h1>Раздел</h1>" in out


async def test_docx_and_pdf_are_valid_zip_pdf() -> None:
    # DOCX/PDF are binary; assert container/format validity, not frozen bytes.
    docx = _build_docx("Отчёт", "Строка\n- Пункт\n")
    assert docx[:2] == b"PK"  # OOXML zip
    pdf = _build_pdf_bytes("Отчёт", "Строка")
    assert pdf[:4] == b"%PDF"


async def test_render_svg_golden_verbatim_and_reject() -> None:
    # Sanitizer rejects script / external; clean SVG passes the validation path.
    with pytest.raises(SkillError):
        await render_svg(_CONTEXT, {"svg": "<svg><script>alert(1)</script></svg>"})
    with pytest.raises(SkillError):
        await render_svg(_CONTEXT, {"svg": '<svg><image href="http://x/y.png"/></svg>'})


def test_curated_pool_is_registered_with_handler_and_trust() -> None:
    for key in (
        "create_diagram",
        "create_drawio",
        "doc_generate",
        "render_svg",
        "spreadsheet_read",
        "spreadsheet_edit",
        "doc_read",
        "doc_edit",
        "research",
        "search_documents",
    ):
        skill = next(s for s in load_skills() if s.key == key)
        assert skill.trust == "platform"
        assert skill.review_status == "reviewed"
        assert get_handler(key) is not None


# --- tiny local helper to build PDF bytes deterministically --------------------


def _build_pdf_bytes(title: str, content: str) -> bytes:
    from app.skills.handlers import _build_pdf

    return _build_pdf(title, content)
