from __future__ import annotations

import httpx


async def test_patch_sets_and_me_returns_default_image_model(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.patch(
        "/api/v1/auth/profile",
        json={"default_image_model": "img-x"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["default_image_model"] == "img-x"

    me = await client.get("/api/v1/auth/me", headers=owner["headers"])
    assert me.status_code == 200
    assert me.json()["default_image_model"] == "img-x"


async def test_patch_strips_whitespace_default_image_model(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.patch(
        "/api/v1/auth/profile",
        json={"default_image_model": "  img-y  "},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["default_image_model"] == "img-y"


async def test_patch_clears_default_image_model_with_null_and_empty(
    client: httpx.AsyncClient, owner: dict
) -> None:
    set_response = await client.patch(
        "/api/v1/auth/profile",
        json={"default_image_model": "img-z"},
        headers=owner["headers"],
    )
    assert set_response.status_code == 200

    cleared_null = await client.patch(
        "/api/v1/auth/profile",
        json={"default_image_model": None},
        headers=owner["headers"],
    )
    assert cleared_null.status_code == 200
    assert cleared_null.json()["default_image_model"] is None

    set_again = await client.patch(
        "/api/v1/auth/profile",
        json={"default_image_model": "img-z"},
        headers=owner["headers"],
    )
    assert set_again.status_code == 200

    cleared_empty = await client.patch(
        "/api/v1/auth/profile",
        json={"default_image_model": ""},
        headers=owner["headers"],
    )
    assert cleared_empty.status_code == 200
    assert cleared_empty.json()["default_image_model"] is None

    me = await client.get("/api/v1/auth/me", headers=owner["headers"])
    assert me.json()["default_image_model"] is None


async def test_new_chat_inherits_user_default_image_model(
    client: httpx.AsyncClient, owner: dict
) -> None:
    await client.patch(
        "/api/v1/auth/profile",
        json={"default_image_model": "img-default"},
        headers=owner["headers"],
    )

    response = await client.post(
        "/api/v1/conversations",
        json={"model": "test-model"},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    assert response.json()["image_model"] == "img-default"


async def test_new_chat_without_default_has_null_image_model(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.post(
        "/api/v1/conversations",
        json={"model": "test-model"},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    assert response.json()["image_model"] is None


async def test_me_includes_default_image_model_field(
    client: httpx.AsyncClient, owner: dict
) -> None:
    me = await client.get("/api/v1/auth/me", headers=owner["headers"])
    assert me.status_code == 200
    assert me.json()["default_image_model"] is None


async def test_register_response_includes_default_image_model(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "imgreg@example.com", "password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["user"]["default_image_model"] is None
