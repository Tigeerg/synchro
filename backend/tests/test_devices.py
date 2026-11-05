from __future__ import annotations

import httpx


async def test_device_name_cannot_be_whitespace(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.post("/api/v1/devices", json={"name": "   "}, headers=owner["headers"])
    assert response.status_code == 422


async def test_device_key_lifecycle(client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/devices", json={"name": "Laptop"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    body = created.json()
    assert body["key"].startswith("sk_sync_")
    assert body["device"]["key_prefix"] == body["key"][:16]
    assert "key_hash" not in body["device"]

    listed = await client.get("/api/v1/devices", headers=owner["headers"])
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1
    assert listed.json()["items"][0]["name"] == "Laptop"

    deleted = await client.delete(
        f"/api/v1/devices/{body['device']['id']}", headers=owner["headers"]
    )
    assert deleted.status_code == 204

    after = await client.get("/api/v1/devices", headers=owner["headers"])
    assert after.json()["items"] == []


async def test_device_key_is_scoped_to_owner(client: httpx.AsyncClient, owner: dict) -> None:
    from tests.conftest import register_second_user

    created = await client.post("/api/v1/devices", json={"name": "Phone"}, headers=owner["headers"])
    other = await register_second_user(client)
    forbidden = await client.delete(
        f"/api/v1/devices/{created.json()['device']['id']}", headers=other["headers"]
    )
    assert forbidden.status_code == 404
