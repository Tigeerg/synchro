from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.loader import build_system_prompt, get_agent, get_preset
from app.core.config import Settings
from app.models.chat import Conversation, Message, MessageRole
from app.models.project import Project
from app.models.user import User
from app.services.ai.base import ChatProvider, ProviderError, ProviderMessage
from app.services.quotas import check_quota
from app.services.usage_accrual import accrue_user_totals, add_aux_usage
from app.skills.registry import Skill, can_run_on_server, skills_for_agent

# Roles may use a small, safe, server-side tool set. Heavy/file-producing and
# confirm/critical skills stay in the normal chat flow (their side effects and
# approvals are not part of an isolated role step).
_ROLE_TOOL_ALLOWLIST = frozenset(
    {
        "get_current_time",
        "web_search",
        "fetch_url",
        "list_models",
        "list_presets",
        "list_skills",
        "search_history",
        "get_chat_settings",
        "list_news",
        "news_digest",
    }
)
MAX_ROLE_TOOL_ROUNDS = 3

# A chain is intentionally short: orchestration is about separation of concerns,
# not long pipelines. Five roles is plenty and bounds cost.
MAX_CHAIN_ROLES = 5
DEFAULT_ROLES = ("curator", "documentalist", "reviewer")

_ROLE_ISOLATION_NOTE = (
    "Ты работаешь в составе цепочки ролей. Ты видишь только исходную задачу и результат "
    "предыдущего шага — не весь диалог. Сделай свою часть и передай результат дальше: "
    "кратко, по делу, без обращения к пользователю."
)


@dataclass(frozen=True)
class ChainEvent:
    """One step of a role chain (mapped to an SSE event by the route)."""

    kind: str  # role_start | delta | role_done | error | done | cancelled
    role: str = ""
    index: int = 0
    total: int = 0
    text: str = ""
    error: str = ""
    message_id: str = ""
    # Totals across all roles, set on the final `done`/`cancelled` event so a
    # caller (e.g. a project work-item run) can record them on its journal row.
    input_tokens: int = 0
    output_tokens: int = 0
    cost_rub: float = 0.0


def _role_skills(role: str) -> dict[str, Skill]:
    """Safe, server-side skills this role may call inside a chain step."""
    allowed: dict[str, Skill] = {}
    for skill in skills_for_agent(role):
        if (
            skill.key in _ROLE_TOOL_ALLOWLIST
            and skill.danger == "safe"
            and can_run_on_server(skill)
        ):
            allowed[skill.key] = skill
    return allowed


async def _run_role_step(
    session: AsyncSession,
    user: User | None,
    conversation: Conversation,
    provider: ChatProvider,
    settings: Settings,
    role: str,
    system: str,
    prompt: str,
    model: str,
) -> tuple[str, int, int, float, str]:
    """Run one role step, letting it call safe tools in a short loop.

    Reuses the chat's tested tool dispatch (``_execute_tool_call``) so permissions
    and error handling stay consistent. Tools are only offered when a real user is
    present (the chain is always authenticated in production).
    """
    from app.services.chat import _execute_tool_call, _tool_specs

    allowed = _role_skills(role) if user is not None else {}
    tools = _tool_specs(list(allowed.values()))
    messages = [
        ProviderMessage(role="system", content=system),
        ProviderMessage(role="user", content=prompt),
    ]
    input_tokens = 0
    output_tokens = 0
    cost_rub = 0.0
    step_model = model
    rounds = MAX_ROLE_TOOL_ROUNDS if tools else 1
    text = ""
    last_had_tools = False
    for _ in range(rounds):
        result = await provider.complete(messages, model, tools)
        input_tokens += result.input_tokens
        output_tokens += result.output_tokens
        cost_rub += result.cost_rub
        step_model = result.model or model
        text = result.text.strip()
        if not result.tool_calls:
            last_had_tools = False
            break
        last_had_tools = True
        messages.append(
            ProviderMessage(
                role="assistant", content=result.text or "", tool_calls=result.tool_calls
            )
        )
        for call in result.tool_calls:
            outcome = await _execute_tool_call(
                session, user, conversation, allowed, call, settings=settings
            )
            messages.append(
                ProviderMessage(
                    role="tool",
                    content=outcome.content,
                    tool_call_id=call.id,
                    name=call.name,
                )
            )
    # A role may spend all tool rounds researching and never get a round to write
    # the answer (the previous behaviour returned an empty string -> "субагент
    # вернул пустой ответ"). Force one final completion without tools.
    if last_had_tools or not text:
        messages.append(
            ProviderMessage(
                role="user",
                content=(
                    "Дай итоговый ответ по существу на основе собранных данных, "
                    "без вызова инструментов."
                ),
            )
        )
        result = await provider.complete(messages, model, ())
        input_tokens += result.input_tokens
        output_tokens += result.output_tokens
        cost_rub += result.cost_rub
        step_model = result.model or model
        text = result.text.strip()
    return text, input_tokens, output_tokens, cost_rub, step_model


async def _next_sequence(
    session: AsyncSession, conversation_id: uuid.UUID, branch_id: uuid.UUID | None
) -> int:
    condition = Message.branch_id.is_(None) if branch_id is None else Message.branch_id == branch_id
    value = await session.scalar(
        select(func.max(Message.sequence)).where(
            Message.conversation_id == conversation_id, condition
        )
    )
    return value or 0


async def _role_model(conversation: Conversation, project: Project | None, role: str) -> str:
    """Model for a role: the project's per-role choice, else the chat's model."""
    if project is not None and isinstance(project.agent_models, dict):
        chosen = project.agent_models.get(role)
        if isinstance(chosen, str) and chosen.strip():
            return chosen.strip()
    return conversation.model


async def run_role_chain(
    session: AsyncSession,
    provider: ChatProvider,
    settings: Settings,
    user: User,
    conversation: Conversation,
    task: str,
    roles: Sequence[str] | None = None,
    *,
    persist: bool = True,
    branch_id: uuid.UUID | None = None,
    should_stop: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncIterator[ChainEvent]:
    """Run a task through a chain of roles, each with an isolated context.

    The curator/executor/reviewer idea: every role gets its own system prompt and
    sees only the original task plus the previous role's result, so contexts do
    not bleed together. Yields events for the UI and ends with ``done`` carrying
    the final text. When ``persist`` is set, the task and the final result are
    stored as messages so the run is visible in the chat and in usage totals.
    """
    await check_quota(session, conversation.user_id, settings)
    project = (
        await session.get(Project, conversation.project_id)
        if conversation.project_id is not None
        else None
    )
    preset = get_preset(conversation.preset_key) if conversation.preset_key else None

    resolved: list[str] = []
    for role in roles or (project.agent_keys if project and project.agent_keys else DEFAULT_ROLES):
        if role in resolved:
            continue
        if get_agent(role) is None:
            yield ChainEvent(kind="error", role=role, error=f"неизвестная роль: {role}")
            continue
        resolved.append(role)
        if len(resolved) >= MAX_CHAIN_ROLES:
            break
    if not resolved:
        yield ChainEvent(kind="error", error="не выбрано ни одной роли")
        return

    if persist:
        last_sequence = await _next_sequence(session, conversation.id, branch_id)
        if branch_id is None and last_sequence == 0 and conversation.title == "New chat":
            conversation.title = task[:60]
        conversation.updated_at = datetime.now(UTC)
        session.add(
            Message(
                conversation_id=conversation.id,
                branch_id=branch_id,
                sequence=last_sequence + 1,
                role=MessageRole.user,
                content=task,
                model=conversation.model,
            )
        )
        await session.commit()

    total = len(resolved)
    previous = ""
    final_text = ""
    input_tokens = 0
    output_tokens = 0
    cost_rub = 0.0
    last_model = conversation.model
    for index, role in enumerate(resolved, start=1):
        if should_stop is not None and await should_stop():
            # The caller asked to stop (e.g. a cancelled work-item run): end the
            # chain at the next safe boundary without writing a final result.
            yield ChainEvent(
                kind="cancelled",
                role=role,
                index=index,
                total=total,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_rub=cost_rub,
            )
            return
        agent = get_agent(role)
        if agent is None:  # pragma: no cover - filtered above
            continue
        system = (
            build_system_prompt(preset, agent)
            if preset is not None
            else f"{agent.system_prompt}\n\n{_ROLE_ISOLATION_NOTE}"
        )
        if preset is not None:
            system = f"{system}\n\n{_ROLE_ISOLATION_NOTE}"
        prompt = f"Задача:\n{task}"
        if previous:
            prompt += f"\n\nРезультат предыдущей роли:\n{previous}"
        model = await _role_model(conversation, project, role)
        yield ChainEvent(kind="role_start", role=role, index=index, total=total)
        try:
            text, in_tok, out_tok, cost, step_model = await _run_role_step(
                session, user, conversation, provider, settings, role, system, prompt, model
            )
        except ProviderError as exc:
            yield ChainEvent(kind="error", role=role, index=index, total=total, error=str(exc))
            return
        previous = text
        final_text = text
        last_model = step_model
        input_tokens += in_tok
        output_tokens += out_tok
        cost_rub += cost
        # Charge each completed role immediately: if the client disconnects mid-
        # chain the spend up to here is still recorded.
        if user is not None and (in_tok or out_tok or cost):
            if persist:
                # A persisted Message carries this spend in month_usage; only
                # the lifetime totals need accruing here.
                accrue_user_totals(user, in_tok, out_tok, cost)
            else:
                add_aux_usage(
                    session,
                    user,
                    kind="subagent",
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cost_rub=cost,
                    conversation_id=conversation.id,
                )
            await session.commit()
        yield ChainEvent(kind="delta", role=role, index=index, total=total, text=text)
        yield ChainEvent(kind="role_done", role=role, index=index, total=total, text=text)

    message_id = ""
    if persist and final_text:
        last_sequence = await _next_sequence(session, conversation.id, branch_id)
        assistant = Message(
            conversation_id=conversation.id,
            branch_id=branch_id,
            sequence=last_sequence + 1,
            role=MessageRole.assistant,
            content=final_text,
            model=last_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_rub=cost_rub,
        )
        conversation.updated_at = datetime.now(UTC)
        session.add(assistant)
        await session.commit()
        await session.refresh(assistant)
        message_id = str(assistant.id)

    yield ChainEvent(
        kind="done",
        text=final_text,
        total=total,
        message_id=message_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_rub=cost_rub,
    )
