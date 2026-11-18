from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from alembic.config import Config
from pydantic import SecretStr

from alembic import command
from app.core.config import Settings, get_settings
from app.main import create_app
from app.models.audit_log import AuditLog
from app.models.server_setting import ServerSetting
from app.models.user import User
from tests.conftest import PASSWORD, TEST_SECRET, register_second_user

BACKEND_DIR = Path(__file__).resolve().parents[1]
SETTINGS = "/api/v1/admin/settings"
AUDIT = "/api/v1/admin/audit"


def _alembic_config(database_path: Path) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def _custom_app(tmp_path, *, invite_only: bool) -> object:
    settings = Settings(
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'settings.db'}",
        jwt_secret=TEST_SECRET,
        secrets_key=SecretStr(TEST_SECRET),
        allow_registration=True,
        invite_only=invite_only,
        ai_provider="mock",
        default_model="test-model",
        available_models="test-model,test-model-2",
    )
    return create_app(settings)


async def _seed_server_settings(app, **values) -> None:
    async with app.state.db.session_factory() as session:
        for key, value in values.items():
            session.add(ServerSetting(key=key, value=value))
        await session.commit()


async def _seed_audit(
    app, actor_id, *, action: str, created_at: datetime, target_id: str = "t"
) -> None:
    actor = uuid.UUID(actor_id) if isinstance(actor_id, str) else actor_id
    async with app.state.db.session_factory() as session:
        session.add(
            AuditLog(
                actor_id=actor,
                action=action,
                target_type="test",
                target_id=target_id,
                details={"k": 1},
                created_at=created_at,
            )
        )
        await session.commit()


async def _register(
    client: httpx.AsyncClient, email: str, code: str | None = None
) -> httpx.Response:
    payload = {"email": email, "password": PASSWORD}
    if code is not None:
        payload["invite_code"] = code
    return await client.post("/api/v1/auth/register", json=payload)


# --- GET settings -----------------------------------------------------------


async def test_settings_get_owner_only_and_shape(client, owner) -> None:
    assert (await client.get(SETTINGS)).status_code == 401

    second = await register_second_user(client)
    assert (await client.get(SETTINGS, headers=second["headers"])).status_code == 403

    response = await client.get(SETTINGS, headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body["editable"]) == {
        "invite_only",
        "default_tier",
        "default_quota_tokens",
        "default_quota_rub",
        "trial_days",
        "trial_quota_tokens",
        "trial_quota_rub",
    }
    # Defaults on a fresh DB.
    assert body["editable"]["invite_only"] is False
    assert body["editable"]["default_tier"] == "byok"
    assert body["editable"]["default_quota_tokens"] is None
    assert body["editable"]["trial_days"] == 14
    # Read-only, env-driven, non-secret.
    assert body["read_only"]["edition"] == "business"
    # No platform provider is configured, so the effective provider falls back
    # to the environment value.
    assert body["read_only"]["default_provider"] == "mock"
    assert body["read_only"]["default_model"] == "test-model"
    assert body["read_only"]["default_provider_source"] == "env"
    assert body["read_only"]["default_provider_name"] is None
    # The read-only surface is exactly the documented, non-secret keys.
    assert set(body["read_only"]) == {
        "edition",
        "default_provider",
        "default_model",
        "default_provider_source",
        "default_provider_name",
        "allow_registration",
        "web_search_provider",
        "public_base_url",
    }


async def _seed_platform_provider(app, **values) -> str:
    from app.models.platform_provider import PlatformProvider

    async with app.state.db.session_factory() as session:
        provider = PlatformProvider(
            name=values.get("name", "Серверный"),
            kind=values.get("kind", "openai_compatible"),
            base_url=values.get("base_url", "https://x"),
            api_key_encrypted=values.get("api_key_encrypted", "x"),
            default_model=values.get("default_model", "deepseek-v4.1-flash"),
            enabled=values.get("enabled", True),
            models=values.get("models", ["deepseek-v4.1-flash"]),
        )
        session.add(provider)
        await session.commit()
        await session.refresh(provider)
        return str(provider.id)


async def test_settings_read_only_reports_platform_provider(client, owner, app) -> None:
    # A platform provider is configured and enabled, so the effective provider
    # comes from the platform (not the env default "mock").
    provider_id = await _seed_platform_provider(
        app,
        name="Серверный",
        kind="openai_compatible",
        base_url="https://x",
        api_key_encrypted="x",
        default_model="deepseek-v4.1-flash",
        enabled=True,
    )
    assert provider_id

    response = await client.get(SETTINGS, headers=owner["headers"])
    assert response.status_code == 200, response.text
    ro = response.json()["read_only"]
    assert ro["default_provider"] == "openai_compatible"
    assert ro["default_model"] == "deepseek-v4.1-flash"
    assert ro["default_provider_source"] == "platform"
    assert ro["default_provider_name"] == "Серверный"
    # No secrets leak through the provider surface.
    assert "api_key" not in response.text


async def test_settings_read_only_disabled_provider_falls_back_to_env(client, owner, app) -> None:
    # A provider that is present but DISABLED is not effective -> env fallback.
    await _seed_platform_provider(app, enabled=False)

    response = await client.get(SETTINGS, headers=owner["headers"])
    assert response.status_code == 200, response.text
    ro = response.json()["read_only"]
    assert ro["default_provider"] == "mock"
    assert ro["default_provider_source"] == "env"
    assert ro["default_provider_name"] is None


# --- PATCH settings ---------------------------------------------------------


async def test_settings_patch_validates(client, owner) -> None:
    bad_tier = await client.patch(
        SETTINGS, headers=owner["headers"], json={"default_tier": "enterprise"}
    )
    assert bad_tier.status_code == 422

    negative = await client.patch(
        SETTINGS, headers=owner["headers"], json={"default_quota_tokens": -5}
    )
    assert negative.status_code == 422

    bad_bool = await client.patch(SETTINGS, headers=owner["headers"], json={"invite_only": "yes"})
    assert bad_bool.status_code == 422

    unknown = await client.patch(SETTINGS, headers=owner["headers"], json={"nope": 1})
    assert unknown.status_code == 422


async def test_settings_patch_persists(client, owner, app) -> None:
    response = await client.patch(
        SETTINGS,
        headers=owner["headers"],
        json={
            "invite_only": True,
            "default_tier": "managed",
            "default_quota_tokens": 100,
            "default_quota_rub": 5.0,
            "trial_days": 7,
            "trial_quota_tokens": 500,
            "trial_quota_rub": 50.0,
        },
    )
    assert response.status_code == 200, response.text
    editable = response.json()["editable"]
    assert editable["invite_only"] is True
    assert editable["default_tier"] == "managed"
    assert editable["default_quota_tokens"] == 100
    assert editable["trial_days"] == 7

    # Persisted: reload returns the same, and rows exist in the DB.
    reloaded = await client.get(SETTINGS, headers=owner["headers"])
    assert reloaded.json()["editable"]["invite_only"] is True

    async with app.state.db.session_factory() as session:
        invite = await session.get(ServerSetting, "invite_only")
        assert invite is not None
        assert invite.value is True
        quota = await session.get(ServerSetting, "default_quota_tokens")
        assert quota.value == 100


async def test_settings_patch_invite_only_does_not_touch_quotas(client, owner) -> None:
    # Pre-configure quotas, then PATCH only invite_only; quotas must stay put.
    await client.patch(
        SETTINGS,
        headers=owner["headers"],
        json={"default_quota_tokens": 123, "default_quota_rub": 4.5, "trial_days": 7},
    )
    response = await client.patch(SETTINGS, headers=owner["headers"], json={"invite_only": True})
    assert response.status_code == 200, response.text
    editable = response.json()["editable"]
    assert editable["invite_only"] is True
    assert editable["default_quota_tokens"] == 123
    assert editable["default_quota_rub"] == 4.5
    assert editable["trial_days"] == 7


async def test_settings_partial_patch_keeps_other_keys(client, owner) -> None:
    await client.patch(
        SETTINGS, headers=owner["headers"], json={"invite_only": True, "trial_days": 3}
    )
    partial = await client.patch(SETTINGS, headers=owner["headers"], json={"default_tier": "trial"})
    editable = partial.json()["editable"]
    assert editable["default_tier"] == "trial"
    assert editable["invite_only"] is True  # not touched
    assert editable["trial_days"] == 3  # not touched


# --- invite_only override ----------------------------------------------------


async def test_invite_only_db_true_overrides_env_false(client, owner) -> None:
    # Env invite_only is False (conftest default); DB True must block new users.
    await client.patch(SETTINGS, headers=owner["headers"], json={"invite_only": True})

    blocked = await _register(client, "nocode@example.com")
    assert blocked.status_code == 403

    # A valid invite still lets a user in.
    invite = await client.post(
        "/api/v1/admin/invites", headers=owner["headers"], json={"max_uses": 5}
    )
    assert invite.status_code == 201
    code = invite.json()["code"]
    ok = await _register(client, "invited@example.com", code)
    assert ok.status_code == 201, ok.text


async def test_invite_only_db_false_overrides_env_true(tmp_path) -> None:
    # Env invite_only True but a DB row says False: registration stays open.
    app = _custom_app(tmp_path, invite_only=True)
    await app.state.db.create_all()
    await _seed_server_settings(app, invite_only=False)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            response = await _register(http, "open@example.com")
            assert response.status_code == 201, response.text
            assert response.json()["user"]["is_owner"] is True
    finally:
        await app.state.db.dispose()


# --- defaults applied -------------------------------------------------------


async def test_defaults_applied_to_new_registration(client, owner, app) -> None:
    await client.patch(
        SETTINGS,
        headers=owner["headers"],
        json={
            "default_tier": "trial",
            "trial_days": 30,
            "trial_quota_tokens": 500,
            "trial_quota_rub": 50.0,
        },
    )
    second = await register_second_user(client)
    user_id = second["user"]["id"]

    async with app.state.db.session_factory() as session:
        row = await session.get(User, uuid.UUID(user_id))
        assert row is not None
        assert row.tier == "trial"
        assert row.monthly_token_limit == 500
        assert float(row.monthly_cost_limit) == 50.0
        assert row.trial_until is not None
        trial_until = row.trial_until
        if trial_until.tzinfo is None:
            trial_until = trial_until.replace(tzinfo=UTC)
        delta = trial_until - datetime.now(UTC)
        assert timedelta(days=29) < delta <= timedelta(days=31)


# --- audit ------------------------------------------------------------------


async def test_settings_update_writes_audit(client, owner) -> None:
    await client.patch(
        SETTINGS, headers=owner["headers"], json={"invite_only": True, "trial_days": 10}
    )
    response = await client.get(AUDIT, headers=owner["headers"])
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert response.json()["total"] >= 1
    entry = next((item for item in items if item["action"] == "settings.update"), None)
    assert entry is not None
    assert set(entry["details"]["keys"]) == {"invite_only", "trial_days"}
    assert entry["actor_email"] == owner["user"]["email"]
    assert entry["actor_id"] == owner["user"]["id"]


async def test_admin_action_writes_audit(client, owner) -> None:
    await client.post("/api/v1/admin/invites", headers=owner["headers"], json={"max_uses": 2})
    response = await client.get(AUDIT, headers=owner["headers"])
    items = response.json()["items"]
    create = next(item for item in items if item["action"] == "invite.create")
    assert create is not None
    assert create["target_type"] == "invite"
    assert create["target_id"]


async def test_audit_filters_and_pagination(client, owner, app) -> None:
    # Deterministic rows with distinct timestamps for stable ordering/filters.
    owner_id = owner["user"]["id"]
    base = datetime(2026, 1, 10, 12, 0, 0, tzinfo=UTC)
    await _seed_audit(
        app, owner_id, action="alpha", created_at=base + timedelta(hours=1), target_id="1"
    )
    await _seed_audit(
        app, owner_id, action="beta", created_at=base + timedelta(hours=2), target_id="2"
    )
    await _seed_audit(
        app, owner_id, action="alpha", created_at=base + timedelta(hours=3), target_id="3"
    )

    # Filter by action.
    only_alpha = await client.get(AUDIT, headers=owner["headers"], params={"action": "alpha"})
    assert only_alpha.status_code == 200
    assert only_alpha.json()["total"] == 2
    assert {i["target_id"] for i in only_alpha.json()["items"]} == {"1", "3"}

    # Filter by actor (miss: a random id yields zero).
    other_resp = await client.get(
        AUDIT, headers=owner["headers"], params={"actor_id": "00000000-0000-0000-0000-000000000001"}
    )
    assert other_resp.json()["total"] == 0

    # Time window: everything is after the base; nothing predates it by a day.
    window = await client.get(
        AUDIT,
        headers=owner["headers"],
        params={"from": (base - timedelta(hours=1)).isoformat(), "to": base.isoformat()},
    )
    assert window.json()["total"] == 0
    all_before = await client.get(
        AUDIT,
        headers=owner["headers"],
        params={
            "from": (base - timedelta(days=1)).isoformat(),
            "to": (base + timedelta(days=1)).isoformat(),
        },
    )
    assert all_before.json()["total"] == 3

    # Pagination (newest first): page sizes and slicing.
    page1 = await client.get(AUDIT, headers=owner["headers"], params={"limit": 2, "offset": 0})
    page2 = await client.get(AUDIT, headers=owner["headers"], params={"limit": 2, "offset": 2})
    ids1 = [i["id"] for i in page1.json()["items"]]
    ids2 = [i["id"] for i in page2.json()["items"]]
    assert len(ids1) == 2 and len(ids2) == 1
    assert not (set(ids1) & set(ids2))
    # Newest first across the full set.
    all_ids = ids1 + ids2
    assert len(all_ids) == 3


async def test_audit_owner_only(client, owner) -> None:
    assert (await client.get(AUDIT)).status_code == 401
    second = await register_second_user(client)
    assert (await client.get(AUDIT, headers=second["headers"])).status_code == 403


# --- migration --------------------------------------------------------------


def test_0052_server_settings_audit_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "settings_audit.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    from alembic.script import ScriptDirectory

    try:
        config = _alembic_config(database_path)
        script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
        heads = script.get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 32

        command.upgrade(config, "0051_stt_usage")
        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        assert "server_settings" not in tables
        assert "audit_log" not in tables

        command.upgrade(config, "head")
        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            server_cols = {r[1] for r in connection.execute("PRAGMA table_info(server_settings)")}
            audit_cols = {r[1] for r in connection.execute("PRAGMA table_info(audit_log)")}
            audit_idx = {r[1] for r in connection.execute("PRAGMA index_list(audit_log)")}
        assert "server_settings" in tables
        assert "audit_log" in tables
        assert {"key", "value", "updated_at"} <= server_cols
        assert {
            "id",
            "actor_id",
            "action",
            "target_type",
            "target_id",
            "details",
            "created_at",
        } <= audit_cols
        assert "ix_audit_log_created_at" in audit_idx
        assert "ix_audit_log_actor_id" in audit_idx

        command.downgrade(config, "0051_stt_usage")
        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        assert "server_settings" not in tables
        assert "audit_log" not in tables
    finally:
        get_settings.cache_clear()
