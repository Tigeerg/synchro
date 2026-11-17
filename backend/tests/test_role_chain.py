"""Role chain: isolated-context orchestration (Куратор → Исполнитель → Ревьюер)."""

from __future__ import annotations

import uuid

import httpx

from app.models.chat import Conversation
from app.services.ai.base import ProviderResult
from app.services.role_chain import run_role_chain


def _conversation(owner_id: str, model: str = "test-model") -> Conversation:
    return Conversation(user_id=uuid.UUID(owner_id), model=model, agent_key="curator")


class FakeProvider:
    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str]]] = []

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        self.calls.append((model, [m.content for m in messages]))
        return ProviderResult(
            text=f"result-{len(self.calls)}",
            input_tokens=1,
            output_tokens=1,
            cost_rub=0.0,
            model=model,
        )

    async def stream(self, messages, model, tools=()):  # pragma: no cover
        yield  # pragma: no cover


async def test_role_chain_runs_roles_with_isolated_context(app, owner: dict) -> None:
    conversation = _conversation(owner["user"]["id"])
    provider = FakeProvider()
    async with app.state.db.session_factory() as session:
        events = [
            event
            async for event in run_role_chain(
                session,
                provider,
                app.state.settings,
                None,  # type: ignore[arg-type]
                conversation,
                "Собери отчёт",
                ["curator", "reviewer"],
            )
        ]

    kinds = [event.kind for event in events]
    assert kinds[0] == "role_start"
    assert kinds[-1] == "done"
    assert [event.role for event in events if event.kind == "role_start"] == [
        "curator",
        "reviewer",
    ]
    # Two isolated completion calls, each with a system prompt + one user message.
    assert len(provider.calls) == 2
    first_prompt = provider.calls[0][1][-1]
    assert "Собери отчёт" in first_prompt
    # The second role sees the first role's result, not the whole dialog.
    second_prompt = provider.calls[1][1][-1]
    assert "result-1" in second_prompt
    assert events[-1].text == "result-2"


async def test_role_chain_rejects_unknown_role(app, owner: dict) -> None:
    conversation = _conversation(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        events = [
            event
            async for event in run_role_chain(
                session,
                FakeProvider(),
                app.state.settings,
                None,  # type: ignore[arg-type]
                conversation,
                "x",
                ["does-not-exist"],
            )
        ]
    assert events[-1].kind == "error"


async def test_chain_stream_endpoint(client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/chain/stream",
        json={"task": "Сделай что-нибудь", "roles": ["curator"]},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert "event:" in response.text
