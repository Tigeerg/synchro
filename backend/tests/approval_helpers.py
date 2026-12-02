"""Test helper: mint the server approval that the UI would issue after consent."""

from __future__ import annotations

from typing import Any

from app.models.chat import Conversation
from app.models.user import User
from app.services.tool_approval import ToolApproval


def approval_for(
    user: User, conversation: Conversation, skill_key: str, arguments: dict[str, Any]
) -> ToolApproval:
    return ToolApproval.issue(
        user_id=user.id,
        conversation_id=conversation.id,
        skill_key=skill_key,
        arguments=arguments,
    )
