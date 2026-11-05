async def _register(client, email="keys@example.com"):
    r = await client.post("/api/v1/auth/register", json={"email": email, "password": "password123"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_api_keys_and_proxy(client):
    h = await _register(client)

    r = await client.post("/api/v1/api-keys", json={"name": "phone"}, headers=h)
    assert r.status_code == 201
    created = r.json()
    assert created["key"].startswith("sk-dev-")
    key = created["key"]
    key_id = created["id"]

    # прокси /v1/models с ключом устройства
    r = await client.get("/v1/models", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 200
    assert r.json()["object"] == "list"

    # прокси /v1/chat/completions (не-стрим)
    r = await client.post(
        "/v1/chat/completions",
        json={"model": "deepseek-v4-pro", "messages": [{"role": "user", "content": "hi"}]},
        headers={"Authorization": f"Bearer {key}"},
    )
    assert r.status_code == 200
    assert r.json()["choices"][0]["message"]["content"]

    # отзыв ключа
    r = await client.delete(f"/api/v1/api-keys/{key_id}", headers=h)
    assert r.status_code == 204

    # отозванный ключ не работает
    r = await client.get("/v1/models", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 401


async def test_proxy_requires_valid_key(client):
    r = await client.get("/v1/models", headers={"Authorization": "Bearer sk-dev-invalid"})
    assert r.status_code == 401
