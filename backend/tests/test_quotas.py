from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config

from alembic import command
from app.models.chat import Message, MessageRole
from app.services.quotas import month_usage
from tests.conftest import register_second_user
from tests.test_chat import create_conversation
from tests.test_conversation_projects import create_chat

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _alembic_config(database_path: Path) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


async def insert_messages(app, conversation_id: str, user_id: str, rows: list[tuple]) -> None:
    async with app.state.db.session_factory() as session:
        for sequence, input_tokens, output_tokens, cost_rub, created_at in rows:
            kwargs: dict = {
                "conversation_id": uuid.UUID(conversation_id),
                "sequence": sequence,
                "role": MessageRole.user,
                "content": "x",
                "model": "test-model",
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_rub": Decimal(cost_rub),
            }
            if created_at is not None:
                kwargs["created_at"] = created_at
            session.add(Message(**kwargs))
        await session.commit()


# --- migration -------------------------------------------------------------


def test_0022_user_quotas_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "quotas.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        config = _alembic_config(database_path)
        command.upgrade(config, "head")
        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
        assert {"monthly_token_limit", "monthly_cost_limit"} <= columns

        command.downgrade(config, "0021_agent_tasks")
        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
        assert not ({"monthly_token_limit", "monthly_cost_limit"} & columns)
    finally:
        get_settings.cache_clear()


# --- month_usage -----------------------------------------------------------


async def test_month_usage_counts_only_current_month(app, client, owner) -> None:
    chat = await create_chat(client, owner["headers"])
    past = datetime.now(UTC) - timedelta(days=40)
    await insert_messages(
        app,
        chat["id"],
        owner["user"]["id"],
        [
            (1, 100, 100, "10", past),  # previous month: must be ignored
            (2, 1, 1, "1", None),  # current month: counted
        ],
    )
    async with app.state.db.session_factory() as session:
        tokens, cost = await month_usage(session, uuid.UUID(owner["user"]["id"]))
    assert tokens == 2
    assert cost == 1.0


async def test_month_usage_includes_images_tts_stt_ledgers(app, owner) -> None:
    """BUG-025: the monthly quota basis matches /usage/summary (images+TTS+STT+aux)."""
    from app.models.image_usage import ImageUsage
    from app.models.llm_aux_usage import LLMAuxUsage
    from app.models.stt_usage import STTUsage
    from app.models.tts_usage import TTSUsage

    user_id = uuid.UUID(owner["user"]["id"])
    past = datetime.now(UTC) - timedelta(days=40)
    async with app.state.db.session_factory() as session:
        session.add_all(
            [
                # Previous month: ignored.
                ImageUsage(
                    user_id=user_id,
                    provider="aitunnel",
                    model="img-x",
                    images=1,
                    cost_rub=Decimal("9.0"),
                    created_at=past,
                ),
                LLMAuxUsage(
                    user_id=user_id,
                    kind="title",
                    input_tokens=100,
                    output_tokens=100,
                    cost_rub=Decimal("5.0"),
                    created_at=past,
                ),
                # Current month: counted.
                ImageUsage(
                    user_id=user_id,
                    provider="aitunnel",
                    model="img-x",
                    images=1,
                    cost_rub=Decimal("1.5"),
                ),
                TTSUsage(
                    user_id=user_id,
                    provider="yandex",
                    voice="zahar",
                    characters=100,
                    cost_rub=Decimal("0.1"),
                ),
                STTUsage(
                    user_id=user_id,
                    provider="yandex",
                    seconds=30,
                    cost_rub=Decimal("0.2"),
                ),
                LLMAuxUsage(
                    user_id=user_id,
                    kind="title",
                    input_tokens=10,
                    output_tokens=5,
                    cost_rub=Decimal("0.3"),
                ),
            ]
        )
        await session.commit()
        tokens, cost = await month_usage(session, user_id)
    assert tokens == 15
    assert cost == pytest.approx(2.1)


async def test_add_aux_usage_writes_row_and_accrues_totals(app, owner) -> None:
    """BUG-025 p1: auxiliary calls land in the timestamped ledger and the totals."""
    from sqlalchemy import select

    from app.models.llm_aux_usage import LLMAuxUsage
    from app.models.user import User
    from app.services.usage_accrual import add_aux_usage

    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        before_tokens = user.total_input_tokens
        before_cost = user.total_cost_rub
        add_aux_usage(session, user, kind="title", input_tokens=7, output_tokens=3, cost_rub="0.42")
        await session.commit()
        row = await session.scalar(select(LLMAuxUsage).where(LLMAuxUsage.user_id == user_id))
        await session.refresh(user)
        assert row is not None
        assert row.kind == "title" and row.input_tokens == 7 and row.output_tokens == 3
        assert user.total_input_tokens == before_tokens + 7
        assert float(user.total_cost_rub - before_cost) == pytest.approx(0.42)


# --- chat blocking ---------------------------------------------------------


async def test_chat_works_without_limits(client, owner) -> None:
    conversation = await create_conversation(client, owner["headers"])
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "hello"},
        headers=owner["headers"],
    )
    assert response.status_code == 200


async def test_token_limit_blocks_when_exhausted(client, owner, app) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await insert_messages(
        app,
        conversation["id"],
        owner["user"]["id"],
        [(1, 2, 0, "0", None)],  # 2 tokens already used this month
    )
    await client.patch(
        f"/api/v1/admin/users/{owner['user']['id']}/quotas",
        json={"monthly_token_limit": 1},
        headers=owner["headers"],
    )
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "hello"},
        headers=owner["headers"],
    )
    assert response.status_code == 429
    body = response.json()
    assert body["code"] == "quota_exceeded"
    assert "2" in body["detail"] and "1" in body["detail"]


async def test_cost_limit_blocks_when_exhausted(client, owner, app) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await insert_messages(
        app,
        conversation["id"],
        owner["user"]["id"],
        [(1, 0, 0, "5", None)],  # already spent 5 ₽ this month
    )
    await client.patch(
        f"/api/v1/admin/users/{owner['user']['id']}/quotas",
        json={"monthly_cost_limit": 1},
        headers=owner["headers"],
    )
    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "hello"},
        headers=owner["headers"],
    )
    assert response.status_code == 429
    assert response.json()["code"] == "quota_exceeded"


async def test_resetting_limit_to_null_unblocks(client, owner, app) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await insert_messages(
        app,
        conversation["id"],
        owner["user"]["id"],
        [(1, 5, 0, "0", None)],
    )
    user_id = owner["user"]["id"]
    await client.patch(
        f"/api/v1/admin/users/{user_id}/quotas",
        json={"monthly_token_limit": 1},
        headers=owner["headers"],
    )
    blocked = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "hello"},
        headers=owner["headers"],
    )
    assert blocked.status_code == 429

    reset = await client.patch(
        f"/api/v1/admin/users/{user_id}/quotas",
        json={"monthly_token_limit": None},
        headers=owner["headers"],
    )
    assert reset.status_code == 200
    assert reset.json()["monthly_token_limit"] is None

    unblocked = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "hello"},
        headers=owner["headers"],
    )
    assert unblocked.status_code == 200


# --- owner-only API --------------------------------------------------------


async def test_quotas_get_owner_only(client, owner) -> None:
    second = await register_second_user(client)
    response = await client.get("/api/v1/admin/quotas", headers=second["headers"])
    assert response.status_code == 403


async def test_quotas_get_returns_all_users(client, owner) -> None:
    await register_second_user(client)
    response = await client.get("/api/v1/admin/quotas", headers=owner["headers"])
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 2
    for item in body["items"]:
        assert set(item) == {
            "user_id",
            "email",
            "monthly_token_limit",
            "monthly_cost_limit",
            "used_tokens",
            "used_cost_rub",
        }


async def test_quotas_patch_owner_only_and_404(client, owner) -> None:
    second = await register_second_user(client)
    second_id = second["user"]["id"]
    forbidden = await client.patch(
        f"/api/v1/admin/users/{second_id}/quotas",
        json={"monthly_token_limit": 5},
        headers=second["headers"],
    )
    assert forbidden.status_code == 403

    missing = await client.patch(
        "/api/v1/admin/users/00000000-0000-0000-0000-000000000000/quotas",
        json={"monthly_token_limit": 5},
        headers=owner["headers"],
    )
    assert missing.status_code == 404


async def test_quotas_patch_rejects_negative(client, owner) -> None:
    user_id = owner["user"]["id"]
    negative_token = await client.patch(
        f"/api/v1/admin/users/{user_id}/quotas",
        json={"monthly_token_limit": -1},
        headers=owner["headers"],
    )
    assert negative_token.status_code == 422

    negative_cost = await client.patch(
        f"/api/v1/admin/users/{user_id}/quotas",
        json={"monthly_cost_limit": -0.5},
        headers=owner["headers"],
    )
    assert negative_cost.status_code == 422


async def test_quotas_patch_updates_and_reports_usage(client, owner, app) -> None:
    conversation = await create_conversation(client, owner["headers"])
    await insert_messages(
        app,
        conversation["id"],
        owner["user"]["id"],
        [(1, 3, 1, "2", None)],
    )
    user_id = owner["user"]["id"]
    response = await client.patch(
        f"/api/v1/admin/users/{user_id}/quotas",
        json={"monthly_token_limit": 100, "monthly_cost_limit": 50},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    body = response.json()
    assert body["monthly_token_limit"] == 100
    assert body["monthly_cost_limit"] == 50
    assert body["used_tokens"] == 4
    assert body["used_cost_rub"] == 2.0
