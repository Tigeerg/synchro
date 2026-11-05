"""Логирование расхода токенов в usage_log."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.usage import UsageLog
from app.services.llm.provider import Usage


def add_usage(
    session: AsyncSession,
    *,
    user_id: int,
    api_key_id: int | None,
    model: str,
    usage: Usage | None,
) -> None:
    u = usage or Usage()
    session.add(
        UsageLog(
            user_id=user_id,
            api_key_id=api_key_id,
            model=model,
            prompt_tokens=u.prompt_tokens,
            completion_tokens=u.completion_tokens,
            total_tokens=u.total_tokens,
            cost_rub=u.cost_rub,
        )
    )
