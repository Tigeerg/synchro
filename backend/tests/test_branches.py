from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
from alembic.config import Config

from alembic import command
from app.core.config import get_settings
from app.services import agent_queue
from app.services.branches import build_branch_context, get_owned_branch
from app.services.conversations import get_owned_conversation
from tests.conftest import register_second_user

BACKEND_DIR = Path(__file__).resolve().parents[1]


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.strip().split("\n\n"):
        event_name = ""
        data = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                data += line.removeprefix("data:").strip()
        if event_name and data:
            events.append((event_name, json.loads(data)))
    return events


async def test_branch_run_status_and_cancel(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await create_conversation(client, owner["headers"])
    conversation_id = conversation["id"]
    await stream_turn(client, owner["headers"], conversation_id, "Привет")
    messages = await client.get(
        f"/api/v1/conversations/{conversation_id}/messages", headers=owner["headers"]
    )
    parent_id = messages.json()["items"][-1]["id"]
    created = await client.post(
        f"/api/v1/conversations/{conversation_id}/branches",
        json={"parent_message_id": parent_id},
        headers=owner["headers"],
    )
    assert created.status_code == 201
    branch_id = created.json()["id"]
    assert created.json()["run_status"] == "idle"

    # Streaming the branch flips it to running, then done.
    streamed = await client.post(
        f"/api/v1/branches/{branch_id}/messages/stream",
        json={"content": "вопрос в ветке"},
        headers=owner["headers"],
    )
    assert streamed.status_code == 200
    branches = await client.get(
        f"/api/v1/conversations/{conversation_id}/branches", headers=owner["headers"]
    )
    status = next(b["run_status"] for b in branches.json()["items"] if b["id"] == branch_id)
    assert status == "done"

    cancelled = await client.post(f"/api/v1/branches/{branch_id}/cancel", headers=owner["headers"])
    assert cancelled.status_code == 204


async def create_conversation(
    client: httpx.AsyncClient, headers: dict, *, model: str = "test-model"
) -> dict:
    response = await client.post("/api/v1/conversations", json={"model": model}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def stream_turn(
    client: httpx.AsyncClient, headers: dict, conversation_id: str, content: str
) -> list[tuple[str, dict]]:
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/stream",
        json={"content": content},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


async def stream_branch_turn(
    client: httpx.AsyncClient, headers: dict, branch_id: str, content: str
) -> list[tuple[str, dict]]:
    response = await client.post(
        f"/api/v1/branches/{branch_id}/messages/stream",
        json={"content": content},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


async def main_messages(
    client: httpx.AsyncClient, headers: dict, conversation_id: str
) -> list[dict]:
    response = await client.get(
        f"/api/v1/conversations/{conversation_id}/messages", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def branch_messages(client: httpx.AsyncClient, headers: dict, branch_id: str) -> list[dict]:
    response = await client.get(f"/api/v1/branches/{branch_id}/messages", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def test_branch_rejected_in_flow_chat(client: httpx.AsyncClient, owner: dict) -> None:
    flow = await client.get("/api/v1/flow", headers=owner["headers"])
    assert flow.status_code == 200, flow.text
    flow_id = flow.json()["id"]
    await stream_turn(client, owner["headers"], flow_id, "flow question")
    msgs = await main_messages(client, owner["headers"], flow_id)
    parent_id = msgs[0]["id"]

    created = await client.post(
        f"/api/v1/conversations/{flow_id}/branches",
        json={"parent_message_id": parent_id},
        headers=owner["headers"],
    )
    assert created.status_code == 409, created.text


async def test_create_list_delete_branch(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await stream_turn(client, owner["headers"], conversation["id"], "base question")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    parent_id = msgs[0]["id"]

    created = await client.post(
        f"/api/v1/conversations/{conversation['id']}/branches",
        json={"parent_message_id": parent_id},
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    branch = created.json()
    assert branch["conversation_id"] == conversation["id"]
    assert branch["parent_message_id"] == parent_id
    assert branch["title"] == "Ветка"
    assert branch["message_count"] == 0

    listed = await client.get(
        f"/api/v1/conversations/{conversation['id']}/branches", headers=owner["headers"]
    )
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1
    assert listed.json()["items"][0]["id"] == branch["id"]

    deleted = await client.delete(f"/api/v1/branches/{branch['id']}", headers=owner["headers"])
    assert deleted.status_code == 204

    listed_after = await client.get(
        f"/api/v1/conversations/{conversation['id']}/branches", headers=owner["headers"]
    )
    assert listed_after.json()["items"] == []


async def test_foreign_chat_message_branch_are_404(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await stream_turn(client, owner["headers"], conversation["id"], "first")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    parent_id = msgs[0]["id"]
    branch_resp = await client.post(
        f"/api/v1/conversations/{conversation['id']}/branches",
        json={"parent_message_id": parent_id},
        headers=owner["headers"],
    )
    branch_id = branch_resp.json()["id"]

    other = await register_second_user(client)
    headers = other["headers"]

    # Foreign chat: cannot even list its branches (404 conversation).
    assert (
        await client.get(f"/api/v1/conversations/{conversation['id']}/branches", headers=headers)
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/conversations/{conversation['id']}/branches",
            json={"parent_message_id": parent_id},
            headers=headers,
        )
    ).status_code == 404
    # Foreign branch: 404.
    assert (
        await client.get(f"/api/v1/branches/{branch_id}/messages", headers=headers)
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/branches/{branch_id}/merge",
            json={"content": "x"},
            headers=headers,
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/branches/{branch_id}", headers=headers)
    ).status_code == 404


async def test_create_branch_rejects_foreign_or_branch_parent(
    client: httpx.AsyncClient, owner: dict
) -> None:
    first = await create_conversation(client, owner["headers"])
    second = await create_conversation(client, owner["headers"])
    await stream_turn(client, owner["headers"], first["id"], "chat A")
    await stream_turn(client, owner["headers"], second["id"], "chat B")
    second_msgs = await main_messages(client, owner["headers"], second["id"])
    second_parent = second_msgs[0]["id"]

    # Parent from another chat: 404.
    resp = await client.post(
        f"/api/v1/conversations/{first['id']}/branches",
        json={"parent_message_id": second_parent},
        headers=owner["headers"],
    )
    assert resp.status_code == 404

    # Parent that is a branch message: 404.
    first_msgs = await main_messages(client, owner["headers"], first["id"])
    first_parent = first_msgs[0]["id"]
    branch_resp = await client.post(
        f"/api/v1/conversations/{first['id']}/branches",
        json={"parent_message_id": first_parent},
        headers=owner["headers"],
    )
    branch_id = branch_resp.json()["id"]
    await stream_branch_turn(client, owner["headers"], branch_id, "branch msg")
    branch_msgs = await branch_messages(client, owner["headers"], branch_id)
    branch_parent = branch_msgs[0]["id"]

    resp = await client.post(
        f"/api/v1/conversations/{first['id']}/branches",
        json={"parent_message_id": branch_parent},
        headers=owner["headers"],
    )
    assert resp.status_code == 404


async def test_branch_messages_not_counted_in_conversation_message_count(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await stream_turn(client, owner["headers"], conversation["id"], "base")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    # One turn = one user + one assistant message on the main thread.
    parent_id = msgs[0]["id"]

    refreshed = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert refreshed.json()["message_count"] == 2

    branch_resp = await client.post(
        f"/api/v1/conversations/{conversation['id']}/branches",
        json={"parent_message_id": parent_id},
        headers=owner["headers"],
    )
    branch_id = branch_resp.json()["id"]
    await stream_branch_turn(client, owner["headers"], branch_id, "branch turn")

    # The branch added 2 messages of its own, but the main thread count stays 2.
    refreshed_after = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert refreshed_after.json()["message_count"] == 2

    # The hub list reports the same main-thread count.
    listed = await client.get("/api/v1/conversations", headers=owner["headers"])
    card = next(item for item in listed.json()["items"] if item["id"] == conversation["id"])
    assert card["message_count"] == 2


async def test_branch_messages_are_kept_out_of_main_feed(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await stream_turn(client, owner["headers"], conversation["id"], "base")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    parent_id = msgs[0]["id"]
    branch_resp = await client.post(
        f"/api/v1/conversations/{conversation['id']}/branches",
        json={"parent_message_id": parent_id},
        headers=owner["headers"],
    )
    branch_id = branch_resp.json()["id"]

    events = await stream_branch_turn(client, owner["headers"], branch_id, "branch question")
    assert events[0][0] == "meta"
    assert events[0][1].get("branch_id") == branch_id
    assert events[-1][0] == "done"
    assert events[-1][1].get("branch_id") == branch_id

    # Main feed must still hold exactly the two original main-thread messages.
    main_after = await main_messages(client, owner["headers"], conversation["id"])
    assert [item["content"] for item in main_after] == [item["content"] for item in msgs]
    assert len(main_after) == 2

    # Branch feed holds its own user + assistant turn.
    branch_after = await branch_messages(client, owner["headers"], branch_id)
    assert [item["role"] for item in branch_after] == ["user", "assistant"]
    assert all(item.get("branch_id") is None for item in main_after)


async def test_merge_adds_to_main_feed_and_leaves_branch_untouched(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await stream_turn(client, owner["headers"], conversation["id"], "base")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    parent_id = msgs[0]["id"]
    branch_resp = await client.post(
        f"/api/v1/conversations/{conversation['id']}/branches",
        json={"parent_message_id": parent_id},
        headers=owner["headers"],
    )
    branch_id = branch_resp.json()["id"]
    await stream_branch_turn(client, owner["headers"], branch_id, "branch turn")
    branch_before = await branch_messages(client, owner["headers"], branch_id)

    merged = await client.post(
        f"/api/v1/branches/{branch_id}/merge",
        json={"content": "перенесённый вывод"},
        headers=owner["headers"],
    )
    assert merged.status_code == 200, merged.text
    message = merged.json()
    assert message["role"] == "user"
    assert message["content"] == "перенесённый вывод"

    main_after = await main_messages(client, owner["headers"], conversation["id"])
    assert [item["role"] for item in main_after] == ["user", "assistant", "user"]
    assert main_after[-1]["content"] == "перенесённый вывод"
    assert main_after[-1]["sequence"] == 3

    branch_after = await branch_messages(client, owner["headers"], branch_id)
    assert [item["content"] for item in branch_after] == [item["content"] for item in branch_before]


async def test_delete_branch_removes_messages_keeps_main(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await stream_turn(client, owner["headers"], conversation["id"], "base")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    parent_id = msgs[0]["id"]
    branch_resp = await client.post(
        f"/api/v1/conversations/{conversation['id']}/branches",
        json={"parent_message_id": parent_id},
        headers=owner["headers"],
    )
    branch_id = branch_resp.json()["id"]
    await stream_branch_turn(client, owner["headers"], branch_id, "branch turn")

    deleted = await client.delete(f"/api/v1/branches/{branch_id}", headers=owner["headers"])
    assert deleted.status_code == 204
    # The branch (and its messages) are gone.
    assert (
        await client.get(f"/api/v1/branches/{branch_id}/messages", headers=owner["headers"])
    ).status_code == 404
    # The main thread is intact.
    main_after = await main_messages(client, owner["headers"], conversation["id"])
    assert [item["content"] for item in main_after] == [item["content"] for item in msgs]


async def test_branch_stream_context_includes_parent(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await stream_turn(client, owner["headers"], conversation["id"], "original question")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    parent_id = msgs[0]["id"]
    branch_resp = await client.post(
        f"/api/v1/conversations/{conversation['id']}/branches",
        json={"parent_message_id": parent_id},
        headers=owner["headers"],
    )
    branch_id = branch_resp.json()["id"]
    # By 0.35.0 every chat always has the always-on chat-management tools, so the
    # mock replies with a get_chat_settings tool turn rather than the plain text.
    await stream_branch_turn(client, owner["headers"], branch_id, "branch follow-up")

    settings = app.state.settings
    import uuid as _uuid

    from app.models.user import User

    async with app.state.db.session_factory() as session:
        user = await session.get(User, _uuid.UUID(owner["user"]["id"]))
        conversation_obj = await get_owned_conversation(
            session, user, _uuid.UUID(conversation["id"])
        )
        branch = await get_owned_branch(session, user, _uuid.UUID(branch_id))
        context = await build_branch_context(session, conversation_obj, settings, branch)

    contents = [item.content for item in context]
    role_contents = [(item.role, item.content) for item in context]
    # Main history up to and including the parent is present.
    assert ("user", "original question") in role_contents
    # Branch messages are present.
    assert ("user", "branch follow-up") in role_contents
    assistant_contents = [content for role, content in role_contents if role == "assistant"]
    # The only assistant turn is the branch's own reply; the main-thread
    # assistant reply that follows the parent must NOT leak into the branch.
    assert len(assistant_contents) == 1
    assert "инструмент get_chat_settings выполнен" in assistant_contents[0]
    # Branch messages come last (most recent wins the budget): the branch's own
    # assistant reply is the final context entry.
    assert contents[-1].startswith("Демо-режим: инструмент get_chat_settings выполнен")


# --- migration ------------------------------------------------------------


def _migration_config(database_path: Path) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def test_0017_branches_upgrade_head_on_clean_sqlite(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "branches.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    user_id = "a" * 32
    conversation_id = "c" * 32
    message_id = "m" * 32
    try:
        config = _migration_config(database_path)
        command.upgrade(config, "0016_attachments_project_mode")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, "branch@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary_through_sequence, pinned, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, user_id, "Chat", "test-model", 0, 0, 0),
            )
            connection.execute(
                "INSERT INTO messages "
                "(id, conversation_id, sequence, role, content, input_tokens, "
                "output_tokens, cost_rub, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    message_id,
                    conversation_id,
                    1,
                    "user",
                    "hi",
                    0,
                    0,
                    0,
                    "2026-11-07 00:00:00",
                ),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            message_columns = {row[1] for row in connection.execute("PRAGMA table_info(messages)")}
            message_indexes = {row[1] for row in connection.execute("PRAGMA index_list(messages)")}
            branch_indexes = {
                row[1] for row in connection.execute("PRAGMA index_list(conversation_branches)")
            }

            branch_id = "b" * 32
            connection.execute(
                "INSERT INTO conversation_branches "
                "(id, conversation_id, parent_message_id, user_id, title) "
                "VALUES (?, ?, ?, ?, ?)",
                (branch_id, conversation_id, message_id, user_id, "Ветка"),
            )
            connection.execute(
                "INSERT INTO messages "
                "(id, conversation_id, sequence, role, content, branch_id, "
                "input_tokens, output_tokens, cost_rub, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "n" * 32,
                    conversation_id,
                    1,
                    "user",
                    "branch msg",
                    branch_id,
                    0,
                    0,
                    0,
                    "2026-11-07 00:00:00",
                ),
            )
            connection.commit()

            # Deleting the branch cascades to its messages.
            connection.execute("DELETE FROM conversation_branches WHERE id = ?", (branch_id,))
            connection.commit()
            branch_rows = connection.execute(
                "SELECT COUNT(*) FROM messages WHERE branch_id = ?", (branch_id,)
            ).fetchone()[0]

        assert "conversation_branches" in tables
        assert "branch_id" in message_columns
        assert "ix_messages_branch_id" in message_indexes
        assert "ix_conversation_branches_conversation" in branch_indexes
        assert branch_rows == 0
    finally:
        get_settings.cache_clear()


async def test_branch_turn_runs_durably_and_marks_status(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True
    conversation = await create_conversation(client, owner["headers"])
    await stream_turn(client, owner["headers"], conversation["id"], "base question")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    parent_id = msgs[0]["id"]
    created = await client.post(
        f"/api/v1/conversations/{conversation['id']}/branches",
        json={"parent_message_id": parent_id},
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    branch_id = created.json()["id"]

    accepted = await client.post(
        f"/api/v1/branches/{branch_id}/turns",
        json={"content": "durable branch question"},
        headers=owner["headers"],
    )
    assert accepted.status_code == 202, accepted.text

    assert (
        await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider) is True
    )

    branches = await client.get(
        f"/api/v1/conversations/{conversation['id']}/branches", headers=owner["headers"]
    )
    status = next(b["run_status"] for b in branches.json()["items"] if b["id"] == branch_id)
    assert status == "done"
    items = await branch_messages(client, owner["headers"], branch_id)
    assert any(item["role"] == "assistant" for item in items)


async def test_branch_turn_idempotency_key_is_branch_scoped(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True
    conversation = await create_conversation(client, owner["headers"])
    await stream_turn(client, owner["headers"], conversation["id"], "base")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    parent_id = msgs[0]["id"]

    async def _branch() -> str:
        created = await client.post(
            f"/api/v1/conversations/{conversation['id']}/branches",
            json={"parent_message_id": parent_id},
            headers=owner["headers"],
        )
        assert created.status_code == 201, created.text
        return created.json()["id"]

    first_branch = await _branch()
    second_branch = await _branch()

    headers = dict(owner["headers"])
    headers["Idempotency-Key"] = "branch-shared"
    first = await client.post(
        f"/api/v1/branches/{first_branch}/turns",
        json={"content": "hi"},
        headers=headers,
    )
    assert first.status_code == 202, first.text
    # The same key in a different branch of the same chat is a conflict, not a reuse.
    second = await client.post(
        f"/api/v1/branches/{second_branch}/turns",
        json={"content": "hi"},
        headers=headers,
    )
    assert second.status_code == 409, second.text
