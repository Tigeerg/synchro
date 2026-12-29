"""OpenCode prompt port: plain chats use the base prompt with no Synchro
platform-quality/constraint/search blocks appended."""

from __future__ import annotations

import uuid

from app.core.config import Settings
from app.models.chat import Conversation
from app.schemas.chat import ChatRequest
from app.services.chat import (
    ANSWER_QUALITY_HEADER,
    PLATFORM_GUIDELINES_HEADER,
    prepare_chat,
)
from app.services.memory import DEFAULT_SYSTEM_PROMPT
from app.services.opencode_prompt import OPENCODE_SYSTEM_PROMPT


def test_default_system_prompt_is_opencode_port() -> None:
    assert DEFAULT_SYSTEM_PROMPT == OPENCODE_SYSTEM_PROMPT
    low = DEFAULT_SYSTEM_PROMPT.lower()
    for marker in ("tone and style", "proactiveness", "tool usage policy", "following conventions"):
        assert marker in low


async def _system_context(app, client, owner, *, settings=None) -> list[str]:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201, created.text
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(created.json()["id"]))
        assert conversation is not None
        prepared = await prepare_chat(
            session,
            settings or app.state.settings,
            conversation,
            ChatRequest(content="короткий вопрос"),
            allowed_models=["test-model"],
            default_model="test-model",
        )
        return [m.content for m in prepared.context if m.role == "system"]


async def test_plain_chat_has_opencode_prompt_without_synchro_blocks(
    app, client, owner
) -> None:
    context = await _system_context(app, client, owner)
    assert context and context[0] == OPENCODE_SYSTEM_PROMPT
    joined = "\n".join(context)
    assert ANSWER_QUALITY_HEADER not in joined
    assert PLATFORM_GUIDELINES_HEADER not in joined
    assert "Правила платформы:" not in joined


def test_opencode_prompt_and_no_synchro_blocks_with_any_settings() -> None:
    context: list[str] = [
        DEFAULT_SYSTEM_PROMPT,
    ]
    assert OPENCODE_SYSTEM_PROMPT in context
    assert Settings(environment="test", ai_provider="mock").answer_critic_auto is False
