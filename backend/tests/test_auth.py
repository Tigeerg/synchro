async def test_register_login_me(client):
    r = await client.post(
        "/api/v1/auth/register", json={"email": "a@example.com", "password": "password123"}
    )
    assert r.status_code == 201
    tokens = r.json()
    assert tokens["access_token"] and tokens["refresh_token"]

    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    r = await client.get("/api/v1/users/me", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["email"] == "a@example.com"
    assert body["role"] == "admin"  # первый пользователь — админ


async def test_duplicate_register_conflict(client):
    await client.post(
        "/api/v1/auth/register", json={"email": "dup@example.com", "password": "password123"}
    )
    r = await client.post(
        "/api/v1/auth/register", json={"email": "dup@example.com", "password": "password123"}
    )
    assert r.status_code == 409


async def test_login_wrong_password(client):
    await client.post(
        "/api/v1/auth/register", json={"email": "b@example.com", "password": "password123"}
    )
    r = await client.post(
        "/api/v1/auth/login", json={"email": "b@example.com", "password": "wrongpassword"}
    )
    assert r.status_code == 401


async def test_me_without_token(client):
    r = await client.get("/api/v1/users/me")
    assert r.status_code == 401


async def test_refresh_flow(client):
    r = await client.post(
        "/api/v1/auth/register", json={"email": "c@example.com", "password": "password123"}
    )
    refresh_token = r.json()["refresh_token"]
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert r.status_code == 200
    assert r.json()["access_token"]
