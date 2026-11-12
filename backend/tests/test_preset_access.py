from __future__ import annotations

import httpx

from tests.conftest import register_second_user

BASE = "/api/v1/admin/users"
PRESETS = "/api/v1/presets"


async def _get(client: httpx.AsyncClient, path: str, headers: dict) -> httpx.Response:
    return await client.get(path, headers=headers)


# --- admin PUT/GET allow-list -------------------------------------------------


async def test_put_replaces_and_get_returns_allow_list(
    client: httpx.AsyncClient, owner: dict
) -> None:
    second = await register_second_user(client)
    path = f"{BASE}/{second['user']['id']}/preset-access"

    put = await client.put(
        path, json={"preset_keys": ["legal", "documents"]}, headers=owner["headers"]
    )
    assert put.status_code == 200, put.text
    body = put.json()
    assert body["user_id"] == second["user"]["id"]
    assert set(body["preset_keys"]) == {"legal", "documents"}

    get = await _get(client, path, owner["headers"])
    assert get.status_code == 200
    assert set(get.json()["preset_keys"]) == {"legal", "documents"}


async def test_put_returns_unrestricted_on_empty_list(
    client: httpx.AsyncClient, owner: dict
) -> None:
    second = await register_second_user(client)
    path = f"{BASE}/{second['user']['id']}/preset-access"

    await client.put(path, json={"preset_keys": ["legal"]}, headers=owner["headers"])
    cleared = await client.put(path, json={"preset_keys": []}, headers=owner["headers"])
    assert cleared.status_code == 200
    assert cleared.json()["preset_keys"] == []


async def test_put_dedupes_keys(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    path = f"{BASE}/{second['user']['id']}/preset-access"

    put = await client.put(
        path, json={"preset_keys": ["legal", "legal", "documents"]}, headers=owner["headers"]
    )
    assert put.status_code == 200
    assert set(put.json()["preset_keys"]) == {"legal", "documents"}


async def test_put_unknown_preset_key_422(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    path = f"{BASE}/{second['user']['id']}/preset-access"

    response = await client.put(
        path, json={"preset_keys": ["no_such_preset"]}, headers=owner["headers"]
    )
    assert response.status_code == 422


async def test_put_unknown_user_404(client: httpx.AsyncClient, owner: dict) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    path = f"{BASE}/{missing}/preset-access"

    response = await client.put(path, json={"preset_keys": ["legal"]}, headers=owner["headers"])
    assert response.status_code == 404


async def test_get_unknown_user_404(client: httpx.AsyncClient, owner: dict) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    path = f"{BASE}/{missing}/preset-access"

    response = await _get(client, path, owner["headers"])
    assert response.status_code == 404


async def test_endpoints_owner_only(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    path = f"{BASE}/{second['user']['id']}/preset-access"

    assert (await _get(client, path, second["headers"])).status_code == 403
    assert (
        await client.put(path, json={"preset_keys": ["legal"]}, headers=second["headers"])
    ).status_code == 403
    assert (await client.get(path)).status_code == 401
    assert (await client.put(path, json={"preset_keys": ["legal"]})).status_code == 401


# --- GET /presets filtering ----------------------------------------------------


async def test_presets_user_with_allow_list_sees_only_those(
    client: httpx.AsyncClient, owner: dict
) -> None:
    second = await register_second_user(client)
    path = f"{BASE}/{second['user']['id']}/preset-access"
    response = await client.put(
        path, json={"preset_keys": ["legal", "documents"]}, headers=owner["headers"]
    )
    assert response.status_code == 200

    presets = await client.get(PRESETS, headers=second["headers"])
    assert presets.status_code == 200
    keys = {item["key"] for item in presets.json()["items"]}
    assert keys == {"legal", "documents"}


async def test_presets_user_without_rows_sees_all(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    presets = await client.get(PRESETS, headers=second["headers"])
    assert presets.status_code == 200
    # 12 catalog presets, matching the full catalog for an unrestricted user.
    assert len(presets.json()["items"]) == 12


async def test_presets_owner_sees_all(client: httpx.AsyncClient, owner: dict) -> None:
    presets = await client.get(PRESETS, headers=owner["headers"])
    assert presets.status_code == 200
    assert len(presets.json()["items"]) == 12


async def test_presets_require_auth(client: httpx.AsyncClient) -> None:
    assert (await client.get(PRESETS)).status_code == 401
