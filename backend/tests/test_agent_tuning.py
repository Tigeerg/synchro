"""Explicit agent tuning (answer/skills) with rollback to stock."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

from app.models.user import User
from app.services.agent_tuning import tuning_context
from app.services.ai.base import ProviderChunk, ProviderMessage, ProviderResult


class TuningProvider:
    name = "tuning-test"

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple = (),
    ) -> AsyncIterator[ProviderChunk]:
        yield ProviderChunk(text="ok", model=model)

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple = (),
    ) -> ProviderResult:
        assert any("JSON" in message.content for message in messages)
        return ProviderResult(
            text=(
                '{"summary": "Ответы станут короче", '
                '"instructions": "- Отвечай кратко\\n- Давай итог списком"}'
            ),
            input_tokens=10,
            output_tokens=5,
            cost_rub=0.01,
            model=model,
        )


async def test_tuning_analyze_apply_rollback(app, client, owner) -> None:
    previous = app.state.provider
    app.state.provider = TuningProvider()
    try:
        state = await client.get("/api/v1/agent/tuning", headers=owner["headers"])
        assert state.status_code == 200
        assert state.json()["items"] == []

        proposal = await client.post(
            "/api/v1/agent/tuning/analyze",
            json={"kind": "answer"},
            headers=owner["headers"],
        )
        assert proposal.status_code == 200, proposal.text
        body = proposal.json()
        assert body["summary"] == "Ответы станут короче"
        assert "Отвечай кратко" in body["instructions"]
        assert body["conditions"]
        # Analysis alone must not apply anything.
        still_empty = await client.get("/api/v1/agent/tuning", headers=owner["headers"])
        assert still_empty.json()["items"] == []

        applied = await client.post(
            "/api/v1/agent/tuning/apply",
            json={
                "kind": "answer",
                "instructions": body["instructions"],
                "summary": body["summary"],
            },
            headers=owner["headers"],
        )
        assert applied.status_code == 200, applied.text
        active = await client.get("/api/v1/agent/tuning", headers=owner["headers"])
        assert [item["kind"] for item in active.json()["items"]] == ["answer"]

        async with app.state.db.session_factory() as session:
            user = await session.get(User, uuid.UUID(owner["user"]["id"]))
            assert user is not None
            # The context block embeds the approved instructions for this user.
            assert "Отвечай кратко" in await tuning_context(session, user.id)
            # Isolated per user: another user has stock context.
            from tests.conftest import register_second_user

            second = await register_second_user(client)
            other = await session.get(User, uuid.UUID(second["user"]["id"]))
            assert other is not None
            assert await tuning_context(session, other.id) == ""

        rolled = await client.delete("/api/v1/agent/tuning/answer", headers=owner["headers"])
        assert rolled.status_code == 204
        after = await client.get("/api/v1/agent/tuning", headers=owner["headers"])
        assert after.json()["items"] == []
        async with app.state.db.session_factory() as session:
            user = await session.get(User, uuid.UUID(owner["user"]["id"]))
            assert user is not None
            assert await tuning_context(session, user.id) == ""
    finally:
        app.state.provider = previous
