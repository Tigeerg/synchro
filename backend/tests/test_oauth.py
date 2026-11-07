from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
from sqlalchemy import func, select

from app.core.config import Settings
from app.main import create_app
from app.models.user import User
from tests.conftest import PASSWORD, TEST_SECRET

FRONTEND = "https://app.synchro.test"
PUBLIC_BASE = "https://synchro.test"


def _make_settings(db_path: str, **extra) -> Settings:
    defaults = {
        "environment": "test",
        "database_url": f"sqlite+aiosqlite:///{db_path}",
        "jwt_secret": TEST_SECRET,
        "allow_registration": True,
        "ai_provider": "mock",
        "default_model": "test-model",
        "available_models": "test-model",
        "public_base_url": PUBLIC_BASE,
        "frontend_base_url": FRONTEND,
        "oauth_yandex_client_id": "yid",
        "oauth_yandex_client_secret": "ysecret",
        "oauth_mailru_client_id": "mid",
        "oauth_mailru_client_secret": "msecret",
        "oauth_google_client_id": "gid",
        "oauth_google_client_secret": "gsecret",
    }
    defaults.update(extra)
    return Settings(**defaults)


def _make_transport(userinfo: dict, *, fail: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "token" in path:
            if fail:
                return httpx.Response(500, json={"error": "oops"})
            return httpx.Response(200, json={"access_token": "provider-access-token"})
        if "userinfo" in path or path.endswith("/info"):
            if fail:
                return httpx.Response(500, json={"error": "oops"})
            return httpx.Response(200, json=userinfo)
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


@asynccontextmanager
async def _oauth_env(
    tmp_path, userinfo: dict, *, fail: bool = False, **settings_extra
) -> AsyncIterator[tuple[httpx.AsyncClient, object]]:
    application = create_app(_make_settings(f"{tmp_path}/oauth.db", **settings_extra))
    application.state.oauth_transport = _make_transport(userinfo, fail=fail)
    await application.state.db.create_all()
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http, application
    await application.state.db.dispose()


def _parse_location(location: str) -> tuple[str, dict, dict]:
    split = urlsplit(location)
    origin_path = f"{split.scheme}://{split.netloc}{split.path}"
    return origin_path, parse_qs(split.query), parse_qs(split.fragment) if split.fragment else {}


async def _register(client: httpx.AsyncClient, email: str = "owner@example.com") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "display_name": "Owner"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "user": body["user"],
        "tokens": body["tokens"],
        "headers": {"Authorization": f"Bearer {body['tokens']['access_token']}"},
    }


def _state_from_url(url: str) -> str:
    return parse_qs(urlsplit(url).query)["state"][0]


def _make_state(
    settings: Settings,
    *,
    provider: str = "yandex",
    mode: str = "login",
    user_id: uuid.UUID | None = None,
    exp_offset: timedelta = timedelta(minutes=10),
    secret: str | None = None,
) -> str:
    payload = {
        "type": "oauth_state",
        "provider": provider,
        "mode": mode,
        "user_id": str(user_id) if user_id else None,
        "nonce": "nonce-value",
        "cv": "cv-value",
        "exp": datetime.now(UTC) + exp_offset,
    }
    return jwt.encode(payload, secret or settings.jwt_secret.get_secret_value(), algorithm="HS256")


async def _link_yandex(client: httpx.AsyncClient, settings: Settings, user_id: uuid.UUID) -> None:
    state = _make_state(settings, provider="yandex", mode="link", user_id=user_id)
    response = await client.get(
        "/api/v1/auth/oauth/yandex/callback", params={"code": "code", "state": state}
    )
    assert response.status_code == 302, response.text
    assert response.headers["location"] == f"{FRONTEND}/settings#oauth=linked"


async def test_providers_list_disabled_by_default(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/auth/oauth/providers")
    assert response.status_code == 200
    body = response.json()
    assert {item["provider"] for item in body["items"]} == {"yandex", "mailru", "google"}
    assert all(item["enabled"] is False for item in body["items"])


async def test_providers_list_reflects_configuration(tmp_path) -> None:
    userinfo = {"id": "1", "default_email": "a@example.com", "real_name": "A"}
    async with _oauth_env(tmp_path, userinfo, oauth_google_client_secret=None) as (http, _):
        owners = {
            p["provider"]: p["enabled"]
            for p in (await http.get("/api/v1/auth/oauth/providers")).json()["items"]
        }
        assert owners["yandex"] is True
        assert owners["mailru"] is True
        assert owners["google"] is False


async def test_start_login_returns_authorize_url(tmp_path) -> None:
    userinfo = {"id": "1", "default_email": "a@example.com", "real_name": "A"}
    async with _oauth_env(tmp_path, userinfo) as (http, _):
        response = await http.get("/api/v1/auth/oauth/yandex/start?mode=login")
        assert response.status_code == 200, response.text
        parsed = urlsplit(response.json()["url"])
        assert parsed.scheme == "https"
        assert parsed.netloc == "oauth.yandex.ru"
        query = parse_qs(parsed.query)
        assert query["client_id"] == ["yid"]
        assert query["response_type"] == ["code"]
        assert query["code_challenge_method"] == ["S256"]
        assert query["redirect_uri"] == [f"{PUBLIC_BASE}/api/v1/auth/oauth/yandex/callback"]
        assert query["scope"] == ["login:email login:info"]
        assert query["state"]
        assert query["code_challenge"]


async def test_start_link_requires_authentication(tmp_path) -> None:
    async with _oauth_env(tmp_path, {"id": "1"}) as (http, _):
        response = await http.get("/api/v1/auth/oauth/yandex/start?mode=link")
        assert response.status_code == 401


async def test_start_link_with_token_succeeds(tmp_path) -> None:
    async with _oauth_env(tmp_path, {"id": "1"}) as (http, _):
        owner = await _register(http)
        response = await http.get(
            "/api/v1/auth/oauth/yandex/start?mode=link", headers=owner["headers"]
        )
        assert response.status_code == 200, response.text
        assert "state" in parse_qs(urlsplit(response.json()["url"]).query)


async def test_start_disabled_provider_returns_404(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/auth/oauth/yandex/start?mode=login")
    assert response.status_code == 404


async def test_callback_login_by_existing_link(tmp_path) -> None:
    userinfo = {"id": "1", "default_email": "a@example.com", "real_name": "A"}
    async with _oauth_env(tmp_path, userinfo) as (http, app):
        owner = await _register(http)
        await _link_yandex(http, app.state.settings, uuid.UUID(owner["user"]["id"]))
        start = await http.get("/api/v1/auth/oauth/yandex/start?mode=login")
        state = _state_from_url(start.json()["url"])
        callback = await http.get(
            "/api/v1/auth/oauth/yandex/callback",
            params={"code": "code", "state": state},
        )
        assert callback.status_code == 302
        path, _, fragment = _parse_location(callback.headers["location"])
        assert path == f"{FRONTEND}/login"
        assert fragment["oauth"] == ["ok"]
        me = await http.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {fragment['access'][0]}"},
        )
        assert me.status_code == 200
        assert me.json()["email"] == "owner@example.com"


async def test_callback_login_without_link_does_not_create_user(tmp_path) -> None:
    userinfo = {"id": "unlinked", "email": "fresh@example.com"}
    async with _oauth_env(tmp_path, userinfo) as (http, app):
        start = await http.get("/api/v1/auth/oauth/yandex/start?mode=login")
        state = _state_from_url(start.json()["url"])
        callback = await http.get(
            "/api/v1/auth/oauth/yandex/callback", params={"code": "c", "state": state}
        )
        assert callback.status_code == 302
        path, _, fragment = _parse_location(callback.headers["location"])
        assert path == f"{FRONTEND}/login"
        assert fragment["oauth"] == ["not_linked"]
        async with app.state.db.session_factory() as session:
            count = await session.scalar(select(func.count(User.id)))
        assert count == 0


async def test_callback_rejects_expired_state(tmp_path) -> None:
    async with _oauth_env(tmp_path, {"id": "1"}) as (http, app):
        state = _make_state(app.state.settings, exp_offset=timedelta(minutes=-1))
        callback = await http.get(
            "/api/v1/auth/oauth/yandex/callback", params={"code": "c", "state": state}
        )
        path, _, fragment = _parse_location(callback.headers["location"])
        assert path == f"{FRONTEND}/login"
        assert fragment["oauth"] == ["error"]
        assert fragment["reason"] == ["invalid_state"]


async def test_callback_rejects_tampered_state(tmp_path) -> None:
    async with _oauth_env(tmp_path, {"id": "1"}) as (http, app):
        state = _make_state(app.state.settings, secret="a-different-secret-value-32-bytes!!")
        callback = await http.get(
            "/api/v1/auth/oauth/yandex/callback", params={"code": "c", "state": state}
        )
        _, _, fragment = _parse_location(callback.headers["location"])
        assert fragment["oauth"] == ["error"]
        assert fragment["reason"] == ["invalid_state"]


async def test_callback_rejects_state_for_wrong_provider(tmp_path) -> None:
    async with _oauth_env(tmp_path, {"id": "1"}) as (http, app):
        state = _make_state(app.state.settings, provider="google")
        callback = await http.get(
            "/api/v1/auth/oauth/yandex/callback", params={"code": "c", "state": state}
        )
        _, _, fragment = _parse_location(callback.headers["location"])
        assert fragment["reason"] == ["invalid_state"]


async def test_link_flow_adds_to_links(tmp_path) -> None:
    userinfo = {"sub": "g-id", "email": "a@example.com", "name": "A"}
    async with _oauth_env(tmp_path, userinfo) as (http, _):
        owner = await _register(http)
        start = await http.get(
            "/api/v1/auth/oauth/google/start?mode=link", headers=owner["headers"]
        )
        state = _state_from_url(start.json()["url"])
        callback = await http.get(
            "/api/v1/auth/oauth/google/callback", params={"code": "c", "state": state}
        )
        assert callback.status_code == 302
        assert callback.headers["location"] == f"{FRONTEND}/settings#oauth=linked"
        links = await http.get("/api/v1/auth/oauth/links", headers=owner["headers"])
        items = links.json()["items"]
        assert len(items) == 1
        assert items[0]["provider"] == "google"
        assert items[0]["email"] == "a@example.com"


async def test_link_conflict_when_provider_user_bound_elsewhere(tmp_path) -> None:
    userinfo = {"id": "shared-id", "default_email": "a@example.com", "real_name": "A"}
    async with _oauth_env(tmp_path, userinfo) as (http, app):
        first = await _register(http, "first@example.com")
        await _link_yandex(http, app.state.settings, uuid.UUID(first["user"]["id"]))
        second = await _register(http, "second@example.com")
        start = await http.get(
            "/api/v1/auth/oauth/yandex/start?mode=link", headers=second["headers"]
        )
        state = _state_from_url(start.json()["url"])
        callback = await http.get(
            "/api/v1/auth/oauth/yandex/callback", params={"code": "c", "state": state}
        )
        path, _, fragment = _parse_location(callback.headers["location"])
        assert path == f"{FRONTEND}/settings"
        assert fragment["oauth"] == ["error"]
        assert fragment["reason"] == ["conflict"]
        links = await http.get("/api/v1/auth/oauth/links", headers=second["headers"])
        assert links.json()["items"] == []


async def test_unlink_removes_link(tmp_path) -> None:
    userinfo = {"id": "1", "default_email": "a@example.com", "real_name": "A"}
    async with _oauth_env(tmp_path, userinfo) as (http, app):
        owner = await _register(http)
        await _link_yandex(http, app.state.settings, uuid.UUID(owner["user"]["id"]))
        deleted = await http.delete("/api/v1/auth/oauth/yandex", headers=owner["headers"])
        assert deleted.status_code == 204
        links = await http.get("/api/v1/auth/oauth/links", headers=owner["headers"])
        assert links.json()["items"] == []


async def test_token_exchange_error_redirects(tmp_path) -> None:
    userinfo = {"id": "1"}
    async with _oauth_env(tmp_path, userinfo, fail=True) as (http, _):
        start = await http.get("/api/v1/auth/oauth/yandex/start?mode=login")
        state = _state_from_url(start.json()["url"])
        callback = await http.get(
            "/api/v1/auth/oauth/yandex/callback", params={"code": "c", "state": state}
        )
        _, _, fragment = _parse_location(callback.headers["location"])
        assert fragment["oauth"] == ["error"]
        assert fragment["reason"] == ["provider_error"]


async def test_mailru_login_normalizes_profile(tmp_path) -> None:
    userinfo = {"id": "m-id", "email": "m@example.com", "nickname": "Mail"}
    async with _oauth_env(tmp_path, userinfo) as (http, app):
        owner = await _register(http)
        state = _make_state(
            app.state.settings,
            provider="mailru",
            mode="link",
            user_id=uuid.UUID(owner["user"]["id"]),
        )
        callback = await http.get(
            "/api/v1/auth/oauth/mailru/callback", params={"code": "c", "state": state}
        )
        assert callback.headers["location"] == f"{FRONTEND}/settings#oauth=linked"
        links = await http.get("/api/v1/auth/oauth/links", headers=owner["headers"])
        item = links.json()["items"][0]
        assert item["provider"] == "mailru"
        assert item["display_name"] == "Mail"


async def test_secret_never_leaks_in_start_response(tmp_path) -> None:
    userinfo = {"id": "1"}
    async with _oauth_env(tmp_path, userinfo) as (http, _):
        response = await http.get("/api/v1/auth/oauth/yandex/start?mode=login")
        assert "ysecret" not in response.json()["url"]


async def test_links_require_authentication(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/auth/oauth/links")
    assert response.status_code == 401


def test_create_app_sets_oauth_transport_none(tmp_path) -> None:
    app = create_app(_make_settings(f"{tmp_path}/attr.db"))
    assert app.state.oauth_transport is None


async def test_callback_works_without_manual_transport(tmp_path, monkeypatch) -> None:
    calls = {"exchange": 0, "userinfo": 0}

    async def fake_exchange(spec, settings, **kwargs) -> str:
        calls["exchange"] += 1
        return "provider-access-token"

    async def fake_userinfo(spec, access_token, transport) -> dict:
        calls["userinfo"] += 1
        assert access_token == "provider-access-token"
        return {"id": "1", "default_email": "a@example.com", "real_name": "A"}

    monkeypatch.setattr("app.services.oauth._exchange_code", fake_exchange)
    monkeypatch.setattr("app.services.oauth._fetch_userinfo", fake_userinfo)

    userinfo = {"id": "1"}
    async with _oauth_env(tmp_path, userinfo) as (http, app):
        # _oauth_env normally sets a MockTransport; force the production value.
        app.state.oauth_transport = None
        assert app.state.oauth_transport is None
        owner = await _register(http)
        start = await http.get(
            "/api/v1/auth/oauth/yandex/start?mode=link", headers=owner["headers"]
        )
        state = _state_from_url(start.json()["url"])
        callback = await http.get(
            "/api/v1/auth/oauth/yandex/callback",
            params={"code": "c", "state": state},
        )
        assert callback.status_code == 302
        assert callback.headers["location"] == f"{FRONTEND}/settings#oauth=linked"
        assert calls["exchange"] == 1
        assert calls["userinfo"] == 1
