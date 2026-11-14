"""Curation infrastructure tests (S5): integrity + failure-rate aggregate."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.models.tool_run import ToolRun
from app.services.skill_curation import check_catalog_integrity, skill_failure_rates
from tests.conftest import register_second_user


async def test_check_catalog_integrity_reports_orchestrated_handlers(monkeypatch) -> None:
    # The real catalog must be clean (every skill has a handler).
    problems = await check_catalog_integrity()
    assert problems == []


async def test_check_catalog_integrity_reports_orphan_handler(monkeypatch) -> None:
    # Simulate a handler that exists in HANDLERS but not the catalog by
    # temporarily appending an unknown key; assert it is reported.
    import app.skills.handlers as handlers

    orphan = "__synthetic_orphan__"

    async def _ghost(context, arguments):
        return None

    # Add a synthetic handler to the map, run the check, then restore.
    original = handlers.HANDLERS
    handlers.HANDLERS = dict(original)
    handlers.HANDLERS[orphan] = _ghost
    try:
        problems = await check_catalog_integrity()
        assert any(orphan in p for p in problems)
    finally:
        handlers.HANDLERS = original


async def test_no_tool_runs_yields_empty_rates(app, owner) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        rows = await skill_failure_rates(session, owner_user_id=user.id)
        assert rows == []


async def test_failure_rates_aggregate_and_rank(app, owner) -> None:
    conversation = await _make_conversation(app=app, owner=owner)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        session.add_all(
            [
                ToolRun(
                    user_id=user.id,
                    conversation_id=conversation,
                    skill_key="ok_skill",
                    arguments={},
                    result="fine",
                    status="ok",
                    created_at=datetime(2026, 1, 1, tzinfo=UTC),
                    completed_at=datetime(2026, 1, 1, tzinfo=UTC),
                ),
                *(
                    ToolRun(
                        user_id=user.id,
                        conversation_id=conversation,
                        skill_key="bad_skill",
                        arguments={},
                        result=None,
                        status="error",
                        error="boom",
                        created_at=datetime(2026, 1, 2, tzinfo=UTC),
                        completed_at=datetime(2026, 1, 2, tzinfo=UTC),
                    )
                    for _ in range(3)
                ),
            ]
        )
        await session.commit()
        rows = await skill_failure_rates(session, owner_user_id=user.id)
        by_key = {r["skill_key"]: r for r in rows}
        assert by_key["ok_skill"]["failed"] == 0
        assert by_key["bad_skill"]["total"] == 3
        assert by_key["bad_skill"]["failed"] == 3
        assert by_key["bad_skill"]["error_rate"] == 1.0
        assert by_key["bad_skill"]["last_error"] == "boom"
        # Ordered by rate desc → bad_skill first.
        assert rows[0]["skill_key"] == "bad_skill"


async def test_failure_rates_since_filter(app, owner) -> None:
    conversation = await _make_conversation(app=app, owner=owner)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        session.add(
            ToolRun(
                user_id=user.id,
                conversation_id=conversation,
                skill_key="old",
                arguments={},
                status="error",
                error="x",
                created_at=datetime(2026, 1, 1, tzinfo=UTC),
                completed_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
        await session.commit()
        rows = await skill_failure_rates(
            session,
            since=datetime(2026, 1, 2, tzinfo=UTC),
            owner_user_id=user.id,
        )
        assert rows == []


async def test_admin_skills_endpoints_owner_only(client, owner) -> None:
    unauth = await client.get("/api/v1/admin/skills/integrity")
    assert unauth.status_code == 401
    second = await register_second_user(client)
    non_owner = await client.get("/api/v1/admin/skills/integrity", headers=second["headers"])
    assert non_owner.status_code == 403
    ok = await client.get("/api/v1/admin/skills/integrity", headers=owner["headers"])
    assert ok.status_code == 200
    body = ok.json()
    assert "problems" in body and body["ok"] is True

    cov = await client.get("/api/v1/admin/skills/coverage", headers=owner["headers"])
    assert cov.status_code == 200
    assert "items" in cov.json() and "generated_at" in cov.json()


# --- helpers ----------------------------------------------------------------


async def _make_conversation(app, owner) -> uuid.UUID:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conversation = Conversation(user_id=user.id, title="t", model="test-model")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return conversation.id


from app.models.chat import Conversation  # noqa: E402
from app.models.user import User  # noqa: E402
