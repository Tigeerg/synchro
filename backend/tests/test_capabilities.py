from __future__ import annotations

import uuid

from app.capabilities.registry import load_capabilities
from app.models.user import DeviceKey, User


def test_capability_catalog_loads() -> None:
    caps = load_capabilities()
    ids = {cap.id for cap in caps}
    assert {
        "chat",
        "files",
        "search.web",
        "speech.stt",
        "speech.tts",
        "code.compile",
        "mcp.run",
    } <= ids
    for cap in caps:
        assert cap.name and cap.executors
        assert set(cap.executors) <= {"server", "cloud", "device"}


async def test_capabilities_endpoint_reports_server_and_cloud(app, client, owner) -> None:
    response = await client.get("/api/v1/capabilities", headers=owner["headers"])
    assert response.status_code == 200
    items = {item["id"]: item for item in response.json()["items"]}

    assert items["chat"]["available"] is True
    assert "server" in items["chat"]["executors"]

    # search.web reflects the configured web-search provider.
    assert items["search.web"]["available"] == app.state.settings.web_search_ready

    # Device-only capability is unavailable without an online device.
    assert items["code.compile"]["available"] is False
    assert items["code.compile"]["hint"]


async def test_online_device_capability_becomes_available(app, client, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        device = DeviceKey(
            user_id=user.id,
            name="pc",
            key_prefix="sk_sync",
            key_hash=f"h-{uuid.uuid4().hex}",
            capabilities=["code.compile"],
        )
        session.add(device)
        await session.commit()
        await session.refresh(device)
        device_id = str(device.id)

    app.state.agent_connections[device_id] = {object()}
    try:
        response = await client.get("/api/v1/capabilities", headers=owner["headers"])
        items = {item["id"]: item for item in response.json()["items"]}
        assert items["code.compile"]["available"] is True
        assert "device" in items["code.compile"]["executors"]
    finally:
        app.state.agent_connections.pop(device_id, None)
