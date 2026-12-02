"""Source-code files must be extracted as text (BUG-041).

A repository uploaded to a project used to give `extract_status=unsupported`
for `.py`/`.ts`/... files, so `read_chat_file` returned an empty body and the
agent could not analyse code.
"""

from __future__ import annotations

import uuid

import httpx
import pytest

from app.skills.handlers import read_chat_file
from tests.test_projects import create_project


@pytest.fixture
async def ws(app, tmp_path) -> str:
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


async def _upload(
    client: httpx.AsyncClient, headers: dict, project_id: str, name: str, data: bytes
) -> dict:
    files = {"file": (name, data, "application/octet-stream")}
    response = await client.post(
        f"/api/v1/projects/{project_id}/files", files=files, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _text(client: httpx.AsyncClient, headers: dict, project_id: str, file_id: str) -> dict:
    response = await client.get(
        f"/api/v1/projects/{project_id}/files/{file_id}/text", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_python_file_is_extracted(client: httpx.AsyncClient, owner: dict, ws: str) -> None:
    project = await create_project(client, owner["headers"])
    source = b'def hello(name: str) -> str:\n    return f"hello, {name}"\n'
    row = await _upload(client, owner["headers"], project["id"], "app.py", source)

    body = await _text(client, owner["headers"], project["id"], row["id"])

    assert body["status"] == "ready", body
    assert "def hello(" in body["text"]
    assert 'return f"hello, {name}"' in body["text"]


async def test_typescript_and_config_files_are_extracted(
    client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    ts = b"export function add(a: number, b: number): number {\n  return a + b\n}\n"
    gitignore = b"node_modules/\n*.log\n"

    ts_row = await _upload(client, owner["headers"], project["id"], "math.ts", ts)
    ignore_row = await _upload(client, owner["headers"], project["id"], ".gitignore", gitignore)

    ts_text = await _text(client, owner["headers"], project["id"], ts_row["id"])
    ignore_text = await _text(client, owner["headers"], project["id"], ignore_row["id"])

    assert ts_text["status"] == "ready"
    assert "export function add" in ts_text["text"]
    assert ignore_text["status"] == "ready"
    assert "node_modules/" in ignore_text["text"]


async def test_large_source_is_truncated_to_the_limit(
    app, client: httpx.AsyncClient, owner: dict, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    limit = app.state.settings.extract_max_chars
    # ~4x the limit in characters, ASCII so 1 byte per char.
    source = ("x = 1\n" * (limit // 3)).encode() + b"# TAIL_MARKER\n"
    row = await _upload(client, owner["headers"], project["id"], "big.py", source)

    body = await _text(client, owner["headers"], project["id"], row["id"])

    assert body["status"] == "ready"
    assert len(body["text"]) == limit
    assert "TAIL_MARKER" not in body["text"]

    async with app.state.db.session_factory() as session:
        from app.models.workspace import WorkspaceFile

        stored = await session.get(WorkspaceFile, uuid.UUID(row["id"]))
        assert stored is not None
        assert (stored.extract_meta or {}).get("truncated") is True


async def test_read_chat_file_returns_source_code(
    app, owner, client: httpx.AsyncClient, ws: str
) -> None:
    from app.models.chat import Conversation
    from app.models.user import User
    from app.skills.handlers import SkillContext

    project = await create_project(client, owner["headers"])
    conversation = await client.post(
        "/api/v1/conversations",
        json={"title": "Code", "project_id": project["id"]},
        headers=owner["headers"],
    )
    assert conversation.status_code == 201, conversation.text
    await _upload(
        client,
        owner["headers"],
        project["id"],
        "service.py",
        b"class Service:\n    def run(self):\n        return 42\n",
    )

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        chat = await session.get(Conversation, uuid.UUID(conversation.json()["id"]))
        context = SkillContext(
            session=session,
            user=user,
            conversation=chat,
            settings=app.state.settings,
        )
        result = await read_chat_file(context, {"name": "service.py"})

    assert "class Service" in result.payload["content"]
    assert result.payload["extract_status"] == "ready"
