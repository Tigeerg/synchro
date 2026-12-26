"""Baseline user scenarios: dangerous actions require an explicit UI approval.

Covers BUG-046 (`confirm: true` from the model must not bypass the dialog) and
BUG-049 (lost/double confirmation must not execute twice).
"""

from __future__ import annotations

import httpx
import pytest

from tests.baseline.helpers import (
    ScriptedProvider,
    create_conversation,
    list_attachments,
    make_tool_call,
    stream_text,
    upload_attachment,
)

pytestmark = pytest.mark.baseline


async def test_delete_file_waits_for_confirmation_and_reject_keeps_it(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    conversation = await create_conversation(client, headers)
    conv_id = conversation["id"]
    await upload_attachment(client, headers, conv_id, "a.txt", b"important")
    provider = ScriptedProvider(
        [{"tool_calls": [make_tool_call("del-1", "delete_file", name="a.txt", confirm=True)]}]
    )
    app.state.provider = provider

    events = await stream_text(client, headers, conv_id, "Удали файл a.txt")
    tool_done = [data for name, data in events if name == "tool" and data.get("phase") == "done"]
    assert tool_done, events
    pending = tool_done[-1]
    assert pending["skill"] == "delete_file"
    assert pending["status"] == "pending"
    pending_id = pending["pending_tool_id"]
    # The model's own confirm=True did not run the deletion.
    assert any(item["name"] == "a.txt" for item in await list_attachments(client, headers, conv_id))

    rejected = await client.post(
        f"/api/v1/conversations/{conv_id}/pending-tools/{pending_id}/resolve",
        json={"approve": False},
        headers=headers,
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    assert any(item["name"] == "a.txt" for item in await list_attachments(client, headers, conv_id))


async def test_delete_file_approve_executes_once(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    conversation = await create_conversation(client, headers)
    conv_id = conversation["id"]
    uploaded = await upload_attachment(client, headers, conv_id, "b.txt", b"remove me")
    provider = ScriptedProvider(
        [{"tool_calls": [make_tool_call("del-2", "delete_file", name="b.txt")]}]
    )
    app.state.provider = provider

    events = await stream_text(client, headers, conv_id, "Удали файл b.txt")
    tool_done = [data for name, data in events if name == "tool" and data.get("phase") == "done"]
    pending_id = tool_done[-1]["pending_tool_id"]
    assert any(
        item["file_id"] == uploaded["file_id"]
        for item in await list_attachments(client, headers, conv_id)
    )

    first = await client.post(
        f"/api/v1/conversations/{conv_id}/pending-tools/{pending_id}/resolve",
        json={"approve": True},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "approved"
    assert all(
        item["file_id"] != uploaded["file_id"]
        for item in await list_attachments(client, headers, conv_id)
    )

    # A retry / double click returns the stored result, not a second execution.
    second = await client.post(
        f"/api/v1/conversations/{conv_id}/pending-tools/{pending_id}/resolve",
        json={"approve": True},
        headers=headers,
    )
    assert second.status_code == 200
    assert second.json()["status"] == "approved"
