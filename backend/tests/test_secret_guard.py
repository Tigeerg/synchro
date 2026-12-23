"""Secret guard: chat input must not store/send pasted passwords or keys."""

from __future__ import annotations

import json

from app.services.secret_guard import mask_secrets, scan_public, scan_secrets


def test_scan_detects_password_private_key_and_tokens() -> None:
    password_text = "ssh root@203.0.113.10 password=hunter2 port:2222"
    findings = scan_secrets(password_text)
    assert [(item.kind, item.value) for item in findings] == [("password", "hunter2")]
    public = scan_public(password_text)
    assert public[0]["hints"]["host"] == "203.0.113.10"
    assert public[0]["hints"]["username"] == "root"
    assert public[0]["hints"]["port"] == 2222
    assert "hunter2" not in json.dumps(public, ensure_ascii=False)

    key_text = (
        "-----BEGIN OPENSSH PRIVATE KEY-----\nSECRETKEYLINE\n-----END OPENSSH PRIVATE KEY-----"
    )
    assert any(item.kind == "private_key" for item in scan_secrets(key_text))
    assert any(
        item.kind in {"token", "api_key"} for item in scan_secrets("sk-abcdefghijklmnop1234567890")
    )
    assert scan_secrets("обычный текст без секретов") == []


def test_mask_secrets_replaces_values_only() -> None:
    masked, findings = mask_secrets("password: hunter2 and token=abcdef123456")
    assert len(findings) == 2
    assert "hunter2" not in masked
    assert "abcdef123456" not in masked
    assert "password: [секрет скрыт]" in masked


async def test_scan_endpoint_and_stream_masking(client, owner) -> None:
    response = await client.post(
        "/api/v1/secrets/scan",
        json={"content": "host 203.0.113.10 user root password=hunter2"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["findings"]
    assert "hunter2" not in response.text

    conversation = (
        await client.post("/api/v1/conversations", json={}, headers=owner["headers"])
    ).json()
    stream = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "помоги с сервером password=hunter2"},
        headers=owner["headers"],
    )
    assert stream.status_code == 200, stream.text
    assert "hunter2" not in stream.text
    messages = await client.get(
        f"/api/v1/conversations/{conversation['id']}/messages",
        headers=owner["headers"],
    )
    saved = messages.json()["items"][0]["content"]
    assert "hunter2" not in saved
    assert "[секрет скрыт]" in saved
