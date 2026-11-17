from __future__ import annotations

import io
import json
import uuid
import zipfile

import httpx
from pydantic import SecretStr

from app.models.chat import FlowNote
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from tests.conftest import register_second_user
from tests.test_projects import create_project, create_project_conversation

API_KEY = "sk-EXPORT-SECRET-123456"
SECRETS_KEY = "provider-secrets-key-at-least-32-characters"
FILE_BYTES = b"%PDF-1.4 fake export file for round-trip tests"


def enable_secrets(app) -> None:
    app.state.settings.secrets_key = SecretStr(SECRETS_KEY)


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


async def create_conversation(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    payload: dict = {"model": "test-model"}
    payload.update(overrides)
    response = await client.post("/api/v1/conversations", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def stream_turn(
    client: httpx.AsyncClient, headers: dict, conversation_id: str, content: str
) -> None:
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/stream",
        json={"content": content},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert parse_sse(response.text)[-1][0] == "done"


async def stream_branch_turn(
    client: httpx.AsyncClient, headers: dict, branch_id: str, content: str
) -> None:
    response = await client.post(
        f"/api/v1/branches/{branch_id}/messages/stream",
        json={"content": content},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert parse_sse(response.text)[-1][0] == "done"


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


async def upload_project_file(
    client: httpx.AsyncClient, headers: dict, project_id: str, data: bytes = FILE_BYTES
) -> dict:
    response = await client.post(
        f"/api/v1/projects/{project_id}/files",
        files={"file": ("report.pdf", data, "application/pdf")},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def attach_file(
    client: httpx.AsyncClient, headers: dict, conversation_id: str, file_id: str
) -> None:
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/attachments",
        json={"file_id": file_id},
        headers=headers,
    )
    assert response.status_code == 201, response.text


async def add_flow_note(app, user_id: str, conversation_id: str, content: str) -> None:
    async with app.state.db.session_factory() as session:
        session.add(
            FlowNote(
                user_id=uuid.UUID(user_id),
                conversation_id=uuid.UUID(conversation_id),
                content=content,
            )
        )
        await session.commit()


async def create_profile(client: httpx.AsyncClient, headers: dict, app) -> dict:
    enable_secrets(app)
    response = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "AITunnel",
            "kind": "openai_compatible",
            "base_url": "https://api.aitunnel.test/v1",
            "api_key": API_KEY,
            "models": ["model-a", "model-b"],
            "default_model": "model-a",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def export(client: httpx.AsyncClient, headers: dict) -> bytes:
    response = await client.get("/api/v1/export", headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"].startswith("attachment")
    assert ".synchro" in response.headers["content-disposition"]
    return response.content


def read_archive(content: bytes) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(content))


def decompressed_text(content: bytes) -> str:
    """Concatenate every decompressed entry so secret/name checks cover real data."""
    parts: list[str] = []
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        for name in archive.namelist():
            parts.append(name)
            parts.append(archive.read(name).decode("utf-8", errors="replace"))
    return "\n".join(parts)


def minimal_archive(*, format_version: int = 1, file_sha: str | None = None) -> bytes:
    """A structurally valid .synchro archive with one project and optionally a file."""
    buffer = io.BytesIO()
    file_id = "11111111-1111-1111-1111-111111111111"
    checksums: dict = {
        "metadata": {
            file_id: {
                "project_id": "22222222-2222-2222-2222-222222222222",
                "path": "a.txt",
                "name": "a.txt",
                "mime": "text/plain",
            }
        }
    }
    if file_sha is not None:
        checksums["files"] = {file_id: file_sha}
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json", json.dumps({"format_version": format_version, "counts": {}})
        )
        archive.writestr(
            "projects.json",
            json.dumps(
                [
                    {
                        "id": "22222222-2222-2222-2222-222222222222",
                        "name": "Imported proj",
                        "preset_key": "personal_assistant",
                        "default_agent_key": "personal_assistant",
                        "agent_keys": ["personal_assistant"],
                        "is_system": False,
                        "mode": "files",
                    }
                ]
            ),
        )
        archive.writestr("conversations.json", json.dumps([]))
        archive.writestr("messages.jsonl", "")
        archive.writestr("branches.json", json.dumps([]))
        archive.writestr("flow_notes.json", json.dumps([]))
        archive.writestr("provider_profiles.json", json.dumps([]))
        archive.writestr("attachments.json", json.dumps([]))
        if file_sha is not None:
            archive.writestr(f"files/{file_id}", b"hello world")
        archive.writestr("checksums.json", json.dumps(checksums))
    return buffer.getvalue()


async def test_export_zip_valid_and_contains_no_secrets(client, owner, app) -> None:
    await create_profile(client, owner["headers"], app)
    project = await create_project(client, owner["headers"], name="Export project")
    conversation = await create_project_conversation(
        client, owner["headers"], project["id"], model="test-model"
    )
    # Use a direct standard chat too so the archival covers both chat kinds.
    await stream_turn(client, owner["headers"], conversation["id"], "base question")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    parent_id = msgs[0]["id"]
    branch = (
        await client.post(
            f"/api/v1/conversations/{conversation['id']}/branches",
            json={"parent_message_id": parent_id},
            headers=owner["headers"],
        )
    ).json()
    await stream_branch_turn(client, owner["headers"], branch["id"], "branch follow-up")
    file_row = await upload_project_file(client, owner["headers"], project["id"])
    await attach_file(client, owner["headers"], conversation["id"], file_row["id"])
    await add_flow_note(app, owner["user"]["id"], conversation["id"], "user prefers dark mode")

    content = await export(client, owner["headers"])
    archive = read_archive(content)
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["format_version"] == 1
    assert manifest["counts"]["messages"] == 4  # 2 main + 2 branch

    projects = json.loads(archive.read("projects.json"))
    assert len(projects) == 1
    assert projects[0]["name"] == "Export project"

    profiles = json.loads(archive.read("provider_profiles.json"))
    assert len(profiles) == 1
    assert profiles[0]["name"] == "AITunnel"
    assert "api_key" not in json.dumps(profiles)
    assert "api_key_encrypted" not in json.dumps(profiles)

    lines = archive.read("messages.jsonl").decode().splitlines()
    assert len(lines) == 4
    branch_ids = {json.loads(line)["branch_id"] for line in lines if json.loads(line)["branch_id"]}
    assert len(branch_ids) == 1  # exactly the one branch

    branches = json.loads(archive.read("branches.json"))
    assert len(branches) == 1
    assert branches[0]["title"] == "Ветка"

    notes = json.loads(archive.read("flow_notes.json"))
    assert len(notes) == 1
    assert notes[0]["content"] == "user prefers dark mode"

    assert archive.read(f"files/{file_row['id']}") == FILE_BYTES

    # Keys must never leak into any archive byte or decompressed entry.
    assert API_KEY.encode() not in content
    assert b"api_key_encrypted" not in content
    assert "api_key" not in decompressed_text(content)
    assert "password" not in decompressed_text(content).lower()
    assert "refresh_token" not in decompressed_text(content)


async def test_export_hides_composed_or_base_prompts(client, owner) -> None:
    from app.catalog.loader import get_preset

    preset = get_preset("personal_assistant")
    assert preset is not None

    thematic = await create_conversation(
        client,
        owner["headers"],
        preset_key="personal_assistant",
        agent_key=preset.default_agent_keys[0],
    )
    project = await create_project(client, owner["headers"], preset_key="personal_assistant")
    await create_project_conversation(client, owner["headers"], project["id"])
    # A plain assistant chat keeps its own prompt.
    plain = await create_conversation(client, owner["headers"], system_prompt="MY PLAIN PROMPT")

    content = await export(client, owner["headers"])
    text = decompressed_text(content)
    # Base instructions must never appear anywhere in the archive.
    assert preset.instructions.strip() not in text
    # The user's own plain-chat prompt is exported.
    assert "MY PLAIN PROMPT" in text

    archive = read_archive(content)
    conversations = json.loads(archive.read("conversations.json"))
    by_id = {c["id"]: c for c in conversations}
    assert by_id[thematic["id"]].get("system_prompt") in (None, "")
    seen = [c for c in conversations if c["id"] == plain["id"]]
    assert seen and seen[0]["system_prompt"] == "MY PLAIN PROMPT"


async def test_export_is_scoped_to_the_user(client, owner, app) -> None:
    await create_project(client, owner["headers"], name="Owner only project")
    second = await register_second_user(client)
    # A non-owner without an own profile and without a platform provider can no
    # longer stream on the global provider, so give the foreign account its own
    # profile to exercise the export scoping with a real chat message. The mock
    # profile is created directly (the API schema rejects `mock`) so the stream
    # keeps working offline in tests.
    async with app.state.db.session_factory() as session:
        second_row = await session.get(User, uuid.UUID(second["user"]["id"]))
        assert second_row is not None
        profile_row = ProviderProfile(
            user_id=second_row.id,
            name="Own",
            kind="mock",
            base_url=None,
            api_key_encrypted=None,
            models=["test-model"],
            default_model="test-model",
            enabled=True,
        )
        session.add(profile_row)
        await session.commit()
        await session.refresh(profile_row)
        profile_id = str(profile_row.id)
    other_project = await create_project(client, second["headers"], name="Foreign secret project")
    other_conv = await create_project_conversation(
        client,
        second["headers"],
        other_project["id"],
        model="test-model",
        provider_profile_id=profile_id,
    )
    await stream_turn(client, second["headers"], other_conv["id"], "private foreign message")

    content = await export(client, owner["headers"])
    text = decompressed_text(content)
    assert "Foreign secret project" not in text
    assert "private foreign message" not in text
    assert "Owner only project" in text


async def test_round_trip_into_clean_account_restores_entities(client, owner, app) -> None:
    await create_profile(client, owner["headers"], app)
    project = await create_project(client, owner["headers"], name="Roundtrip project")
    conversation = await create_project_conversation(
        client, owner["headers"], project["id"], model="test-model"
    )
    await stream_turn(client, owner["headers"], conversation["id"], "base question")
    msgs = await main_messages(client, owner["headers"], conversation["id"])
    parent_id = msgs[0]["id"]
    branch = (
        await client.post(
            f"/api/v1/conversations/{conversation['id']}/branches",
            json={"parent_message_id": parent_id},
            headers=owner["headers"],
        )
    ).json()
    await stream_branch_turn(client, owner["headers"], branch["id"], "branch question")
    file_row = await upload_project_file(client, owner["headers"], project["id"])
    await attach_file(client, owner["headers"], conversation["id"], file_row["id"])
    await add_flow_note(app, owner["user"]["id"], conversation["id"], "likes lazy loading")

    content = await export(client, owner["headers"])

    second = await register_second_user(client)
    import_resp = await client.post(
        "/api/v1/import",
        files={"file": ("roundtrip.synchro", content, "application/zip")},
        headers=second["headers"],
    )
    assert import_resp.status_code == 200, import_resp.text
    report = import_resp.json()
    assert report["projects"] == 1
    assert report["conversations"] == 1
    assert report["messages"] == 4
    assert report["branches"] == 1
    assert report["flow_notes"] == 1
    assert report["files"] == 1
    assert report["provider_profiles"] == 1
    assert report["attachments"] == 1
    assert report["skipped"] == []

    # Project recreated without a provider binding.
    new_projects = await client.get("/api/v1/projects", headers=second["headers"])
    new_projects = new_projects.json()["items"]
    new_project = next(p for p in new_projects if p["name"] == "Roundtrip project")
    assert new_project["provider_profile_id"] is None

    # Conversations and main-thread messages restored.
    chats = (await client.get("/api/v1/conversations", headers=second["headers"])).json()["items"]
    new_chat = next(c for c in chats if c["project_id"] == new_project["id"])
    imported_msgs = await main_messages(client, second["headers"], new_chat["id"])
    assert [m["content"] for m in imported_msgs] == [m["content"] for m in msgs]
    assert imported_msgs[0]["role"] == "user"

    # Branches restored and their parent message remapped.
    new_branches = (
        await client.get(
            f"/api/v1/conversations/{new_chat['id']}/branches", headers=second["headers"]
        )
    ).json()["items"]
    assert len(new_branches) == 1
    new_branch = new_branches[0]
    assert new_branch["parent_message_id"] in {m["id"] for m in imported_msgs}
    branch_msgs = await branch_messages(client, second["headers"], new_branch["id"])
    assert [m["role"] for m in branch_msgs] == ["user", "assistant"]
    assert "branch question" in branch_msgs[0]["content"]

    # File restored to the project and downloadable with matching bytes.
    listed = (
        await client.get(f"/api/v1/projects/{new_project['id']}/files", headers=second["headers"])
    ).json()
    assert listed["total"] == 1
    new_file_id = listed["items"][0]["id"]
    download = await client.get(
        f"/api/v1/projects/{new_project['id']}/files/{new_file_id}", headers=second["headers"]
    )
    assert download.status_code == 200
    assert download.content == FILE_BYTES

    # Attachments restored.
    attachments = (
        await client.get(
            f"/api/v1/conversations/{new_chat['id']}/attachments", headers=second["headers"]
        )
    ).json()["items"]
    assert len(attachments) == 1
    assert attachments[0]["file_id"] == new_file_id

    # Flow note restored.
    async with app.state.db.session_factory() as session:
        from sqlalchemy import select

        from app.models.chat import FlowNote

        rows = await session.scalars(
            select(FlowNote).where(FlowNote.user_id == uuid.UUID(second["user"]["id"]))
        )
        notes = rows.all()
    assert len(notes) == 1
    assert notes[0].content == "likes lazy loading"

    # Provider profile imported disabled and without key; chats lost their provider.
    profiles = (await client.get("/api/v1/provider-profiles", headers=second["headers"])).json()[
        "items"
    ]
    assert len(profiles) == 1
    assert profiles[0]["enabled"] is False
    assert profiles[0]["has_key"] is False
    assert profiles[0]["name"] == "AITunnel"
    assert new_chat["provider_profile_id"] is None


async def test_import_rejects_broken_zip_and_wrong_version(client, owner) -> None:
    broken = await client.post(
        "/api/v1/import",
        files={"file": ("bad.synchro", b"this is not a zip", "application/zip")},
        headers=owner["headers"],
    )
    assert broken.status_code == 422

    wrong_version = await client.post(
        "/api/v1/import",
        files={"file": ("v2.synchro", minimal_archive(format_version=2), "application/zip")},
        headers=owner["headers"],
    )
    assert wrong_version.status_code == 422


async def test_import_over_size_limit_is_413(client, owner, app) -> None:
    app.state.settings.import_max_bytes = 5  # smaller than the archive
    response = await client.post(
        "/api/v1/import",
        files={"file": ("big.synchro", minimal_archive(file_sha="0" * 64), "application/zip")},
        headers=owner["headers"],
    )
    assert response.status_code == 413


async def test_import_skips_file_with_wrong_sha256(client, owner) -> None:
    wrong_sha = minimal_archive(file_sha="deadbeef" * 8)
    response = await client.post(
        "/api/v1/import",
        files={"file": ("tampered.synchro", wrong_sha, "application/zip")},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["files"] == 0
    assert any("sha256 mismatch" in message for message in report["skipped"])


async def test_import_creates_disabled_profile_without_project_link(client, owner) -> None:
    # An archive whose only provider profile has no api key fields.
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps({"format_version": 1, "counts": {}}))
        archive.writestr("projects.json", json.dumps([]))
        archive.writestr("conversations.json", json.dumps([]))
        archive.writestr("messages.jsonl", "")
        archive.writestr("branches.json", json.dumps([]))
        archive.writestr("flow_notes.json", json.dumps([]))
        archive.writestr(
            "provider_profiles.json",
            json.dumps(
                [
                    {
                        "id": "33333333-3333-3333-3333-333333333333",
                        "name": "Bare profile",
                        "kind": "openai_compatible",
                        "base_url": "https://x.test",
                        "models": ["m"],
                        "default_model": "m",
                        "prices": {},
                    }
                ]
            ),
        )
        archive.writestr("attachments.json", json.dumps([]))
        archive.writestr("checksums.json", json.dumps({"files": {}, "metadata": {}}))
    response = await client.post(
        "/api/v1/import",
        files={"file": ("bare.synchro", buffer.getvalue(), "application/zip")},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["provider_profiles"] == 1

    profiles = (await client.get("/api/v1/provider-profiles", headers=owner["headers"])).json()[
        "items"
    ]
    assert profiles[0]["name"] == "Bare profile"
    assert profiles[0]["enabled"] is False
    assert profiles[0]["has_key"] is False
