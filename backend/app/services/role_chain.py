from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.loader import build_system_prompt, get_agent, get_preset
from app.core.config import Settings
from app.models.chat import Conversation
from app.models.project import Project
from app.models.user import User
from app.services.ai.base import ChatProvider, ProviderError, ProviderMessage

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

    kind: str  # role_start | delta | role_done | error | done
    role: str = ""
    index: int = 0
    total: int = 0
    text: str = ""
    error: str = ""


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
) -> AsyncIterator[ChainEvent]:
    """Run a task through a chain of roles, each with an isolated context.

    The curator/executor/reviewer idea: every role gets its own system prompt and
    sees only the original task plus the previous role's result, so contexts do
    not bleed together. Yields events for the UI and ends with ``done`` carrying
    the final text.
    """
    del user  # reserved for per-user model profiles in a later step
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

    total = len(resolved)
    previous = ""
    final_text = ""
    for index, role in enumerate(resolved, start=1):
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
            result = await provider.complete(
                [
                    ProviderMessage(role="system", content=system),
                    ProviderMessage(role="user", content=prompt),
                ],
                model,
            )
        except ProviderError as exc:
            yield ChainEvent(kind="error", role=role, index=index, total=total, error=str(exc))
            return
        text = result.text.strip()
        previous = text
        final_text = text
        yield ChainEvent(kind="delta", role=role, index=index, total=total, text=text)
        yield ChainEvent(kind="role_done", role=role, index=index, total=total, text=text)

    yield ChainEvent(kind="done", text=final_text, total=total)
