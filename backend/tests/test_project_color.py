from __future__ import annotations

import httpx
import pytest

from tests.conftest import register_second_user


async def create_project(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    payload: dict = {"name": "Colored project", "preset_key": "personal_assistant"}
    payload.update(overrides)
    response = await client.post("/api/v1/projects", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_create_project_with_color(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(client, owner["headers"], color="#22c55e")
    assert project["color"] == "#22c55e"


async def test_create_project_color_defaults_to_null(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"])
    assert project["color"] is None


async def test_create_project_empty_color_normalizes_to_null(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"], color="   ")
    assert project["color"] is None


@pytest.mark.parametrize(("bad",), [("red",), ("#12",), ("#gggggg",), ("123456",), ("#12345g",)])
async def test_create_project_invalid_color_is_422(
    client: httpx.AsyncClient, owner: dict, bad: str
) -> None:
    response = await client.post(
        "/api/v1/projects",
        json={"name": "X", "preset_key": "personal_assistant", "color": bad},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_list_and_detail_expose_color(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(client, owner["headers"], color="#aabbcc")

    detail = await client.get(f"/api/v1/projects/{project['id']}", headers=owner["headers"])
    assert detail.status_code == 200
    assert detail.json()["color"] == "#aabbcc"
    # The detail response carries the same shape as the list items for this field.
    assert detail.json()["color"] == project["color"]

    listed = await client.get("/api/v1/projects", headers=owner["headers"])
    assert listed.status_code == 200
    assert listed.json()["items"][0]["color"] == "#aabbcc"


async def test_update_sets_and_clears_color(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(client, owner["headers"])
    assert project["color"] is None

    set_color = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"color": "#000000"},
        headers=owner["headers"],
    )
    assert set_color.status_code == 200
    assert set_color.json()["color"] == "#000000"

    cleared = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"color": ""},
        headers=owner["headers"],
    )
    assert cleared.status_code == 200
    assert cleared.json()["color"] is None

    explicit_null = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"color": "#ffffff", "name": "Renamed"},
        headers=owner["headers"],
    )
    assert explicit_null.status_code == 200
    assert explicit_null.json()["color"] == "#ffffff"


async def test_update_invalid_color_is_422(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(client, owner["headers"])
    response = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"color": "not-a-color"},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_foreign_project_is_not_visible(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(client, owner["headers"], color="#112233")
    other = await register_second_user(client)

    assert (
        await client.get(f"/api/v1/projects/{project['id']}", headers=other["headers"])
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/projects/{project['id']}",
            json={"color": "#ffffff"},
            headers=other["headers"],
        )
    ).status_code == 404
    other_list = await client.get("/api/v1/projects", headers=other["headers"])
    assert other_list.json()["items"] == []
