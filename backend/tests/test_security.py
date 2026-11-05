from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest

from app.core.config import DEFAULT_JWT_SECRET, Settings
from app.core.security import TokenError, decode_token
from tests.conftest import TEST_SECRET, register_second_user


async def test_concurrent_refresh_replay_is_atomic(client: httpx.AsyncClient, owner: dict) -> None:
    token = owner["tokens"]["refresh_token"]
    first, second = await asyncio.gather(
        client.post("/api/v1/auth/refresh", json={"refresh_token": token}),
        client.post("/api/v1/auth/refresh", json={"refresh_token": token}),
    )
    statuses = sorted([first.status_code, second.status_code])
    assert statuses == [200, 401], (first.text, second.text)

    winner = first if first.status_code == 200 else second
    winner_access = winner.json()["access_token"]
    rejected = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {winner_access}"}
    )
    assert rejected.status_code == 401


async def test_refresh_token_rotates_and_replay_revokes_sessions(
    client: httpx.AsyncClient, owner: dict
) -> None:
    old_refresh = owner["tokens"]["refresh_token"]
    first = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert first.status_code == 200
    rotated = first.json()
    assert rotated["refresh_token"] != old_refresh

    replay = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert replay.status_code == 401

    # Replay is treated as theft: all sessions are revoked.
    invalid = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {rotated['access_token']}"},
    )
    assert invalid.status_code == 401


async def test_refresh_token_cannot_be_used_as_access(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {owner['tokens']['refresh_token']}"},
    )
    assert response.status_code == 401


def _settings() -> Settings:
    return Settings(environment="test", jwt_secret=TEST_SECRET)


def test_expired_access_token_is_rejected() -> None:
    settings = _settings()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "type": "access",
            "rv": 0,
            "iat": now - timedelta(hours=2),
            "nbf": now - timedelta(hours=2),
            "exp": now - timedelta(hours=1),
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "jti": "expired",
        },
        settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    with pytest.raises(TokenError):
        decode_token(token, settings, "access")


def test_wrong_issuer_audience_and_signature_are_rejected() -> None:
    settings = _settings()
    base = {
        "sub": str(uuid.uuid4()),
        "type": "access",
        "rv": 0,
        "iat": datetime.now(UTC),
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "jti": "test",
    }

    wrong_issuer = jwt.encode(
        {**base, "iss": "other"}, settings.jwt_secret.get_secret_value(), algorithm="HS256"
    )
    with pytest.raises(TokenError):
        decode_token(wrong_issuer, settings, "access")

    wrong_audience = jwt.encode(
        {**base, "aud": "other"}, settings.jwt_secret.get_secret_value(), algorithm="HS256"
    )
    with pytest.raises(TokenError):
        decode_token(wrong_audience, settings, "access")

    forged = jwt.encode(base, "attacker-secret-at-least-32-characters", algorithm="HS256")
    with pytest.raises(TokenError):
        decode_token(forged, settings, "access")


@pytest.mark.parametrize(
    "secret",
    [
        "",
        "short",
        "replace-with-another-long-random-string",
        DEFAULT_JWT_SECRET,
    ],
)
def test_production_rejects_weak_jwt_secret(secret: str) -> None:
    settings = Settings(environment="production", jwt_secret=secret)
    with pytest.raises(RuntimeError, match="SYNCHRO_JWT_SECRET"):
        settings.validate_for_startup()


async def test_only_one_owner_can_exist(client: httpx.AsyncClient, owner: dict, app) -> None:
    await register_second_user(client)
    async with app.state.db.session_factory() as session:
        from sqlalchemy import func, select

        from app.models.user import User

        owners = await session.scalar(select(func.count(User.id)).where(User.is_owner.is_(True)))
        assert owners == 1


async def test_foreign_user_cannot_reach_owner_resources(
    client: httpx.AsyncClient, owner: dict
) -> None:
    conversation = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    conversation_id = conversation.json()["id"]
    await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/stream",
        json={"content": "private searchable needle"},
        headers=owner["headers"],
    )
    tag = await client.post("/api/v1/tags", json={"name": "private"}, headers=owner["headers"])
    tag_id = tag.json()["id"]

    other = await register_second_user(client)
    headers = other["headers"]
    checks = [
        client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers),
        client.post(
            f"/api/v1/conversations/{conversation_id}/messages/stream",
            json={"content": "intrusion"},
            headers=headers,
        ),
        client.put(f"/api/v1/conversations/{conversation_id}/tags/{tag_id}", headers=headers),
        client.delete(f"/api/v1/conversations/{conversation_id}/tags/{tag_id}", headers=headers),
        client.delete(f"/api/v1/conversations/{conversation_id}", headers=headers),
    ]
    for check in checks:
        response = await check
        assert response.status_code == 404, response.text

    search = await client.get("/api/v1/search", params={"q": "needle"}, headers=headers)
    assert search.json()["items"] == []

    usage = await client.get("/api/v1/usage/summary", headers=headers)
    assert usage.json()["messages"] == 0

    filtered = await client.get("/api/v1/conversations", params={"tag_id": tag_id}, headers=headers)
    assert filtered.json()["total"] == 0
