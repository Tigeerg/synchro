async def _register(client, email="user@example.com"):
    r = await client.post("/api/v1/auth/register", json={"email": email, "password": "password123"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_models_list(client):
    h = await _register(client)
    r = await client.get("/api/v1/models", headers=h)
    assert r.status_code == 200
    models = r.json()
    assert any(m["id"] == "deepseek-v4-pro" for m in models)


async def test_conversation_stream_and_persist(client):
    h = await _register(client)
    r = await client.post("/api/v1/conversations", json={}, headers=h)
    assert r.status_code == 201
    conv_id = r.json()["id"]

    r = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "Привет", "model": "deepseek-v4-pro"},
        headers=h,
    )
    assert r.status_code == 200
    assert "data: [DONE]" in r.text

    r = await client.get(f"/api/v1/conversations/{conv_id}", headers=h)
    assert r.status_code == 200
    roles = [m["role"] for m in r.json()["messages"]]
    assert roles == ["user", "assistant"]
    assert r.json()["title"] == "Привет"


async def test_conversation_ownership(client):
    h1 = await _register(client, "one@example.com")
    h2 = await _register(client, "two@example.com")
    r = await client.post("/api/v1/conversations", json={}, headers=h1)
    conv_id = r.json()["id"]
    # чужой пользователь не должен видеть чат
    r = await client.get(f"/api/v1/conversations/{conv_id}", headers=h2)
    assert r.status_code == 404
