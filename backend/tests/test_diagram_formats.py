from __future__ import annotations

import uuid

import pytest

from app.services.chat import _attachment_ids_from_payload
from app.skills.handlers import SkillContext, create_diagram

_CONTEXT = SkillContext(session=None, user=None, conversation=None)

_NODES = [
    {"id": "a", "label": "Начало"},
    {"id": "b", "label": "Шаг"},
    {"id": "c", "label": "Конец"},
]
_EDGES = [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]


class _FakeAttachment:
    def __init__(self) -> None:
        self.id = uuid.uuid4()


@pytest.fixture
def captured_store(monkeypatch) -> list[dict]:
    captured: list[dict] = []

    async def _fake_store(context, data: bytes, filename: str, mime: str):
        captured.append({"data": data, "filename": filename, "mime": mime})
        return _FakeAttachment()

    monkeypatch.setattr(
        "app.skills.handlers._store_generated_attachment",
        _fake_store,
    )
    return captured


async def test_create_diagram_formats_both_from_one_model(captured_store: list[dict]) -> None:
    result = await create_diagram(
        _CONTEXT,
        {"title": "Схема", "nodes": _NODES, "edges": _EDGES, "formats": ["svg", "drawio"]},
    )
    # Two files stored from a single call: SVG first, then .drawio.
    assert len(captured_store) == 2
    assert captured_store[0]["mime"] == "image/svg+xml"
    assert captured_store[0]["filename"].endswith(".svg")
    assert captured_store[1]["mime"] == "application/vnd.jgraph.mxfile"
    assert captured_store[1]["filename"].endswith(".drawio")
    payload = result.payload
    assert payload is not None
    assert len(payload["files"]) == 2
    assert {f["filename"] for f in payload["files"]} == {
        payload["filename"],
        payload["files"][1]["filename"],
    }


async def test_default_format_is_svg_only(captured_store: list[dict]) -> None:
    await create_diagram(_CONTEXT, {"title": "Схема", "nodes": _NODES, "edges": _EDGES})
    assert len(captured_store) == 1
    assert captured_store[0]["mime"] == "image/svg+xml"


def test_attachment_ids_from_payload_collects_files_list() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    ids = _attachment_ids_from_payload(
        {"attachment_id": str(a), "files": [{"attachment_id": str(a)}, {"attachment_id": str(b)}]}
    )
    assert ids == (a, b)
