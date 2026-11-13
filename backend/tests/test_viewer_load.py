"""Viewer-load optimisation tests (plan docs/design/viewer-load-plan.md).

Covers P0.1 (no re-anonymisation on the request path), P0.2 (ETag/304) and
P1.3 (paginated ``/text``).
"""

from __future__ import annotations

import httpx
import pytest

from app.services import workspace_extract
from tests.test_attachments import (
    _attachment_context,
    _set_extract,
    attach,
    upload,
)
from tests.test_projects import create_project, create_project_conversation

READY = "Текст документа без персональных данных для проверки."


@pytest.fixture
async def ws(app, tmp_path) -> str:
    """Point workspace storage at a throwaway dir for this test."""
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


async def _ready_attachment(client, owner, ws):
    project = await create_project(client, owner["headers"])
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    file_row = await upload(client, owner["headers"], project["id"])
    created = await attach(client, owner["headers"], conversation["id"], file_row["id"])
    return conversation, created.json()["id"], file_row["id"]


def _text_url(conversation_id: str, attachment_id: str) -> str:
    return f"/api/v1/conversations/{conversation_id}/attachments/{attachment_id}/text"


async def test_text_does_not_reanonymize(
    client: httpx.AsyncClient, owner: dict, ws: str, app, monkeypatch
) -> None:
    conversation, attachment_id, file_id = await _ready_attachment(client, owner, ws)
    await _set_extract(app, file_id, "ready", READY)

    calls = {"n": 0}
    real = workspace_extract.anonymize

    def spy(text: str, policy: str):
        calls["n"] += 1
        return real(text, policy)

    monkeypatch.setattr(workspace_extract, "anonymize", spy)
    response = await client.get(
        _text_url(conversation["id"], attachment_id), headers=owner["headers"]
    )
    assert response.status_code == 200, response.text
    assert response.json()["text"] == READY
    assert calls["n"] == 0


async def test_context_does_not_reanonymize(
    client: httpx.AsyncClient, owner: dict, ws: str, app, monkeypatch
) -> None:
    conversation, _attachment_id, file_id = await _ready_attachment(client, owner, ws)
    await _set_extract(app, file_id, "ready", READY)

    calls = {"n": 0}
    real = workspace_extract.anonymize

    def spy(text: str, policy: str):
        calls["n"] += 1
        return real(text, policy)

    monkeypatch.setattr(workspace_extract, "anonymize", spy)
    context = await _attachment_context(app, conversation["id"])
    assert READY in context
    assert calls["n"] == 0


async def test_text_supports_etag_304(client: httpx.AsyncClient, owner: dict, ws: str, app) -> None:
    conversation, attachment_id, file_id = await _ready_attachment(client, owner, ws)
    await _set_extract(app, file_id, "ready", READY)
    url = _text_url(conversation["id"], attachment_id)

    first = await client.get(url, headers=owner["headers"])
    assert first.status_code == 200
    assert first.headers["cache-control"].startswith("private")
    etag = first.headers["etag"]
    assert etag.startswith('W/"')

    again = await client.get(url, headers={**owner["headers"], "if-none-match": etag})
    assert again.status_code == 304
    assert again.headers["etag"] == etag


async def test_text_pagination(client: httpx.AsyncClient, owner: dict, ws: str, app) -> None:
    conversation, attachment_id, file_id = await _ready_attachment(client, owner, ws)
    await _set_extract(app, file_id, "ready", "abcdefghij")
    url = _text_url(conversation["id"], attachment_id)

    page = await client.get(f"{url}?offset=0&limit=4", headers=owner["headers"])
    body = page.json()
    assert body["text"] == "abcd"
    assert body["meta"]["text_total"] == 10
    assert body["meta"]["has_more"] is True

    tail = await client.get(f"{url}?offset=8&limit=4", headers=owner["headers"])
    tail_body = tail.json()
    assert tail_body["text"] == "ij"
    assert tail_body["meta"]["has_more"] is False
