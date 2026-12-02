"""run_role_chain skill: the model can launch a role chain itself, from context.

Covers: the confirmation gate (the call waits as ``pending`` until the owner
approves it in the UI; a model-supplied ``confirm`` is ignored), the happy path
(task + final result persisted as chat messages, usage accrued, summary lists the
roles that ran), argument validation (more than 5 roles rejected; unknown role ->
error), and refusal in Flow chats.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select

from app.models.chat import CONVERSATION_MODE_FLOW, Conversation, Message, MessageRole
from app.models.user import User
from app.services.ai.base import ToolCall
from app.services.chat import _execute_tool_call
from app.skills.registry import load_skills
from tests.approval_helpers import approval_for


def _chain_call(call_id: str, arguments: dict) -> ToolCall:
    return ToolCall(
        id=call_id,
        name="run_role_chain",
        arguments=json.dumps(arguments, ensure_ascii=False),
    )


def _run_role_chain_skill():
    return next(s for s in load_skills() if s.key == "run_role_chain")


async def _new_chat(app, owner, *, agent_key: str | None = None, mode: str = "standard"):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conv = Conversation(
            user_id=user.id,
            title="Chat",
            model="test-model",
            agent_key=agent_key,
            mode=mode,
        )
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        return session, user, conv


async def _messages(app, conversation_id) -> list[Message]:
    async with app.state.db.session_factory() as session:
        rows = await session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.sequence)
        )
        return list(rows)


async def test_run_role_chain_requires_confirm(app, owner) -> None:
    skill = _run_role_chain_skill()
    call = _chain_call("chain-no-confirm", {"task": "Собери план"})
    session, user, conv = await _new_chat(app, owner)
    outcome = await _execute_tool_call(
        session, user, conv, {skill.key: skill}, call, app.state.settings, {}
    )
    assert outcome.status == "pending"
    assert outcome.pending_tool_id is not None
    assert "подтверждения" in outcome.content


async def test_run_role_chain_runs_and_persists(app, owner) -> None:
    skill = _run_role_chain_skill()
    arguments = {
        "task": "Спроектируй и проверь план",
        "roles": ["curator", "documentalist"],
    }
    call = _chain_call("chain-ok", arguments)
    session, user, conv = await _new_chat(app, owner, agent_key="curator")
    outcome = await _execute_tool_call(
        session,
        user,
        conv,
        {skill.key: skill},
        call,
        app.state.settings,
        {},
        approval=approval_for(user, conv, skill.key, arguments),
    )
    assert outcome.status == "ok", outcome.content
    assert "curator" in outcome.summary
    assert "documentalist" in outcome.summary
    assert outcome.content  # serialized payload carries the final text

    messages = await _messages(app, conv.id)
    assert len(messages) == 2
    assert messages[0].role == MessageRole.user
    assert messages[0].content == "Спроектируй и проверь план"
    assert messages[1].role == MessageRole.assistant
    assert messages[1].content.strip()  # chain final result
    assert messages[1].input_tokens > 0


async def test_run_role_chain_rejects_more_than_five_roles(app, owner) -> None:
    skill = _run_role_chain_skill()
    arguments = {"task": "t", "roles": ["a", "b", "c", "d", "e", "f"]}
    call = _chain_call("chain-5", arguments)
    session, user, conv = await _new_chat(app, owner)
    outcome = await _execute_tool_call(
        session,
        user,
        conv,
        {skill.key: skill},
        call,
        app.state.settings,
        {},
        approval=approval_for(user, conv, skill.key, arguments),
    )
    assert outcome.status == "error"
    assert "5" in outcome.content


async def test_run_role_chain_unknown_role_is_error(app, owner) -> None:
    skill = _run_role_chain_skill()
    arguments = {"task": "t", "roles": ["nonexistent_role"]}
    call = _chain_call("chain-unknown", arguments)
    session, user, conv = await _new_chat(app, owner)
    outcome = await _execute_tool_call(
        session,
        user,
        conv,
        {skill.key: skill},
        call,
        app.state.settings,
        {},
        approval=approval_for(user, conv, skill.key, arguments),
    )
    assert outcome.status == "error"


async def test_run_role_chain_refused_in_flow(app, owner) -> None:
    skill = _run_role_chain_skill()
    arguments = {"task": "t"}
    call = _chain_call("chain-flow", arguments)
    session, user, conv = await _new_chat(app, owner, mode=CONVERSATION_MODE_FLOW)
    outcome = await _execute_tool_call(
        session,
        user,
        conv,
        {skill.key: skill},
        call,
        app.state.settings,
        {},
        approval=approval_for(user, conv, skill.key, arguments),
    )
    assert outcome.status == "error"
    assert "Флоу" in outcome.content
