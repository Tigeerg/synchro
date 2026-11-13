from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET

import pytest

from app.models.chat import Conversation
from app.models.user import User
from app.services.chat import _resolve_skills, _tool_specs
from app.skills.handlers import (
    HANDLERS,
    SkillContext,
    SkillError,
    _render_drawio_xml,
    create_drawio,
    get_handler,
)
from app.skills.registry import load_skills
from tests.conftest import register_second_user

# Validation failures happen before any DB access, so a bare context exercises them.
_CONTEXT = SkillContext(session=None, user=None, conversation=None)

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


# --- XML generation ------------------------------------------------------------


def test_render_drawio_xml_is_well_formed_with_edges() -> None:
    xml_data = _render_drawio_xml(
        "Пайплайн",
        _BASIC_NODES,
        [{"from": "a", "to": "b"}, {"from": "b", "to": "c", "label": "затем"}],
    )
    root = ET.fromstring(xml_data)  # raises on malformed XML
    assert root.tag == "mxfile"
    diagram = root.find("diagram")
    assert diagram is not None
    model = diagram.find("mxGraphModel")
    assert model is not None
    graph_root = model.find("root")
    assert graph_root is not None

    cells = list(graph_root.iter("mxCell"))
    vertices = [c for c in cells if c.get("vertex") == "1"]
    edges = [c for c in cells if c.get("edge") == "1"]

    # Root cells plus the three nodes.
    assert len(vertices) == 3
    assert len(edges) == 2

    labels = {c.get("value") for c in vertices}
    assert labels == {"Получить данные", "Обработать", "Показать результат"}

    # source/target reference node cell ids.
    cell_ids = {c.get("id") for c in vertices}
    for edge in edges:
        assert edge.get("source") in cell_ids
        assert edge.get("target") in cell_ids

    # Edge labels land in value attributes.
    edge_values = {c.get("value") for c in edges}
    assert "затем" in edge_values


def test_render_drawio_xml_escapes_labels() -> None:
    xml_data = _render_drawio_xml(
        'Тест <one> & "quoted"',
        [{"id": "a", "label": "A & B <x>"}],
        [{"from": "a", "to": "a", "label": 'then <"x"> &'}],
    )
    # Must still parse.
    ET.fromstring(xml_data)
    # Raw specials are gone, escapes are present.
    assert "A &amp; B &lt;x&gt;" in xml_data
    assert 'Тест &lt;one&gt; &amp; "quoted"' in xml_data or "Тест &lt;one&gt;" in xml_data


def test_render_drawio_xml_uses_explicit_coordinates() -> None:
    xml_data = _render_drawio_xml(
        "Схема",
        [
            {"id": "a", "label": "A", "x": 120, "y": 200},
            {"id": "b", "label": "B", "x": 420, "y": 200},
        ],
        [{"from": "a", "to": "b"}],
    )
    root = ET.fromstring(xml_data)
    cells = {c.get("value"): c for c in root.iter("mxCell") if c.get("value") in ("A", "B")}
    geo_a = cells["A"].find("mxGeometry")
    geo_b = cells["B"].find("mxGeometry")
    assert geo_a.get("x") == "120" and geo_a.get("y") == "200"
    assert geo_b.get("x") == "420" and geo_b.get("y") == "200"


def test_render_drawio_xml_layout_has_geometry() -> None:
    xml_data = _render_drawio_xml("Схема", _BASIC_NODES, [])
    root = ET.fromstring(xml_data)
    nodes = [c for c in root.iter("mxCell") if c.get("vertex") == "1"]
    assert len(nodes) == 3
    # Every vertex carries an mxGeometry with x/y.
    for node in nodes:
        geometry = node.find("mxGeometry")
        assert geometry is not None
        assert geometry.get("x") is not None
        assert geometry.get("y") is not None


def test_drawio_layers_follow_flow_and_ignore_loops() -> None:
    from app.skills.handlers import _drawio_layers

    nodes = [{"id": x, "label": x} for x in ("a", "b", "c", "d")]
    # Linear a->b->c, plus a decision loop c->b ("нет") that must not pull b up.
    edges = [
        {"from": "a", "to": "b"},
        {"from": "b", "to": "c"},
        {"from": "c", "to": "d"},
        {"from": "c", "to": "b"},  # back edge
    ]
    layout = _drawio_layers(nodes, edges)
    assert layout["a"][0] == 0
    assert layout["b"][0] == 1
    assert layout["c"][0] == 2
    assert layout["d"][0] == 3


def test_drawio_layers_put_parallel_branches_on_same_layer() -> None:
    from app.skills.handlers import _drawio_layers

    nodes = [{"id": x, "label": x} for x in ("root", "p1", "p2", "join")]
    edges = [
        {"from": "root", "to": "p1"},
        {"from": "root", "to": "p2"},
        {"from": "p1", "to": "join"},
        {"from": "p2", "to": "join"},
    ]
    layout = _drawio_layers(nodes, edges)
    assert layout["p1"][0] == layout["p2"][0] == 1  # same layer
    assert layout["join"][0] == 2


def test_render_drawio_xml_applies_role_colors() -> None:
    from app.skills.handlers import _drawio_role

    # First/last render as terminators, a "?" node as a decision, the rest as process.
    assert _drawio_role("Начало", 0, 3) == "terminator"
    assert _drawio_role("Конец", 2, 3) == "terminator"
    assert _drawio_role("Готово?", 1, 3) == "decision"
    assert _drawio_role("Варить бульон", 1, 3) == "process"

    xml_data = _render_drawio_xml(
        "Схема",
        [
            {"id": "s", "label": "Начало"},
            {"id": "q", "label": "Готово?"},
            {"id": "e", "label": "Конец"},
        ],
        [],
    )
    root = ET.fromstring(xml_data)
    nodes = list(root.iter("mxCell"))
    styles = {c.get("value"): c.get("style") for c in nodes if c.get("value")}
    # Terminators use a distinct (blue) fill, decision a distinct (yellow) fill.
    assert "#d1e9ff" in styles["Начало"]  # terminator fill
    assert "#fbeea3" in styles["Готово?"]  # decision fill


# --- validation ----------------------------------------------------------------


async def test_create_drawio_requires_title() -> None:
    with pytest.raises(SkillError, match="title"):
        await create_drawio(_CONTEXT, {"nodes": _BASIC_NODES})


async def test_create_drawio_requires_non_empty_nodes() -> None:
    with pytest.raises(SkillError, match="nodes"):
        await create_drawio(_CONTEXT, {"title": "Схема"})
    with pytest.raises(SkillError, match="nodes"):
        await create_drawio(_CONTEXT, {"title": "Схема", "nodes": []})


async def test_create_drawio_rejects_unknown_edge_ref() -> None:
    with pytest.raises(SkillError, match="from"):
        await create_drawio(
            _CONTEXT,
            {"title": "Схема", "nodes": _BASIC_NODES, "edges": [{"from": "ghost", "to": "b"}]},
        )
    with pytest.raises(SkillError, match="to"):
        await create_drawio(
            _CONTEXT,
            {"title": "Схема", "nodes": _BASIC_NODES, "edges": [{"from": "a", "to": "ghost"}]},
        )


async def test_create_drawio_rejects_too_many_nodes_and_edges() -> None:
    nodes = [{"id": f"n{i}", "label": "Блок"} for i in range(201)]
    with pytest.raises(SkillError, match="nodes"):
        await create_drawio(_CONTEXT, {"title": "Схема", "nodes": nodes})

    nodes_ok = [{"id": f"n{i}", "label": "Блок"} for i in range(200)]
    edges = [{"from": "n0", "to": "n1"} for _ in range(401)]
    with pytest.raises(SkillError, match="edges"):
        await create_drawio(_CONTEXT, {"title": "Схема", "nodes": nodes_ok, "edges": edges})


async def test_create_drawio_rejects_overlong_fields() -> None:
    with pytest.raises(SkillError, match="title"):
        await create_drawio(_CONTEXT, {"title": "т" * 121, "nodes": [{"id": "a", "label": "A"}]})
    with pytest.raises(SkillError, match="label"):
        await create_drawio(
            _CONTEXT, {"title": "Схема", "nodes": [{"id": "a", "label": "п" * 201}]}
        )
    with pytest.raises(SkillError, match="label"):
        await create_drawio(
            _CONTEXT,
            {
                "title": "Схема",
                "nodes": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
                "edges": [{"from": "a", "to": "b", "label": "п" * 121}],
            },
        )


async def test_create_drawio_rejects_duplicate_node_ids() -> None:
    with pytest.raises(SkillError, match="duplicate"):
        await create_drawio(
            _CONTEXT,
            {"title": "Схема", "nodes": [{"id": "a", "label": "X"}, {"id": "a", "label": "Y"}]},
        )


# --- filename sanitation -------------------------------------------------------


async def test_create_drawio_filename_is_sanitized(app, owner, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_drawio(
        context,
        {
            "title": "Схема",
            "nodes": _BASIC_NODES,
            "edges": [{"from": "a", "to": "b"}],
            "filename": "../../evil/name.txt",
        },
    )
    payload = result.payload
    assert payload is not None
    # Path stripped, extension forced to .drawio.
    assert payload["filename"] == "name.drawio"
    assert "/" not in payload["filename"]
    assert "\\" not in payload["filename"]


# --- registration --------------------------------------------------------------


def test_create_drawio_is_registered_in_handlers_and_catalog() -> None:
    assert "create_drawio" in HANDLERS
    assert get_handler("create_drawio") is create_drawio
    assert any(skill.key == "create_drawio" for skill in load_skills())


async def test_create_drawio_is_exposed_in_chat_tool_specs(app, owner) -> None:
    context = await _conversation(app, owner)
    skills = _resolve_skills(context.conversation)
    assert any(skill.key == "create_drawio" for skill in skills)
    specs = _tool_specs(skills)
    assert any(spec.name == "create_drawio" for spec in specs)


# --- end-to-end: projectless chat saves an attachment --------------------------


async def test_create_drawio_projectless_saves_attachment(app, owner, client, tmp_path) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_drawio(
        context,
        {
            "title": "Пайплайн",
            "nodes": _BASIC_NODES,
            "edges": [{"from": "a", "to": "b", "label": "затем"}],
        },
    )
    payload = result.payload
    assert payload is not None
    assert payload["filename"] == "Пайплайн.drawio"
    assert payload["attachment_id"]
    assert payload["nodes"] == [
        {"id": "a", "label": "Получить данные"},
        {"id": "b", "label": "Обработать"},
        {"id": "c", "label": "Показать результат"},
    ]
    conv_id = str(context.conversation.id)

    response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{payload['attachment_id']}/download",
        headers=owner["headers"],
    )
    assert response.status_code == 200
    ET.fromstring(response.content.decode("utf-8"))  # still well-formed XML


async def test_create_drawio_attachment_is_conversation_scoped(
    app, owner, client, tmp_path
) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_drawio(context, {"title": "Схема", "nodes": _BASIC_NODES, "edges": []})
    payload = result.payload
    assert payload is not None

    other = await register_second_user(client)
    async with app.state.db.session_factory() as session:
        other_user = await session.get(User, uuid.UUID(other["user"]["id"]))
        assert other_user is not None
        foreign = Conversation(user_id=other_user.id, title="Foreign", model="test-model")
        session.add(foreign)
        await session.commit()
        await session.refresh(foreign)
        foreign_id = str(foreign.id)

    response = await client.get(
        f"/api/v1/conversations/{foreign_id}/attachments/{payload['attachment_id']}/download",
        headers=other["headers"],
    )
    assert response.status_code == 404


# --- end-to-end: project chat saves a project workspace file -------------------

from tests.test_projects import create_project, create_project_conversation  # noqa: E402


async def test_create_drawio_project_chat_saves_workspace_file(
    app, owner, client, tmp_path
) -> None:
    _scratch_dir(app, tmp_path)
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(
        client, owner["headers"], project["id"], preset_key="personal_assistant"
    )

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        row = await session.get(Conversation, uuid.UUID(conversation["id"]))
        assert row is not None
        context = SkillContext(
            session=session,
            user=user,
            conversation=row,
            settings=app.state.settings,
        )
        result = await create_drawio(
            context,
            {
                "title": "Архитектура",
                "nodes": _BASIC_NODES,
                "edges": [{"from": "a", "to": "b"}],
                "filename": "diagram.drawio",
            },
        )

    payload = result.payload
    assert payload is not None
    assert payload["filename"] == "diagram.drawio"

    # The file must appear in the project's workspace listing.
    files = await client.get(f"/api/v1/projects/{project['id']}/files", headers=owner["headers"])
    assert files.status_code == 200
    names = [f["name"] for f in files.json()["items"]]
    assert "diagram.drawio" in names

    # And it downloads with well-formed XML.
    project_file = next(f for f in files.json()["items"] if f["name"] == "diagram.drawio")
    download = await client.get(
        f"/api/v1/projects/{project['id']}/files/{project_file['id']}",
        headers=owner["headers"],
    )
    assert download.status_code == 200
    ET.fromstring(download.content.decode("utf-8"))


# --- end-to-end: tool_runs recorded via the stream API -------------------------


class _DrawioProvider:
    """Scripted provider that requests a single create_drawio tool call."""

    name = "drawio-scripted"

    def __init__(self, call) -> None:
        self._call = call

    async def stream(self, messages, model, tools=()):
        from app.services.ai.base import ProviderChunk

        if not any(item.role == "tool" for item in messages):
            yield ProviderChunk(tool_calls=(self._call,), model=model)
        else:
            yield ProviderChunk(text="Диаграмма создана.", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(self, messages, model, tools=()):
        raise AssertionError("complete is not used in the tool loop")


def _stream(client, headers, conv_id, content):
    return client.post(
        f"/api/v1/conversations/{conv_id}/messages/stream",
        json={"content": content},
        headers=headers,
    )


def _json_arguments(arguments: dict) -> str:
    import json

    return json.dumps(arguments)


async def _new_chat(client, headers) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_create_drawio_tool_run_recorded_via_stream(app, owner, client, tmp_path) -> None:
    from app.services.ai.base import ToolCall

    _scratch_dir(app, tmp_path)
    app.state.provider = _DrawioProvider(
        ToolCall(
            id="call-drawio",
            name="create_drawio",
            arguments=_json_arguments(
                {"title": "Пайплайн", "nodes": _BASIC_NODES, "edges": [{"from": "a", "to": "b"}]}
            ),
        )
    )
    conversation = await _new_chat(client, owner["headers"])

    response = await _stream(client, owner["headers"], conversation["id"], "draw a diagram")
    assert response.status_code == 200, response.text
    assert "error" not in response.text

    runs = await client.get(
        f"/api/v1/conversations/{conversation['id']}/tool-runs", headers=owner["headers"]
    )
    assert runs.status_code == 200
    items = runs.json()["items"]
    assert any(item["skill_key"] == "create_drawio" for item in items)
    run = next(item for item in items if item["skill_key"] == "create_drawio")
    assert run["status"] == "ok"
    assert "Создана схема" in run["result"]
