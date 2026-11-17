from __future__ import annotations

import os
from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic import SecretStr

# The product default provider is now `openai_compatible`, and an unconfigured
# deployment fails `validate_for_startup()` loudly. Tests keep using the mock
# provider end-to-end, so pin it in the environment BEFORE importing `app.main`
# (whose module-level `app = create_app()` runs startup validation).
os.environ.setdefault("SYNCHRO_AI_PROVIDER", "mock")

from app.core.config import Settings
from app.main import create_app

TEST_SECRET = "test-secret-at-least-32-characters-long"
PASSWORD = "correct-horse-battery-staple"


@pytest.fixture
async def app(tmp_path) -> AsyncIterator:
    settings = Settings(
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        jwt_secret=TEST_SECRET,
        secrets_key=SecretStr(TEST_SECRET),
        allow_registration=True,
        ai_provider="mock",
        default_model="test-model",
        available_models="test-model,test-model-2",
        memory_auto_summary=False,
        memory_recent_messages=4,
        memory_summarize_after=2,
        # Isolate file storage per test so the suite never writes into the real
        # backend/workspace/ directory (code audit 2026-11-15).
        workspace_dir=str(tmp_path / "workspace"),
        bug_reports_dir=str(tmp_path / "bug_reports"),
        diagnostics_dir=str(tmp_path / "diagnostics"),
    )
    application = create_app(settings)
    await application.state.db.create_all()
    yield application
    await application.state.db.dispose()


@pytest.fixture
async def client(app) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


@pytest.fixture
async def owner(client: httpx.AsyncClient) -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": PASSWORD,
            "display_name": "Owner",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "user": body["user"],
        "tokens": body["tokens"],
        "headers": {"Authorization": f"Bearer {body['tokens']['access_token']}"},
    }


async def register_second_user(client: httpx.AsyncClient) -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "second@example.com", "password": PASSWORD},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "user": body["user"],
        "headers": {"Authorization": f"Bearer {body['tokens']['access_token']}"},
    }
