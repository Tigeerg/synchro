"""The isolated subagent skill (OpenCode-style task tool)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.models.chat import Conversation
from app.models.user import User
from app.services.role_chain import ChainEvent
from app.skills.handlers import SkillContext, SkillError, run_subagent


async def _ctx(app, owner):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return session, user, conversation


async def test_run_subagent_uses_isolated_role_and_returns_text(app, owner, monkeypatch) -> None:
    session, user, conversation = await _ctx(app, owner)
    calls: list[dict] = []

    async def fake_resolve(*_args, **_kwargs):
        return SimpleNamespace(provider=object())

    async def fake_chain(
        session_arg,
        provider_arg,
        settings_arg,
        user_arg,
        conversation_arg,
        task,
        roles=None,
        persist=True,
        **_kwargs,
    ):
        calls.append({"task": task, "roles": roles, "persist": persist})
        yield ChainEvent(kind="role_start", role="researcher", index=1, total=1)
        yield ChainEvent(
            kind="done",
            role="researcher",
            text="Итог субагента",
            total=1,
            input_tokens=5,
            output_tokens=2,
            cost_rub=0.1,
        )

    monkeypatch.setattr(
        "app.services.provider_resolution.resolve_conversation_provider", fake_resolve
    )
    monkeypatch.setattr("app.services.role_chain.run_role_chain", fake_chain)

    result = await run_subagent(
        SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        ),
        {"task": "Проверь факты", "role": "researcher"},
    )
    assert result.payload is not None
    assert result.payload["text"] == "Итог субагента"
    assert result.payload["role"] == "researcher"
    assert result.payload["usage"] == {
        "input_tokens": 5,
        "output_tokens": 2,
        "cost_rub": 0.1,
    }
    assert calls == [{"task": "Проверь факты", "roles": ["researcher"], "persist": False}]
    await session.close()


async def test_run_subagent_rejects_unknown_role(app, owner) -> None:
    session, user, conversation = await _ctx(app, owner)
    with pytest.raises(SkillError, match="неизвестная роль"):
        await run_subagent(
            SkillContext(
                session=session,
                user=user,
                conversation=conversation,
                settings=app.state.settings,
            ),
            {"task": "Проверь", "role": "ghost_role"},
        )
    await session.close()
