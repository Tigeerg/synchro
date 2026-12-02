"""create_project / move_chat_to_project skills (user report: the agent could not
create a project or move the current chat into one)."""

from __future__ import annotations

import json
import uuid

from app.models.chat import Conversation
from app.models.user import User
from app.services.ai.base import ToolCall
from app.services.chat import _execute_tool_call
from app.skills.registry import load_skills
from tests.approval_helpers import approval_for


def _call(name: str, arguments: dict) -> ToolCall:
    return ToolCall(id=f"call-{uuid.uuid4().hex[:6]}", name=name, arguments=json.dumps(arguments))


def _skill(key: str):
    return next(s for s in load_skills() if s.key == key)


async def test_create_project_requires_confirmation(app, owner) -> None:
    skill = _skill("create_project")
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conv = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        # Confirm-gated tools now surface as 'pending' (interactive confirm, 1.45.0)
        # until the user approves; they never execute unconfirmed.
        outcome = await _execute_tool_call(
            session,
            user,
            conv,
            {skill.key: skill},
            _call("create_project", {"name": "VPN"}),
            app.state.settings,
            {},
        )
    assert outcome.status in {"pending", "error"}


async def test_create_project_and_move_chat(app, owner) -> None:
    create = _skill("create_project")
    move = _skill("move_chat_to_project")
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conv = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)

        created = await _execute_tool_call(
            session,
            user,
            conv,
            {"create_project": create},
            _call("create_project", {"name": "VPN сервис"}),
            app.state.settings,
            {},
            approval=approval_for(user, conv, "create_project", {"name": "VPN сервис"}),
        )
        assert created.status == "ok", created.content
        assert "VPN" in created.summary

        moved = await _execute_tool_call(
            session,
            user,
            conv,
            {"move_chat_to_project": move},
            _call("move_chat_to_project", {"project_name": "VPN сервис"}),
            app.state.settings,
            {},
            approval=approval_for(
                user, conv, "move_chat_to_project", {"project_name": "VPN сервис"}
            ),
        )
        assert moved.status == "ok", moved.content

    async with app.state.db.session_factory() as session2:
        row = await session2.get(Conversation, conv.id)
        assert row is not None
        assert row.project_id is not None


async def test_move_chat_unknown_project_is_error(app, owner) -> None:
    move = _skill("move_chat_to_project")
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conv = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        outcome = await _execute_tool_call(
            session,
            user,
            conv,
            {"move_chat_to_project": move},
            _call("move_chat_to_project", {"project_name": "missing"}),
            app.state.settings,
            {},
            approval=approval_for(user, conv, "move_chat_to_project", {"project_name": "missing"}),
        )
    assert outcome.status == "error"
