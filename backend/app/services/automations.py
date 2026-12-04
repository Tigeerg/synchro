from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.automation import AUTOMATION_CREATED_BY, ScheduledPrompt
from app.models.chat import Conversation
from app.models.user import User
from app.services import agent_queue
from app.services.errors import NotFoundError, ValidationError

logger = logging.getLogger(__name__)

MAX_TITLE_CHARS = 200
MAX_CONTENT_CHARS = 20_000
MIN_INTERVAL_SECONDS = 60
# Reject schedules absurdly far away: almost always a timezone/format mistake.
MAX_HORIZON = timedelta(days=365)


def enabled(settings: Settings | None) -> bool:
    """Automations need both their own flag and the durable queue to execute."""
    return bool(
        settings is not None
        and settings.automation_enabled
        and settings.agent_message_queue_enabled
    )


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _clean_text(value: str, *, field: str, limit: int) -> str:
    text = (value or "").strip()
    if not text:
        raise ValidationError(f"{field} is empty")
    if len(text) > limit:
        raise ValidationError(f"{field} is longer than {limit} characters")
    return text


def _validate_run_at(run_at: datetime) -> datetime:
    value = _aware(run_at)
    now = _now()
    if value < now - timedelta(minutes=5):
        raise ValidationError("run_at is in the past")
    if value > now + MAX_HORIZON:
        raise ValidationError("run_at is too far in the future")
    return value


def _validate_interval(interval_seconds: int | None) -> int | None:
    if interval_seconds is None:
        return None
    if interval_seconds < MIN_INTERVAL_SECONDS:
        raise ValidationError(f"interval_seconds must be at least {MIN_INTERVAL_SECONDS}")
    return int(interval_seconds)


async def create_prompt(
    session: AsyncSession,
    user: User,
    conversation: Conversation,
    *,
    title: str,
    content: str,
    run_at: datetime,
    interval_seconds: int | None = None,
    model: str | None = None,
    created_by: str = "user",
) -> ScheduledPrompt:
    """Create a scheduled prompt for one of the user's chats."""
    if created_by not in AUTOMATION_CREATED_BY:
        raise ValidationError("invalid created_by")
    row = ScheduledPrompt(
        user_id=user.id,
        conversation_id=conversation.id,
        created_by=created_by,
        title=_clean_text(title, field="title", limit=MAX_TITLE_CHARS),
        content=_clean_text(content, field="content", limit=MAX_CONTENT_CHARS),
        model=(model or None),
        interval_seconds=_validate_interval(interval_seconds),
        next_run_at=_validate_run_at(run_at),
        enabled=True,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def list_prompts(
    session: AsyncSession,
    user: User,
    *,
    conversation_id: uuid.UUID | None = None,
) -> list[ScheduledPrompt]:
    stmt = select(ScheduledPrompt).where(ScheduledPrompt.user_id == user.id)
    if conversation_id is not None:
        stmt = stmt.where(ScheduledPrompt.conversation_id == conversation_id)
    stmt = stmt.order_by(ScheduledPrompt.next_run_at.asc(), ScheduledPrompt.id.asc())
    return list(await session.scalars(stmt))


async def get_owned_prompt(
    session: AsyncSession, user: User, prompt_id: uuid.UUID
) -> ScheduledPrompt:
    row = await session.scalar(
        select(ScheduledPrompt).where(
            ScheduledPrompt.id == prompt_id, ScheduledPrompt.user_id == user.id
        )
    )
    if row is None:
        raise NotFoundError("scheduled prompt not found")
    return row


async def update_prompt(
    session: AsyncSession,
    user: User,
    prompt_id: uuid.UUID,
    *,
    title: str | None = None,
    content: str | None = None,
    enabled: bool | None = None,
    run_at: datetime | None = None,
    interval_seconds: int | None = None,
    clear_interval: bool = False,
) -> ScheduledPrompt:
    row = await get_owned_prompt(session, user, prompt_id)
    if title is not None:
        row.title = _clean_text(title, field="title", limit=MAX_TITLE_CHARS)
    if content is not None:
        row.content = _clean_text(content, field="content", limit=MAX_CONTENT_CHARS)
    if enabled is not None:
        row.enabled = enabled
    if run_at is not None:
        row.next_run_at = _validate_run_at(run_at)
    elif enabled is True:
        # Re-enabling a prompt whose next run is already in the past (e.g. a fired
        # one-shot) must get a fresh instant: the idempotency key is derived from
        # `next_run_at`, so keeping the old one would collide with the terminal
        # queue item and silently fire nothing.
        now = _now()
        if _aware(row.next_run_at) <= now:
            row.next_run_at = now + timedelta(seconds=1)
    if clear_interval:
        row.interval_seconds = None
    elif interval_seconds is not None:
        row.interval_seconds = _validate_interval(interval_seconds)
    await session.commit()
    await session.refresh(row)
    return row


async def delete_prompt(session: AsyncSession, user: User, prompt_id: uuid.UUID) -> None:
    row = await get_owned_prompt(session, user, prompt_id)
    await session.delete(row)
    await session.commit()


def _next_run(row: ScheduledPrompt, now: datetime) -> datetime | None:
    if row.interval_seconds:
        return now + timedelta(seconds=row.interval_seconds)
    return None


async def run_due_once(database, settings: Settings, provider) -> int:
    """Enqueue every due prompt as a normal durable turn. Returns how many fired.

    Uses a deterministic idempotency key per scheduled instant, so a crash between
    enqueue and commit cannot produce a duplicate run.
    """
    if not enabled(settings):
        return 0
    now = _now()
    fired = 0
    async with database.session_factory() as session:
        rows = list(
            await session.scalars(
                select(ScheduledPrompt)
                .where(
                    ScheduledPrompt.enabled.is_(True),
                    ScheduledPrompt.next_run_at <= now,
                )
                .order_by(ScheduledPrompt.next_run_at.asc())
                .limit(settings.automation_batch_size)
            )
        )
        for row in rows:
            user = await session.get(User, row.user_id)
            conversation = await session.get(Conversation, row.conversation_id)
            if user is None or conversation is None:
                row.enabled = False
                continue
            key = f"auto-{row.id}-{int(_aware(row.next_run_at).timestamp())}"
            try:
                await agent_queue.enqueue_turn(
                    session,
                    user,
                    conversation,
                    content=row.content,
                    model=row.model,
                    idempotency_key=key,
                )
            except Exception:  # noqa: BLE001 - one bad prompt must not stop the rest
                logger.exception("automation enqueue failed prompt=%s", row.id)
                row.enabled = False
                row.last_run_at = now
                continue
            row.last_run_at = now
            following = _next_run(row, now)
            if following is None:
                row.enabled = False
            else:
                row.next_run_at = following
            fired += 1
        await session.commit()
    if fired:
        logger.info("automations_fired", extra={"count": fired})
    return fired


async def run_scheduler_loop(database, settings: Settings, provider) -> None:
    """Background loop that fires due prompts; cancellable, never raises out."""
    if not enabled(settings):
        return
    poll = max(5.0, settings.automation_poll_seconds)
    while True:
        try:
            await run_due_once(database, settings, provider)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the loop must survive a bad pass
            logger.exception("automation scheduler iteration failed")
        await asyncio.sleep(poll)
