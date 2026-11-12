from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from app.models.chat import Message, MessageRole
from app.models.image_usage import ImageUsage
from tests.conftest import register_second_user
from tests.test_conversation_projects import create_chat
from tests.test_projects import create_project, create_project_conversation


async def add_message(
    app,
    conversation_id: str,
    sequence: int,
    input_tokens: int,
    output_tokens: int,
    cost_rub: str,
    *,
    model: str | None = "test-model",
    content: str = "x",
) -> None:
    async with app.state.db.session_factory() as session:
        session.add(
            Message(
                conversation_id=uuid.UUID(conversation_id),
                sequence=sequence,
                role=MessageRole.user,
                content=content,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_rub=Decimal(cost_rub),
            )
        )
        await session.commit()


async def set_summary(
    app,
    conversation_id: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cost_rub: str,
) -> None:
    from sqlalchemy import select

    from app.models.chat import Conversation

    async with app.state.db.session_factory() as session:
        conv = await session.scalar(
            select(Conversation).where(Conversation.id == uuid.UUID(conversation_id))
        )
        assert conv is not None
        conv.summary_input_tokens = input_tokens
        conv.summary_output_tokens = output_tokens
        conv.summary_cost_rub = Decimal(cost_rub)
        await session.commit()


async def add_image_usage(
    app,
    user_id: str,
    *,
    conversation_id: str | None = None,
    model: str = "gpt-image-1",
    images: int = 1,
    cost_rub: str,
    created_at: datetime | None = None,
) -> None:
    async with app.state.db.session_factory() as session:
        session.add(
            ImageUsage(
                user_id=uuid.UUID(user_id),
                conversation_id=uuid.UUID(conversation_id) if conversation_id else None,
                provider="test-provider",
                model=model,
                images=images,
                cost_rub=Decimal(cost_rub),
                created_at=created_at or datetime.now(UTC),
            )
        )
        await session.commit()


async def add_tts_usage(
    app,
    user_id: str,
    *,
    characters: int,
    cost_rub: str,
    created_at: datetime | None = None,
) -> None:
    from app.models.tts_usage import TTSUsage

    async with app.state.db.session_factory() as session:
        session.add(
            TTSUsage(
                user_id=uuid.UUID(user_id),
                provider="yandex",
                voice="alena",
                characters=characters,
                cost_rub=Decimal(cost_rub),
                created_at=created_at or datetime.now(UTC),
            )
        )
        await session.commit()


async def add_stt_usage(
    app,
    user_id: str,
    *,
    seconds: int,
    cost_rub: str,
    created_at: datetime | None = None,
) -> None:
    from app.models.stt_usage import STTUsage

    async with app.state.db.session_factory() as session:
        session.add(
            STTUsage(
                user_id=uuid.UUID(user_id),
                provider="yandex",
                seconds=seconds,
                cost_rub=Decimal(cost_rub),
                created_at=created_at or datetime.now(UTC),
            )
        )
        await session.commit()


async def test_unauthenticated_gets_401(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.get("/api/v1/admin/analytics")
    assert response.status_code == 401


async def test_non_owner_gets_403(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    response = await client.get("/api/v1/admin/analytics", headers=second["headers"])
    assert response.status_code == 403


async def test_owner_sees_all_users_and_totals_converge(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    second = await register_second_user(client)

    chat1 = await create_chat(client, owner["headers"])
    await add_message(app, chat1["id"], 1, 100, 20, "0.5")
    await add_message(app, chat1["id"], 2, 300, 40, "1.25")
    await add_message(app, chat1["id"], 3, 0, 100, "2.0", model="test-model-2")
    await set_summary(app, chat1["id"], input_tokens=10, output_tokens=5, cost_rub="0.05")

    chat2 = await create_chat(client, second["headers"])
    await add_message(app, chat2["id"], 1, 50, 10, "0.4")
    await set_summary(app, chat2["id"], input_tokens=5, output_tokens=2, cost_rub="0.03")

    response = await client.get("/api/v1/admin/analytics", headers=owner["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["totals"] == {
        "users": 2,
        "conversations": 2,
        "messages": 4,
        "input_tokens": 465,
        "output_tokens": 177,
        "cost_rub": 4.23,
        "by_tier": {"platform_cost_rub": 0.0, "byok_cost_rub": 4.23},
    }

    users = {u["email"]: u for u in body["users"]}
    assert set(users) == {"owner@example.com", "second@example.com"}
    assert users["owner@example.com"]["messages"] == 3
    assert users["owner@example.com"]["input_tokens"] == 410
    assert users["owner@example.com"]["output_tokens"] == 165
    assert users["owner@example.com"]["cost_rub"] == 3.8
    assert users["owner@example.com"]["conversations"] == 1
    assert users["second@example.com"]["messages"] == 1
    assert users["second@example.com"]["input_tokens"] == 55
    assert users["second@example.com"]["cost_rub"] == 0.43


async def test_empty_period_returns_zeroes(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.get("/api/v1/admin/analytics", headers=owner["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["totals"] == {
        "users": 0,
        "conversations": 0,
        "messages": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_rub": 0.0,
        "by_tier": {"platform_cost_rub": 0.0, "byok_cost_rub": 0.0},
    }
    assert body["users"] == []
    assert body["projects"] == []
    assert body["presets"] == []
    assert body["models"] == []
    assert body["daily"] == []


async def test_days_bounds_validation(client: httpx.AsyncClient, owner: dict) -> None:
    for days in (-1, 366, 1000):
        response = await client.get(
            f"/api/v1/admin/analytics?days={days}", headers=owner["headers"]
        )
        assert response.status_code == 422, response.text

    for days in (0, 1, 30, 365):
        response = await client.get(
            f"/api/v1/admin/analytics?days={days}", headers=owner["headers"]
        )
        assert response.status_code == 200, response.text


async def test_breakdown_projects_presets_models_days(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    project = await create_project(
        client, owner["headers"], name="Alpha", preset_key="personal_assistant"
    )
    pchat = await create_project_conversation(client, owner["headers"], project["id"])
    await add_message(app, pchat["id"], 1, 10, 5, "0.2", model="test-model")

    thematic = await client.post(
        "/api/v1/conversations",
        json={"preset_key": "software_development", "model": "test-model"},
        headers=owner["headers"],
    )
    assert thematic.status_code == 201, thematic.text
    tchat = thematic.json()
    await add_message(app, tchat["id"], 1, 100, 50, "1.0", model=None)
    await add_message(app, tchat["id"], 2, 20, 10, "0.3", model=None)

    response = await client.get("/api/v1/admin/analytics", headers=owner["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["totals"] == {
        "users": 1,
        "conversations": 2,
        "messages": 3,
        "input_tokens": 130,
        "output_tokens": 65,
        "cost_rub": 1.5,
        "by_tier": {"platform_cost_rub": 0.0, "byok_cost_rub": 1.5},
    }

    # projects: sorted by cost desc; the null-project row first
    assert [p["project_id"] for p in body["projects"]] == [None, project["id"]]
    alpha = body["projects"][1]
    assert alpha["name"] == "Alpha"
    assert alpha["preset_key"] == "personal_assistant"
    assert alpha["messages"] == 1
    assert alpha["cost_rub"] == 0.2

    # presets: sorted by cost desc
    assert [p["preset_key"] for p in body["presets"]] == [
        "software_development",
        "personal_assistant",
    ]
    sd = body["presets"][0]
    assert sd["messages"] == 2
    assert sd["cost_rub"] == 1.3
    assert sd["avg_cost_per_message"] == 0.65
    assert body["presets"][1]["avg_cost_per_message"] == 0.2

    # models: only messages; null model -> "unknown"; sorted by cost desc
    assert [m["model"] for m in body["models"]] == ["unknown", "test-model"]
    assert body["models"][0]["messages"] == 2
    assert body["models"][0]["cost_rub"] == 1.3
    assert body["models"][1]["messages"] == 1

    # daily: only messages, today
    today = datetime.now(UTC).date().isoformat()
    assert [d["date"] for d in body["daily"]] == [today]
    assert body["daily"][0] == {"date": today, "messages": 3, "cost_rub": 1.5}


async def test_summary_counts_in_totals_but_not_models_and_content_not_leaked(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    chat = await create_chat(client, owner["headers"])
    await add_message(
        app,
        chat["id"],
        1,
        10,
        5,
        "0.1",
        content="private secret needle content",
    )
    await set_summary(app, chat["id"], input_tokens=1000, output_tokens=500, cost_rub="9.9")

    response = await client.get("/api/v1/admin/analytics", headers=owner["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    # summary is added to totals
    assert body["totals"]["input_tokens"] == 1010
    assert body["totals"]["output_tokens"] == 505
    assert body["totals"]["cost_rub"] == 10.0
    # summary is NOT attributed to models
    assert body["models"][0]["input_tokens"] == 10
    assert body["models"][0]["cost_rub"] == 0.1
    # daily reflects only messages
    assert sum(d["messages"] for d in body["daily"]) == 1
    assert sum(d["cost_rub"] for d in body["daily"]) == 0.1
    # summary IS in presets and users totals
    assert body["presets"][0]["cost_rub"] == 10.0
    assert body["users"][0]["cost_rub"] == 10.0
    # message content never appears in the response
    assert "private secret needle content" not in response.text


async def test_null_model_maps_to_unknown(client: httpx.AsyncClient, owner: dict, app) -> None:
    chat = await create_chat(client, owner["headers"])
    await add_message(app, chat["id"], 1, 10, 5, "0.1", model=None)

    response = await client.get("/api/v1/admin/analytics", headers=owner["headers"])

    assert response.status_code == 200, response.text
    models = response.json()["models"]
    assert [m["model"] for m in models] == ["unknown"]
    assert models[0]["messages"] == 1
    assert models[0]["cost_rub"] == 0.1


async def test_preset_none_default_and_project_fallback(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    chat = await create_chat(client, owner["headers"])
    await add_message(app, chat["id"], 1, 10, 5, "0.1")

    project = await create_project(
        client, owner["headers"], name="Beta", preset_key="personal_assistant"
    )
    pchat = await create_project_conversation(client, owner["headers"], project["id"])
    await add_message(app, pchat["id"], 1, 10, 5, "0.2")

    response = await client.get("/api/v1/admin/analytics", headers=owner["headers"])

    assert response.status_code == 200, response.text
    presets = {p["preset_key"]: p for p in response.json()["presets"]}
    assert set(presets) == {"none", "personal_assistant"}
    assert presets["none"]["messages"] == 1
    assert presets["none"]["cost_rub"] == 0.1
    assert presets["personal_assistant"]["messages"] == 1
    assert presets["personal_assistant"]["cost_rub"] == 0.2


async def test_hours_bounds_validation(client: httpx.AsyncClient, owner: dict) -> None:
    for hours in (0, -1, 169, 1000):
        response = await client.get(
            f"/api/v1/admin/analytics?hours={hours}", headers=owner["headers"]
        )
        assert response.status_code == 422, (hours, response.text)

    for hours in (1, 24, 168):
        response = await client.get(
            f"/api/v1/admin/analytics?hours={hours}", headers=owner["headers"]
        )
        assert response.status_code == 200, (hours, response.text)


async def test_days_mode_period_has_no_hours(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.get("/api/v1/admin/analytics", headers=owner["headers"])
    assert response.status_code == 200, response.text
    assert response.json()["period"]["hours"] is None


async def test_hours_period_sets_from_and_days(app, owner: dict) -> None:
    from datetime import timedelta

    from app.services.analytics import get_analytics

    now = datetime.now(UTC)

    async with app.state.db.session_factory() as session:
        res = await get_analytics(session, hours=1, now=now)
    assert res.period.from_ == now - timedelta(hours=1)
    assert res.period.hours == 1
    assert res.period.days == 1  # ceil(1/24)

    async with app.state.db.session_factory() as session:
        res = await get_analytics(session, hours=168, now=now)
    assert res.period.from_ == now - timedelta(hours=168)
    assert res.period.hours == 168
    assert res.period.days == 7  # ceil(168/24)


async def test_days_zero_includes_old_messages(app, client: httpx.AsyncClient, owner: dict) -> None:
    """days=0 (the "all time" sentinel) spans everything recorded, including
    messages older than the default 30-day window."""
    from datetime import timedelta

    from app.services.analytics import get_analytics

    chat = await create_chat(client, owner["headers"])
    chat_uuid = uuid.UUID(chat["id"])
    now = datetime.now(UTC)

    async with app.state.db.session_factory() as session:
        session.add(
            Message(
                conversation_id=chat_uuid,
                sequence=1,
                role=MessageRole.user,
                content="old",
                model="test-model",
                input_tokens=100,
                output_tokens=20,
                cost_rub=Decimal("0.5"),
                created_at=now - timedelta(days=60),
            )
        )
        session.add(
            Message(
                conversation_id=chat_uuid,
                sequence=2,
                role=MessageRole.user,
                content="new",
                model="test-model",
                input_tokens=10,
                output_tokens=5,
                cost_rub=Decimal("0.1"),
                created_at=now - timedelta(days=1),
            )
        )
        await session.commit()

    # 30-day window excludes the old message
    async with app.state.db.session_factory() as session:
        res_30 = await get_analytics(session, days=30, now=now)
    assert res_30.totals.messages == 1
    assert res_30.totals.cost_rub == 0.1

    # "all time" (days=0) includes both
    async with app.state.db.session_factory() as session:
        res_0 = await get_analytics(session, days=0, now=now)
    assert res_0.totals.messages == 2
    assert res_0.totals.input_tokens == 110
    assert res_0.totals.output_tokens == 25
    assert res_0.totals.cost_rub == 0.6
    assert res_0.period.days == 9999


async def test_days_zero_route_returns_all_time_totals(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    from datetime import timedelta
    from decimal import Decimal

    chat = await create_chat(client, owner["headers"])
    chat_uuid = uuid.UUID(chat["id"])
    now = datetime.now(UTC)

    async with app.state.db.session_factory() as session:
        session.add(
            Message(
                conversation_id=chat_uuid,
                sequence=1,
                role=MessageRole.user,
                content="old",
                model="test-model",
                input_tokens=50,
                output_tokens=10,
                cost_rub=Decimal("0.4"),
                created_at=now - timedelta(days=200),
            )
        )
        await session.commit()

    response = await client.get("/api/v1/admin/analytics?days=0", headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["period"]["days"] == 9999
    assert body["totals"]["messages"] == 1
    assert body["totals"]["cost_rub"] == 0.4


async def test_image_usage_merges_into_all_breaks(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    """Image generation (ImageUsage) must flow into cost_rub of totals, users,
    models, daily, projects and presets — counting cost, never tokens/messages.
    Images outside the window and with no conversation are handled correctly."""
    from datetime import timedelta

    project = await create_project(
        client, owner["headers"], name="Img", preset_key="personal_assistant"
    )
    pchat = await create_project_conversation(client, owner["headers"], project["id"])
    await add_message(app, pchat["id"], 1, 10, 5, "0.2")

    user_id = owner["user"]["id"]
    now = datetime.now(UTC)
    # in-window image attributed to a project chat
    await add_image_usage(
        app, user_id, conversation_id=pchat["id"], model="gpt-image-1", cost_rub="3.5"
    )
    # in-window image with no conversation -> cost for user/model/daily, skipped
    # for project/preset (unattributable)
    await add_image_usage(
        app, user_id, conversation_id=None, model="gpt-image-2", images=1, cost_rub="1.25"
    )
    # out-of-window image -> excluded from the default 30-day window
    await add_image_usage(
        app,
        user_id,
        model="gpt-image-old",
        cost_rub="9.99",
        created_at=now - timedelta(days=60),
    )

    response = await client.get("/api/v1/admin/analytics", headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()

    # totals: message 0.2 + gpt-image-1 3.5 + gpt-image-2 1.25 = 4.95 (old excluded)
    assert body["totals"]["cost_rub"] == 4.95
    assert body["totals"]["messages"] == 1  # messages unchanged
    assert body["totals"]["input_tokens"] == 10
    assert body["totals"]["output_tokens"] == 5

    # user cost includes image cost
    user = body["users"][0]
    assert user["cost_rub"] == 4.95
    assert user["messages"] == 1

    # models: image models carry cost but zero messages/tokens; old is excluded
    models = {m["model"]: m for m in body["models"]}
    assert set(models) == {"test-model", "gpt-image-1", "gpt-image-2"}
    assert models["gpt-image-1"]["cost_rub"] == 3.5
    assert models["gpt-image-1"]["messages"] == 0
    assert models["gpt-image-1"]["input_tokens"] == 0
    assert models["gpt-image-2"]["cost_rub"] == 1.25
    assert models["test-model"]["cost_rub"] == 0.2
    assert models["test-model"]["messages"] == 1

    # daily: today includes the image cost; message count stays as message count
    today = now.date().isoformat()
    day = body["daily"][0]
    assert day["date"] == today
    assert day["cost_rub"] == 4.95
    assert day["messages"] == 1

    # projects: only the image bound to a conversation is attributed
    assert len(body["projects"]) == 1
    proj = body["projects"][0]
    assert proj["project_id"] == project["id"]
    assert proj["messages"] == 1
    assert proj["cost_rub"] == 3.7  # 0.2 message + 3.5 image

    # presets: the project chat uses the project preset; unattributed image skipped
    assert len(body["presets"]) == 1
    preset = body["presets"][0]
    assert preset["preset_key"] == "personal_assistant"
    assert preset["messages"] == 1
    assert preset["cost_rub"] == 3.7


async def test_speech_usage_merges_into_totals_users_daily_and_tier_split(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    """Server TTS/STT spend (tts_usage/stt_usage) must flow into cost_rub of
    totals, users and daily (cost only, never tokens/messages), and the by_tier
    split must attribute each user's cost to their current tier."""
    from datetime import timedelta

    from app.models.user import User

    second = await register_second_user(client)
    owner_id = owner["user"]["id"]
    second_id = second["user"]["id"]
    # Make the second user a platform "managed" account to exercise the split.
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(second_id))
        assert user is not None
        user.tier = "managed"
        await session.commit()

    now = datetime.now(UTC)
    # Owner (byok): TTS + STT
    await add_tts_usage(app, owner_id, characters=100, cost_rub="1.0")
    await add_stt_usage(app, owner_id, seconds=60, cost_rub="0.5")
    # Second (managed): STT
    await add_stt_usage(app, second_id, seconds=120, cost_rub="0.9")
    # Out-of-window speech -> excluded from the 30-day window
    await add_tts_usage(
        app, owner_id, characters=10, cost_rub="9.99", created_at=now - timedelta(days=60)
    )

    response = await client.get("/api/v1/admin/analytics", headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()

    # totals: only the owner's in-window speech (1.0 + 0.5) plus the managed
    # user's (0.9); token/message counts stay zero.
    assert body["totals"]["cost_rub"] == 2.4
    assert body["totals"]["messages"] == 0
    assert body["totals"]["by_tier"] == {
        "platform_cost_rub": 0.9,
        "byok_cost_rub": 1.5,
    }

    users = {u["email"]: u for u in body["users"]}
    assert users["owner@example.com"]["cost_rub"] == 1.5
    assert users["second@example.com"]["cost_rub"] == 0.9

    # daily: today includes both in-window TTS + STT costs; message count 0.
    today = now.date().isoformat()
    day = next(d for d in body["daily"] if d["date"] == today)
    assert day["cost_rub"] == 2.4
    assert day["messages"] == 0


async def test_image_period_filter_excludes_old_and_all_time_includes(
    app,
    client: httpx.AsyncClient,
    owner: dict,
) -> None:
    """The same from_date window applies to ImageUsage; days=0 (all-time) spans
    even old images."""
    from datetime import timedelta

    from app.services.analytics import get_analytics

    chat = await create_chat(client, owner["headers"])
    user_id = owner["user"]["id"]
    now = datetime.now(UTC)

    await add_image_usage(
        app,
        user_id,
        conversation_id=chat["id"],
        model="gpt-image-old",
        cost_rub="0.2",
        created_at=now - timedelta(days=60),
    )
    await add_image_usage(
        app,
        user_id,
        conversation_id=chat["id"],
        model="gpt-image-new",
        cost_rub="0.3",
        created_at=now - timedelta(days=1),
    )

    # 30-day window excludes the old image
    async with app.state.db.session_factory() as session:
        res_30 = await get_analytics(session, days=30, now=now)
    assert res_30.totals.cost_rub == 0.3
    assert [m.model for m in res_30.models] == ["gpt-image-new"]

    # all-time (days=0) includes both
    async with app.state.db.session_factory() as session:
        res_0 = await get_analytics(session, days=0, now=now)
    assert res_0.totals.cost_rub == 0.5
    assert {m.model for m in res_0.models} == {"gpt-image-old", "gpt-image-new"}
    assert res_0.period.days == 9999


def test_group_by_compiles_under_postgresql_and_uses_plain_columns() -> None:
    """Regression guard for the prod PostgreSQL failure: GROUP BY must reference
    plain columns (or func.date), never a coalesce/literal expression, so the
    SELECT/GROUP BY match under the postgresql dialect."""
    from datetime import UTC, datetime

    from sqlalchemy.dialects import postgresql

    from app.services.analytics import _analytics_statements

    from_date = datetime.now(UTC)
    for name, stmt in _analytics_statements(from_date).items():
        # compiling under the postgresql dialect must not raise
        compiled = str(stmt.compile(dialect=postgresql.dialect()))
        assert "GROUP BY" in compiled.upper(), f"{name} must group"
        group_by_section = compiled.upper().split("GROUP BY", 1)[1]
        # GROUP BY must not contain bind parameters (e.g. a coalesce(...) literal)
        assert "%(" not in group_by_section, f"{name}: bind param in GROUP BY: {group_by_section}"
        # GROUP BY must not lift a coalesce expression (the prod regression)
        assert "COALESCE(" not in group_by_section, (
            f"{name}: coalesce in GROUP BY: {group_by_section}"
        )
