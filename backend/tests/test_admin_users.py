from __future__ import annotations

import sqlite3
import uuid
from decimal import Decimal
from pathlib import Path

import httpx
from alembic.config import Config
from pydantic import SecretStr

from alembic import command
from app.core.config import get_settings
from app.models.chat import Message, MessageRole
from tests.conftest import register_second_user
from tests.test_chat import create_conversation

BACKEND_DIR = Path(__file__).resolve().parents[1]
BASE = "/api/v1/admin/users"
PROVIDERS_BASE = "/api/v1/admin/platform-providers"
SECRETS_KEY = "platform-secrets-key-at-least-32-characters"
API_KEY = "plat-sk-super-secret-1234"


def _alembic_config(database_path: Path) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def enable_secrets(app, key: str = SECRETS_KEY) -> None:
    app.state.settings.secrets_key = SecretStr(key)


async def create_provider(client: httpx.AsyncClient, headers: dict, enabled: bool = True) -> dict:
    response = await client.post(
        PROVIDERS_BASE,
        json={
            "name": "AITunnel",
            "kind": "openai_compatible",
            "base_url": "https://api.aitunnel.test/v1",
            "api_key": API_KEY,
            "models": ["model-a"],
            "default_model": "model-a",
            "enabled": enabled,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def insert_message(app, conversation_id: str, user_id: str, **kwargs) -> None:
    async with app.state.db.session_factory() as session:
        defaults: dict = {
            "conversation_id": uuid.UUID(conversation_id),
            "sequence": 1,
            "role": MessageRole.user,
            "content": "x",
            "model": "test-model",
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_rub": Decimal("0"),
        }
        defaults.update(kwargs)
        session.add(Message(**defaults))
        await session.commit()


# --- migration -------------------------------------------------------------


def test_0046_user_platform_access_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "users_access.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    from alembic.script import ScriptDirectory

    try:
        config = _alembic_config(database_path)
        script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
        heads = script.get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "0045_platform_providers")

        # Build the environment the migration expects: a platform provider to
        # reference and a user row to qualify with access columns.
        with sqlite3.connect(database_path) as connection:
            provider_id = "1" * 32
            connection.execute(
                "INSERT INTO platform_providers "
                "(id, name, kind, base_url, api_key_encrypted, api_key_hint, models, "
                "default_model, prices, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (
                    provider_id,
                    "Platform",
                    "openai_compatible",
                    None,
                    "cipher",
                    "1234",
                    '["m1"]',
                    "m1",
                    "{}",
                    1,
                ),
            )
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, tier) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID := "a" * 32, "u@example.com", "h", "U", 1, 0, 0, "byok"),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            indexes = {row[1] for row in connection.execute("PRAGMA index_list(users)")}
            # Assign the provider so the FK is exercised, then read it back.
            connection.execute(
                "UPDATE users SET platform_provider_id = ?, tier = 'managed', "
                "trial_until = '2027-01-01 00:00:00' WHERE id = ?",
                (provider_id, USER_ID),
            )
            connection.commit()
            row = connection.execute(
                "SELECT tier, platform_provider_id, trial_until FROM users WHERE id = ?",
                (USER_ID,),
            ).fetchone()

        assert {"platform_provider_id", "trial_until"} <= columns
        assert "ix_users_platform_provider_id" in indexes
        assert row == ("managed", provider_id, "2027-01-01 00:00:00")

        command.downgrade(config, "0045_platform_providers")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            indexes = {row[1] for row in connection.execute("PRAGMA index_list(users)")}

        assert not ({"platform_provider_id", "trial_until"} & columns)
        assert "ix_users_platform_provider_id" not in indexes
    finally:
        get_settings.cache_clear()


# --- list ------------------------------------------------------------------


async def test_list_users_returns_access_fields(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    response = await client.get(BASE, headers=owner["headers"])
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 2

    by_email = {item["email"]: item for item in items}
    owner_item = by_email[owner["user"]["email"]]
    second_item = by_email[second["user"]["email"]]

    for item in (owner_item, second_item):
        assert item["tier"] == "byok"  # default tier
        assert item["platform_provider_id"] is None
        assert item["platform_provider_name"] is None
        assert item["trial_until"] is None
        assert item["used_tokens"] == 0
        assert item["used_cost_rub"] == 0.0
        assert item["last_activity"] is None
        assert "monthly_token_limit" in item
        assert "monthly_cost_limit" in item


async def test_list_users_reports_usage_and_activity(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await insert_message(
        app,
        conversation["id"],
        owner["user"]["id"],
        input_tokens=3,
        output_tokens=1,
        cost_rub=Decimal("2"),
    )
    response = await client.get(BASE, headers=owner["headers"])
    assert response.status_code == 200
    items = response.json()["items"]
    owner_item = next(item for item in items if item["email"] == owner["user"]["email"])
    assert owner_item["used_tokens"] == 4
    assert owner_item["used_cost_rub"] == 2.0
    assert owner_item["last_activity"] is not None


async def test_list_users_shows_assigned_provider_name(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    second = await register_second_user(client)
    provider = await create_provider(client, owner["headers"])
    assigned = await client.patch(
        f"{BASE}/{second['user']['id']}/access",
        json={"platform_provider_id": provider["id"], "tier": "managed"},
        headers=owner["headers"],
    )
    assert assigned.status_code == 200

    listed = await client.get(BASE, headers=owner["headers"])
    items = listed.json()["items"]
    second_item = next(item for item in items if item["email"] == second["user"]["email"])
    assert second_item["tier"] == "managed"
    assert second_item["platform_provider_id"] == provider["id"]
    assert second_item["platform_provider_name"] == "AITunnel"
    assert all("api_key" not in item for item in items)


# --- patch -----------------------------------------------------------------


async def test_patch_access_sets_fields(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    second = await register_second_user(client)
    provider = await create_provider(client, owner["headers"])
    target = second["user"]["id"]

    response = await client.patch(
        f"{BASE}/{target}/access",
        json={
            "tier": "trial",
            "platform_provider_id": provider["id"],
            "trial_until": "2027-06-01T00:00:00Z",
            "is_active": False,
        },
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["tier"] == "trial"
    assert body["platform_provider_id"] == provider["id"]
    assert body["platform_provider_name"] == "AITunnel"
    assert body["is_active"] is False
    assert body["trial_until"] is not None
    assert body["email"] == second["user"]["email"]

    # Persisted.
    async with app.state.db.session_factory() as session:
        from app.models.user import User

        row = await session.get(User, uuid.UUID(target))
        assert row is not None
        assert row.tier == "trial"
        assert row.platform_provider_id == uuid.UUID(provider["id"])
        assert row.is_active is False


async def test_patch_ignores_omitted_fields(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    target = second["user"]["id"]
    response = await client.patch(
        f"{BASE}/{target}/access",
        json={"tier": "managed"},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    body = response.json()
    assert body["tier"] == "managed"
    assert body["platform_provider_id"] is None
    # is_active was not sent and must stay as-is.
    assert body["is_active"] is True


async def test_patch_null_clears(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    second = await register_second_user(client)
    provider = await create_provider(client, owner["headers"])
    target = second["user"]["id"]

    await client.patch(
        f"{BASE}/{target}/access",
        json={
            "tier": "trial",
            "platform_provider_id": provider["id"],
            "trial_until": "2027-06-01T00:00:00Z",
            "is_active": False,
        },
        headers=owner["headers"],
    )
    cleared = await client.patch(
        f"{BASE}/{target}/access",
        json={
            "tier": "byok",
            "platform_provider_id": None,
            "trial_until": None,
            "is_active": True,
        },
        headers=owner["headers"],
    )
    assert cleared.status_code == 200
    body = cleared.json()
    assert body["tier"] == "byok"
    assert body["platform_provider_id"] is None
    assert body["platform_provider_name"] is None
    assert body["trial_until"] is None
    assert body["is_active"] is True


async def test_patch_invalid_tier_422(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    response = await client.patch(
        f"{BASE}/{second['user']['id']}/access",
        json={"tier": "enterprise"},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_patch_missing_provider_422(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    missing = "00000000-0000-0000-0000-000000000000"
    response = await client.patch(
        f"{BASE}/{second['user']['id']}/access",
        json={"platform_provider_id": missing},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_patch_disabled_provider_422(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    second = await register_second_user(client)
    disabled = await create_provider(client, owner["headers"], enabled=False)
    response = await client.patch(
        f"{BASE}/{second['user']['id']}/access",
        json={"platform_provider_id": disabled["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 422


# --- authz -----------------------------------------------------------------


async def test_list_and_patch_owner_only(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    assert (await client.get(BASE)).status_code == 401
    assert (await client.patch(f"{BASE}/{second['user']['id']}/access", json={})).status_code == 401

    h = second["headers"]
    assert (await client.get(BASE, headers=h)).status_code == 403
    assert (
        await client.patch(f"{BASE}/{second['user']['id']}/access", json={}, headers=h)
    ).status_code == 403


async def test_unknown_user_404(client: httpx.AsyncClient, owner: dict) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    response = await client.patch(f"{BASE}/{missing}/access", json={}, headers=owner["headers"])
    assert response.status_code == 404
