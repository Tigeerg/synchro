from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Sequence

from app.services.ai.base import (
    ChatProvider,
    ProviderChunk,
    ProviderMessage,
    ProviderResult,
    ToolCall,
    ToolSpec,
)

SUMMARY_MARKER = "Summarize the conversation"
NO_TOOLS_MARKER = "[no-tools]"

_TIME_WORDS = ("время", "time", "дата", "date")
_CHAT_WORDS = ("чат", "chat")
_TOOL_CALL_ID = "mock-call-1"


def _estimate_tokens(text: str) -> int:
    # Rough, provider-independent estimate for the demo mode only.
    return max(1, len(text) // 4)


def _last_user_text(messages: Sequence[ProviderMessage]) -> str:
    return next((item.content for item in reversed(messages) if item.role == "user"), "")


def _last_tool_message(messages: Sequence[ProviderMessage]) -> ProviderMessage | None:
    return next((item for item in reversed(messages) if item.role == "tool"), None)


def _contains_any(text: str, words: Sequence[str]) -> bool:
    lowered = text.casefold()
    for word in words:
        if word.isascii():
            if re.search(rf"(?<![a-z]){re.escape(word)}", lowered):
                return True
        elif word in lowered:
            return True
    return False


def _tool_summary(content: str) -> str:
    try:
        parsed = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        parsed = None
    if isinstance(parsed, dict) and isinstance(parsed.get("summary"), str):
        return parsed["summary"][:300]
    return " ".join(content.split())[:300]


class MockProvider(ChatProvider):
    """Deterministic provider used for local development and tests."""

    name = "mock"

    async def stream(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> AsyncIterator[ProviderChunk]:
        tool_call = self._plan_tool_call(messages, tools)
        if tool_call is not None:
            prompt_tokens = _estimate_tokens("\n".join(item.content for item in messages))
            yield ProviderChunk(tool_calls=(tool_call,), model=model)
            yield ProviderChunk(input_tokens=prompt_tokens, output_tokens=0, model=model)
            return

        reply = self._reply(messages)
        prompt_tokens = _estimate_tokens("\n".join(item.content for item in messages))
        chunks = [reply[index : index + 12] for index in range(0, len(reply), 12)]
        for chunk in chunks:
            await asyncio.sleep(0)
            yield ProviderChunk(text=chunk, model=model)
        yield ProviderChunk(
            input_tokens=prompt_tokens,
            output_tokens=_estimate_tokens(reply),
            cost_rub=0.0,
            model=model,
        )

    async def complete(
        self,
        messages: Sequence[ProviderMessage],
        model: str,
        tools: Sequence[ToolSpec] = (),
    ) -> ProviderResult:
        text = self._reply(messages)
        return ProviderResult(
            text=text,
            input_tokens=_estimate_tokens("\n".join(item.content for item in messages)),
            output_tokens=_estimate_tokens(text),
            cost_rub=0.0,
            model=model,
            finish_reason="length" if self._summary_is_truncated(messages) else "stop",
        )

    def _plan_tool_call(
        self, messages: Sequence[ProviderMessage], tools: Sequence[ToolSpec]
    ) -> ToolCall | None:
        if not tools:
            return None
        if _last_tool_message(messages) is not None:
            return None
        last_user = _last_user_text(messages)
        if NO_TOOLS_MARKER in last_user:
            return None

        available = {tool.name for tool in tools}
        if _contains_any(last_user, _TIME_WORDS) and "get_current_time" in available:
            return self._call("get_current_time", {})

        if _contains_any(last_user, _CHAT_WORDS) and "list_project_chats" in available:
            return self._call("list_project_chats", {})

        if "search_history" in available:
            query = " ".join(last_user.split())[:500]
            return self._call("search_history", {"query": query or "история", "limit": 5})

        first = tools[0]
        return self._call(first.name, {})

    @staticmethod
    def _call(name: str, arguments: dict[str, object]) -> ToolCall:
        return ToolCall(
            id=_TOOL_CALL_ID,
            name=name,
            arguments=json.dumps(arguments, ensure_ascii=False),
        )

    def _summary_is_truncated(self, messages: Sequence[ProviderMessage]) -> bool:
        joined_system = "\n".join(item.content for item in messages if item.role == "system")
        last_user = _last_user_text(messages)
        return SUMMARY_MARKER in joined_system and len(last_user) > 600

    def _reply(self, messages: Sequence[ProviderMessage]) -> str:
        from app.services.flow import FLOW_NOTES_MARKER, FLOW_SUMMARY_MARKER

        joined_system = "\n".join(item.content for item in messages if item.role == "system")
        last_user = _last_user_text(messages)
        if FLOW_NOTES_MARKER in joined_system:
            return (
                "- Предпочтение: краткие ответы\n"
                "- Решение: созвониться в пятницу\n"
                "- Важный факт: проект называется Synchro"
            )
        if FLOW_SUMMARY_MARKER in joined_system:
            compact = " ".join(last_user.split())
            return f"Краткое резюме обмена: {compact[:600]}"
        if SUMMARY_MARKER in joined_system:
            compact = " ".join(last_user.split())
            return f"Краткое резюме диалога: {compact[:600]}"

        tool_message = _last_tool_message(messages)
        if tool_message is not None:
            skill = tool_message.name or "tool"
            return f"Демо-режим: инструмент {skill} выполнен. {_tool_summary(tool_message.content)}"

        return f"Демо-режим: провайдер моделей не подключён. Ваш вопрос получен: {last_user[:1000]}"
