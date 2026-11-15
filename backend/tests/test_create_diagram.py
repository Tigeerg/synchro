from __future__ import annotations

import uuid
from xml.dom import minidom

import pytest

from app.models.chat import Conversation
from app.models.user import User
from app.skills.handlers import (
    SkillContext,
    SkillError,
    _diagram_svg_filename,
    create_diagram,
    get_handler,
)
from app.skills.registry import load_skills, skills_for_agent

# Validation failures happen before any DB access, so a bare context is enough
# to exercise them (like doc_generate). Success paths mock the storage helper.
_CONTEXT = SkillContext(session=None, user=None, conversation=None)

_BASIC_NODES = [
    {"id": "a", "label": "Получить данные"},
    {"id": "b", "label": "Обработать"},
    {"id": "c", "label": "Показать результат"},
]


class _FakeAttachment:
    def __init__(self) -> None:
        self.id = uuid.uuid4()


@pytest.fixture
def fake_store(monkeypatch) -> dict:
    """Replace the storage helper with one that captures its inputs."""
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


def _parse_svg(data: bytes):
    return minidom.parseString(data.decode("utf-8"))


async def test_create_diagram_stores_svg_attachment_with_counts(
    fake_store: dict,
) -> None:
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
    assert result.payload["filename"].endswith(".svg")
    assert result.payload["attachment_id"]
    assert result.payload["filename"] == fake_store["filename"]

    # The SVG is stored as a real image/svg+xml attachment, not echoed in payload.
    assert fake_store["mime"] == "image/svg+xml"
    assert "svg" not in result.payload

    data = fake_store["data"]
    parsed = _parse_svg(data)
    root = parsed.documentElement
    assert root.tagName == "svg"
    assert root.getAttribute("viewBox")
    # Explicit intrinsic width/height (not "100%") so <img>/export have real
    # dimensions; CSS fits it in the viewer.
    assert root.getAttribute("width").isdigit()
    assert root.getAttribute("height").isdigit()
    for node in _BASIC_NODES:
        assert node["label"] in data.decode("utf-8")


async def test_horizontal_layout_differs_from_vertical(fake_store: dict) -> None:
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


async def test_create_diagram_escapes_xml(fake_store: dict) -> None:
    result = await create_diagram(
        _CONTEXT,
        {
            "title": "Тест <one>",
            "nodes": [{"id": "a", "label": "A & B <x>"}],
            "edges": [],
        },
    )
    assert result.payload is not None
    svg = fake_store["data"].decode("utf-8")
    # Still parses, and the raw special chars are escaped.
    _parse_svg(fake_store["data"])
    assert "A &amp; B &lt;x&gt;" in svg
    assert "Тест &lt;one&gt;" in svg


def test_create_diagram_is_registered_everywhere() -> None:
    from app.skills.handlers import HANDLERS

    assert "create_diagram" in HANDLERS
    assert get_handler("create_diagram") is create_diagram
    assert any(skill.key == "create_diagram" for skill in load_skills())
    assert any(skill.key == "create_diagram" for skill in skills_for_agent("documentalist"))


# --- filename sanitisation ------------------------------------------------------


def test_diagram_svg_filename_is_safe_and_forced_svg() -> None:
    assert _diagram_svg_filename("Простая схема") == "Простая схема.svg"
    # Path traversal is stripped (only the last segment survives).
    assert _diagram_svg_filename("../../evil/схема") == "схема.svg"
    assert "/" not in _diagram_svg_filename("a/b\\c")
    assert "\\" not in _diagram_svg_filename("a/b\\c")
    # Control characters and dots/empty names fall back.
    assert _diagram_svg_filename("..") == "схема.svg"
    assert _diagram_svg_filename("") == "схема.svg"
    # Existing extension is replaced/kept as a single stem with .svg.
    assert _diagram_svg_filename("схема.xlsx") == "схема.svg"


# --- schema limits ---------------------------------------------------------------


def _make_big_nodes(count: int, label: str | None = None) -> list[dict[str, str]]:
    """Build `count` nodes with (optionally) long identical labels."""
    if label is None:
        label = "Лабораторная работа по анализу данных и машинному обучению №42"
    return [{"id": f"n{i}", "label": label} for i in range(count)]


async def test_create_diagram_large_diagram_stores_attachment(fake_store: dict) -> None:
    # A large diagram no longer hits a transport cap (the SVG lives in the
    # attachment, not the tool payload), so it succeeds and stores the file.
    result = await create_diagram(
        _CONTEXT,
        {
            "title": "Очень длинное название схемы про обработку документов и вызовы",
            "nodes": _make_big_nodes(15),
            "edges": [],
        },
    )
    assert result.payload is not None
    assert result.payload["attachment_id"]
    data = fake_store["data"].decode("utf-8")
    assert data.endswith("</svg>")  # complete, not truncated


async def test_too_many_nodes_rejected() -> None:
    with pytest.raises(SkillError, match="at most 20"):
        await create_diagram(
            _CONTEXT,
            {"title": "Схема", "nodes": _make_big_nodes(21, label="Блок")},
        )


async def test_too_many_edges_rejected() -> None:
    nodes = _make_big_nodes(20, label="Блок")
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


async def test_edge_label_is_escaped_and_quotes_in_label_escaped(fake_store: dict) -> None:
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
    svg = fake_store["data"].decode("utf-8")
    _parse_svg(fake_store["data"])  # must still be well-formed
    assert "A &quot;quoted&quot;" in svg
    assert "then &lt;&quot;x&quot;&gt; &amp;" in svg


# --- end-to-end: attachment created, downloadable, mime correct -----------------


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


async def test_create_diagram_creates_downloadable_svg_attachment(
    app, owner: dict, client, tmp_path
) -> None:
    from app.models.attachment import ConversationAttachment
    from app.models.workspace import WorkspaceFile

    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_diagram(
        context,
        {
            "title": "Пайплайн",
            "nodes": _BASIC_NODES,
            "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}],
        },
    )
    payload = result.payload
    assert payload is not None
    assert payload["filename"].endswith(".svg")
    assert payload["attachment_id"]
    conv_id = str(context.conversation.id)

    response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{payload['attachment_id']}/download",
        headers=owner["headers"],
    )
    assert response.status_code == 200
    # The bytes are a complete, well-formed SVG with every block label.
    body = response.content.decode("utf-8")
    assert body.startswith('<svg xmlns="http://www.w3.org/2000/svg"')
    assert body.endswith("</svg>")
    minidom.parseString(body)
    for node in _BASIC_NODES:
        assert node["label"] in body

    # Stored with the image/svg+xml mime so the frontend renders it as an image.
    async with app.state.db.session_factory() as session:
        attachment = await session.get(ConversationAttachment, uuid.UUID(payload["attachment_id"]))
        assert attachment is not None
        file_row = await session.get(WorkspaceFile, attachment.file_id)
        assert file_row is not None
        assert file_row.mime == "image/svg+xml"
        assert file_row.name == f"{payload['filename']}"
        assert file_row.name.endswith(".svg")


async def test_create_diagram_attachment_is_conversation_scoped(
    app, owner: dict, client, tmp_path
) -> None:
    from tests.conftest import register_second_user

    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner)
    result = await create_diagram(
        context,
        {"title": "Схема", "nodes": [{"id": "a", "label": "A"}], "edges": []},
    )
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
