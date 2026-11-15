from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET

import pytest
from sqlalchemy import select

from app.models.attachment import ConversationAttachment
from app.models.chat import Conversation
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.diagram_roundtrip import normalize_model, parse_drawio_to_model
from app.skills.diagrams import render_drawio_xml, render_svg_diagram
from app.skills.handlers import SkillContext, create_diagram, create_drawio
from tests.conftest import register_second_user

_BASIC_NODES = [
    {"id": "a", "label": "Получить данные"},
    {"id": "b", "label": "Обработать"},
    {"id": "c", "label": "Показать результат"},
]


async def _conversation(app, owner: dict) -> SkillContext:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )


def _scratch_dir(app, tmp_path) -> str:
    scratch = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(scratch)
    return str(scratch)


async def _new_chat(client, headers) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _file_model(app, attachment_id) -> dict | None:
    async with app.state.db.session_factory() as session:
        row = await session.scalar(
            select(WorkspaceFile)
            .join(
                ConversationAttachment,
                ConversationAttachment.file_id == WorkspaceFile.id,
            )
            .where(ConversationAttachment.id == attachment_id)
        )
        return None if row is None or row.diagram_model is None else dict(row.diagram_model)


# --- D2: generation persists the canonical model --------------------------------


async def test_create_diagram_stores_roundtrippable_model_with_full_geometry(
    app, owner, client, tmp_path
) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_diagram(
        context,
        {
            "title": "Пайплайн",
            "direction": "horizontal",
            "nodes": [
                {
                    "id": "a",
                    "label": "Начало",
                    "group": "Верх",
                    "x": 40,
                    "y": 40,
                    "w": 240,
                    "h": 70,
                },
                {"id": "b", "label": "Процесс"},
                {"id": "c", "label": "Конец"},
            ],
            "edges": [{"from": "a", "to": "b", "label": "да"}, {"from": "b", "to": "c"}],
        },
    )
    payload = result.payload
    assert payload is not None

    model = await _file_model(app, uuid.UUID(payload["attachment_id"]))
    assert model is not None
    assert model["title"] == "Пайплайн"
    assert model["direction"] == "horizontal"
    assert model["nodes"][0]["id"] == "a"
    assert model["nodes"][0]["group"] == "Верх"
    assert model["nodes"][0]["x"] == 40 and model["nodes"][0]["y"] == 40
    assert model["nodes"][0]["w"] == 240 and model["nodes"][0]["h"] == 70
    assert model["edges"][0]["label"] == "да"
    # The stored model round-trips: re-rendering + parsing yields a valid model.
    normalized = normalize_model(parse_drawio_to_model(_render(model)))
    assert normalized["nodes"] and normalized["title"] == "Пайплайн"


async def test_create_drawio_stores_diagram_model(app, owner, client, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_drawio(
        context,
        {
            "title": "Архитектура",
            "nodes": _BASIC_NODES,
            "edges": [{"from": "a", "to": "b", "label": "затем"}],
        },
    )
    payload = result.payload
    assert payload is not None

    model = await _file_model(app, uuid.UUID(payload["attachment_id"]))
    assert model is not None
    assert model["title"] == "Архитектура"
    assert model["direction"] == "vertical"
    assert [n["id"] for n in model["nodes"]] == ["a", "b", "c"]
    assert model["edges"][0]["label"] == "затем"


# --- D3: drawio <-> canonical round-trip is idempotent --------------------------


def _render(model: dict) -> str:
    return render_drawio_xml(model["title"], model["nodes"], model.get("edges", []))


def _fragment(model: dict) -> dict:
    """The equivalent canonical content ignoring extra list ordering nuance."""
    return {
        "title": model["title"],
        "direction": model.get("direction", "vertical"),
        "nodes": [{k: v for k, v in n.items()} for n in model["nodes"]],
        "edges": [{k: v for k, v in e.items()} for e in model.get("edges", [])],
    }


def parse_fragment(model: dict) -> dict:
    return _fragment(model)


def test_drawio_roundtrip_is_idempotent() -> None:
    model = {
        "title": "Пайплайн",
        "direction": "vertical",
        "nodes": [
            {"id": "a", "label": "Начало", "x": 120, "y": 100, "w": 240, "h": 70},
            {"id": "b", "label": "Обработать"},
            {"id": "c", "label": "Конец"},
        ],
        "edges": [
            {"from": "a", "to": "b", "label": "да"},
            {"from": "b", "to": "c", "label": "затем"},
        ],
    }
    drawio1 = _render(model)
    canonical1 = normalize_model(parse_drawio_to_model(drawio1))
    drawio2 = _render(canonical1)
    canonical2 = normalize_model(parse_drawio_to_model(drawio2))
    assert _fragment(canonical1) == _fragment(canonical2)
    # Node ids are preserved as the mxCell value across the trip.
    assert [n["id"] for n in canonical2["nodes"]] == ["Начало", "Обработать", "Конец"]

    # SVG regenerated from the round-tripped model is well-formed XML.
    svg, _w, _h = render_svg_diagram(
        canonical2["title"], canonical2["nodes"], canonical2["edges"], canonical2["direction"]
    )
    root = ET.fromstring(svg)
    assert root.tag.rsplit("}", 1)[-1] == "svg"


def test_parse_drawio_rejects_malformed_xml_and_empty_stream() -> None:
    with pytest.raises(ValueError):
        parse_drawio_to_model("<not-closed")
    with pytest.raises(ValueError):
        parse_drawio_to_model("<mxfile></mxfile>")
    with pytest.raises(ValueError):
        parse_drawio_to_model("")


# --- HTTP surface ------------------------------------------------------------------


async def test_http_diagram_endpoints_and_replace(app, owner, client, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_drawio(context, {"title": "До", "nodes": _BASIC_NODES, "edges": []})
    assert result.payload is not None
    conv_id = str(context.conversation.id)
    attachment_id = result.payload["attachment_id"]

    # GET /diagram returns canonical JSON.
    diagram = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram",
        headers=owner["headers"],
    )
    assert diagram.status_code == 200, diagram.text
    body = diagram.json()
    assert set(body) == {"title", "direction", "nodes", "edges"}
    assert body["title"] == "До"
    assert body["direction"] == "vertical"
    assert len(body["nodes"]) == 3

    # GET /diagram/svg returns a nice SVG.
    svg_response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram/svg",
        headers=owner["headers"],
    )
    assert svg_response.status_code == 200
    assert svg_response.headers["content-type"].startswith("image/svg+xml")
    assert b"<svg" in svg_response.content
    ET.fromstring(svg_response.content.decode("utf-8"))

    # GET /diagram/drawio is a regenerated downloadable .drawio.
    drawio_response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram/drawio",
        headers=owner["headers"],
    )
    assert drawio_response.status_code == 200
    assert drawio_response.headers["content-type"] == "application/vnd.jgraph.mxfile"
    ET.fromstring(drawio_response.content.decode("utf-8"))

    # Replace via {drawio: ...} and verify GET /diagram reflects it.
    new_drawio = _render(
        {
            "title": "После",
            "direction": "vertical",
            "nodes": [
                {"id": "x", "label": "X", "x": 10, "y": 10, "w": 240, "h": 70},
                {"id": "y", "label": "Y"},
            ],
            "edges": [{"from": "x", "to": "y", "label": "вперёд"}],
        }
    )
    replaced = await client.post(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram/replace",
        json={"drawio": new_drawio},
        headers=owner["headers"],
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["title"] == "После"
    assert [n["id"] for n in replaced.json()["nodes"]] == ["X", "Y"]

    diagram2 = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram",
        headers=owner["headers"],
    )
    assert diagram2.status_code == 200
    assert diagram2.json()["title"] == "После"
    assert len(diagram2.json()["nodes"]) == 2


async def test_http_replace_with_model_roundtrips(app, owner, client, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_drawio(context, {"title": "До", "nodes": _BASIC_NODES, "edges": []})
    assert result.payload is not None
    conv_id = str(context.conversation.id)
    attachment_id = result.payload["attachment_id"]

    replaced = await client.post(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram/replace",
        json={
            "model": {
                "title": "Своя",
                "direction": "horizontal",
                "nodes": [{"id": "p", "label": "P", "x": 5, "y": 5}, {"id": "q", "label": "Q"}],
                "edges": [{"from": "p", "to": "q"}],
            }
        },
        headers=owner["headers"],
    )
    assert replaced.status_code == 200, replaced.text
    body = replaced.json()
    assert body["title"] == "Своя"
    assert body["direction"] == "horizontal"
    assert len(body["nodes"]) == 2

    diagram = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram",
        headers=owner["headers"],
    )
    assert diagram.status_code == 200
    assert diagram.json()["title"] == "Своя"


async def test_http_diagram_ownership_and_validation(app, owner, client, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_drawio(context, {"title": "Схема", "nodes": _BASIC_NODES, "edges": []})
    assert result.payload is not None
    conv_id = str(context.conversation.id)
    attachment_id = result.payload["attachment_id"]

    other = await register_second_user(client)
    other_conv = await _new_chat(client, other["headers"])
    other_conversation_id = other_conv["id"]

    # Second user cannot read the owner's diagram (conversation not owned).
    foreign = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram",
        headers=other["headers"],
    )
    assert foreign.status_code == 404
    # Second user cannot slam the replace endpoint on the owner's diagram.
    foreign_replace = await client.post(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram/replace",
        json={"drawio": _render({"title": "t", "nodes": [{"id": "a", "label": "A"}]})},
        headers=other["headers"],
    )
    assert foreign_replace.status_code == 404

    # Unknown attachment -> 404.
    missing = await client.get(
        f"/api/v1/conversations/{other_conversation_id}/attachments/{uuid.uuid4()}/diagram",
        headers=other["headers"],
    )
    assert missing.status_code == 404

    # Bad XML -> 422.
    bad = await client.post(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram/replace",
        json={"drawio": "<not-a-closing"},
        headers=owner["headers"],
    )
    assert bad.status_code == 422
    # Neither a drawio nor a model -> 422.
    none_given = await client.post(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram/replace",
        json={},
        headers=owner["headers"],
    )
    assert none_given.status_code == 422


async def test_replace_on_svg_attachment_keeps_valid_svg_bytes(
    app, owner, client, tmp_path
) -> None:
    from app.skills.handlers import create_diagram

    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_diagram(context, {"title": "Before", "nodes": _BASIC_NODES, "edges": []})
    assert result.payload is not None
    conv_id = str(context.conversation.id)
    attachment_id = result.payload["attachment_id"]
    original = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/download",
        headers=owner["headers"],
    )
    assert b"<svg" in original.content

    new_drawio = _render(
        {
            "title": "After",
            "direction": "vertical",
            "nodes": [{"id": "x", "label": "X"}, {"id": "y", "label": "Y"}],
            "edges": [{"from": "x", "to": "y"}],
        }
    )
    replaced = await client.post(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/diagram/replace",
        json={"drawio": new_drawio},
        headers=owner["headers"],
    )
    assert replaced.status_code == 200, replaced.text

    after = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{attachment_id}/download",
        headers=owner["headers"],
    )
    assert b"<svg" in after.content
    assert b"<mxfile" not in after.content
