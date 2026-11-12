from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation, Message
from app.models.image_usage import ImageUsage
from app.models.project import Project
from app.models.stt_usage import STTUsage
from app.models.tts_usage import TTSUsage
from app.models.user import User
from app.schemas.analytics import (
    AnalyticsDaily,
    AnalyticsModel,
    AnalyticsPeriod,
    AnalyticsPreset,
    AnalyticsProject,
    AnalyticsResponse,
    AnalyticsTierSplit,
    AnalyticsTotals,
    AnalyticsUser,
)

_NONE_PRESET = "none"
_UNKNOWN_MODEL = "unknown"

# Sentinel for the "all time" mode: `days == 0` means no lower time bound, so
# the existing `>= from_date` filters effectively fetch everything recorded
# since this far-past instant.
_ALL_TIME_START = datetime(2000, 1, 1, tzinfo=UTC)
_ALL_TIME_DAYS = 9999


def _num(value) -> int:
    return int(value or 0)


def _money(value) -> float:
    return round(float(value or 0), 4)


def _by_tier_split(user_list: list[AnalyticsUser], user_tier: dict[str, str]) -> AnalyticsTierSplit:
    """Approximate cost split by the user's current account tier.

    ``platform`` covers ``managed`` and ``trial`` accounts (platform keys +
    quotas); ``byok`` is bring-your-own-key. The split is approximate because it
    attributes a user's whole period cost to their *current* tier, not the tier
    they held when the cost was incurred (tier is not stored historically).
    """
    byok_cost = 0.0
    platform_cost = 0.0
    for u in user_list:
        if user_tier.get(str(u.user_id)) == "byok":
            byok_cost += u.cost_rub
        else:
            platform_cost += u.cost_rub
    return AnalyticsTierSplit(
        platform_cost_rub=round(platform_cost, 4),
        byok_cost_rub=round(byok_cost, 4),
    )


def _date_key(value) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _analytics_statements(from_date: datetime) -> dict[str, Select]:
    """Build all analytics queries. GROUP BY uses plain columns so the SQL
    compiles identically under SQLite and PostgreSQL; None-coalescing happens
    on the Python side."""
    return {
        # --- messages: by user -------------------------------------------------
        "msg_user": select(
            Conversation.user_id,
            func.count(Message.id),
            func.count(func.distinct(Message.conversation_id)),
            func.coalesce(func.sum(Message.input_tokens), 0),
            func.coalesce(func.sum(Message.output_tokens), 0),
            func.coalesce(func.sum(Message.cost_rub), 0),
            func.max(Message.created_at),
        )
        .select_from(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.created_at >= from_date)
        .group_by(Conversation.user_id),
        # --- messages: by project ---------------------------------------------
        "msg_project": select(
            Conversation.project_id,
            Project.name,
            Project.preset_key,
            func.count(Message.id),
            func.count(func.distinct(Message.conversation_id)),
            func.coalesce(func.sum(Message.input_tokens), 0),
            func.coalesce(func.sum(Message.output_tokens), 0),
            func.coalesce(func.sum(Message.cost_rub), 0),
        )
        .select_from(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .outerjoin(Project, Project.id == Conversation.project_id)
        .where(Message.created_at >= from_date)
        .group_by(Conversation.project_id, Project.name, Project.preset_key),
        # --- messages: by preset (conv.preset_key or project.preset_key or none)
        "msg_preset": select(
            Conversation.preset_key,
            Project.preset_key,
            func.count(Message.id),
            func.count(func.distinct(Message.conversation_id)),
            func.coalesce(func.sum(Message.input_tokens), 0),
            func.coalesce(func.sum(Message.output_tokens), 0),
            func.coalesce(func.sum(Message.cost_rub), 0),
        )
        .select_from(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .outerjoin(Project, Project.id == Conversation.project_id)
        .where(Message.created_at >= from_date)
        .group_by(Conversation.preset_key, Project.preset_key),
        # --- messages: by model (None mapped to "unknown" on the Python side) --
        "msg_model": select(
            Message.model,
            func.count(Message.id),
            func.coalesce(func.sum(Message.input_tokens), 0),
            func.coalesce(func.sum(Message.output_tokens), 0),
            func.coalesce(func.sum(Message.cost_rub), 0),
        )
        .where(Message.created_at >= from_date)
        .group_by(Message.model),
        # --- messages: by day --------------------------------------------------
        "msg_day": select(
            func.date(Message.created_at),
            func.count(Message.id),
            func.coalesce(func.sum(Message.cost_rub), 0),
        )
        .where(Message.created_at >= from_date)
        .group_by(func.date(Message.created_at)),
        # --- summary: by user --------------------------------------------------
        "summary_user": select(
            Conversation.user_id,
            func.coalesce(func.sum(Conversation.summary_input_tokens), 0),
            func.coalesce(func.sum(Conversation.summary_output_tokens), 0),
            func.coalesce(func.sum(Conversation.summary_cost_rub), 0),
        )
        .where(Conversation.updated_at >= from_date)
        .group_by(Conversation.user_id),
        # --- summary: by project ----------------------------------------------
        "summary_project": select(
            Conversation.project_id,
            Project.name,
            Project.preset_key,
            func.coalesce(func.sum(Conversation.summary_input_tokens), 0),
            func.coalesce(func.sum(Conversation.summary_output_tokens), 0),
            func.coalesce(func.sum(Conversation.summary_cost_rub), 0),
        )
        .outerjoin(Project, Project.id == Conversation.project_id)
        .where(Conversation.updated_at >= from_date)
        .group_by(Conversation.project_id, Project.name, Project.preset_key),
        # --- summary: by preset ------------------------------------------------
        "summary_preset": select(
            Conversation.preset_key,
            Project.preset_key,
            func.coalesce(func.sum(Conversation.summary_input_tokens), 0),
            func.coalesce(func.sum(Conversation.summary_output_tokens), 0),
            func.coalesce(func.sum(Conversation.summary_cost_rub), 0),
        )
        .outerjoin(Project, Project.id == Conversation.project_id)
        .where(Conversation.updated_at >= from_date)
        .group_by(Conversation.preset_key, Project.preset_key),
        # --- images: by user -----------------------------------------------------
        # Image generation is metered separately in ImageUsage (cost per image,
        # never tokens). It contributes cost (and optional count), not tokens.
        "img_user": select(
            ImageUsage.user_id,
            func.coalesce(func.sum(ImageUsage.cost_rub), 0),
            func.coalesce(func.sum(ImageUsage.images), 0),
        )
        .where(ImageUsage.created_at >= from_date)
        .group_by(ImageUsage.user_id),
        # --- images: by project (best-effort; conversation_id IS NULL -> skipped)
        "img_project": select(
            Conversation.project_id,
            Project.name,
            Project.preset_key,
            func.coalesce(func.sum(ImageUsage.cost_rub), 0),
            func.coalesce(func.sum(ImageUsage.images), 0),
        )
        .select_from(ImageUsage)
        .join(Conversation, Conversation.id == ImageUsage.conversation_id)
        .outerjoin(Project, Project.id == Conversation.project_id)
        .where(ImageUsage.created_at >= from_date)
        .group_by(Conversation.project_id, Project.name, Project.preset_key),
        # --- images: by preset (conv.preset_key or project.preset_key or none) ---
        "img_preset": select(
            Conversation.preset_key,
            Project.preset_key,
            func.coalesce(func.sum(ImageUsage.cost_rub), 0),
            func.coalesce(func.sum(ImageUsage.images), 0),
        )
        .select_from(ImageUsage)
        .join(Conversation, Conversation.id == ImageUsage.conversation_id)
        .outerjoin(Project, Project.id == Conversation.project_id)
        .where(ImageUsage.created_at >= from_date)
        .group_by(Conversation.preset_key, Project.preset_key),
        # --- images: by model (None mapped to "unknown" on the Python side) ------
        "img_model": select(
            ImageUsage.model,
            func.coalesce(func.sum(ImageUsage.cost_rub), 0),
            func.coalesce(func.sum(ImageUsage.images), 0),
        )
        .where(ImageUsage.created_at >= from_date)
        .group_by(ImageUsage.model),
        # --- images: by day ------------------------------------------------------
        "img_day": select(
            func.date(ImageUsage.created_at),
            func.coalesce(func.sum(ImageUsage.cost_rub), 0),
            func.coalesce(func.sum(ImageUsage.images), 0),
        )
        .where(ImageUsage.created_at >= from_date)
        .group_by(func.date(ImageUsage.created_at)),
        # --- speech TTS: by user -------------------------------------------------
        # Server TTS is metered in TTSUsage by cost (and characters). It flows
        # into the per-user cost and so into the total, but never adds
        # tokens/messages.
        "tts_user": select(
            TTSUsage.user_id,
            func.coalesce(func.sum(TTSUsage.cost_rub), 0),
            func.coalesce(func.sum(TTSUsage.characters), 0),
        )
        .where(TTSUsage.created_at >= from_date)
        .group_by(TTSUsage.user_id),
        # --- speech STT: by user -------------------------------------------------
        # Server STT is metered in STTUsage by cost (and seconds).
        "stt_user": select(
            STTUsage.user_id,
            func.coalesce(func.sum(STTUsage.cost_rub), 0),
            func.coalesce(func.sum(STTUsage.seconds), 0),
        )
        .where(STTUsage.created_at >= from_date)
        .group_by(STTUsage.user_id),
        # --- speech TTS: by day ---------------------------------------------------
        "tts_day": select(
            func.date(TTSUsage.created_at),
            func.coalesce(func.sum(TTSUsage.cost_rub), 0),
        )
        .where(TTSUsage.created_at >= from_date)
        .group_by(func.date(TTSUsage.created_at)),
        # --- speech STT: by day ---------------------------------------------------
        "stt_day": select(
            func.date(STTUsage.created_at),
            func.coalesce(func.sum(STTUsage.cost_rub), 0),
        )
        .where(STTUsage.created_at >= from_date)
        .group_by(func.date(STTUsage.created_at)),
    }


async def get_analytics(
    session: AsyncSession,
    days: int = 30,
    hours: int | None = None,
    now: datetime | None = None,
) -> AnalyticsResponse:
    now = now or datetime.now(UTC)
    if hours is not None:
        from_date = now - timedelta(hours=hours)
        period_days = math.ceil(hours / 24)
    elif days == 0:
        # "all time": no lower bound sentinel
        from_date = _ALL_TIME_START
        period_days = _ALL_TIME_DAYS
    else:
        from_date = now - timedelta(days=days)
        period_days = days

    statements = _analytics_statements(from_date)
    execs = {key: session.execute(stmt) for key, stmt in statements.items()}

    msg_user_rows = (await execs["msg_user"]).all()
    msg_project_rows = (await execs["msg_project"]).all()
    msg_preset_rows = (await execs["msg_preset"]).all()
    msg_model_rows = (await execs["msg_model"]).all()
    msg_day_rows = (await execs["msg_day"]).all()

    summary_user_rows = (await execs["summary_user"]).all()
    summary_project_rows = (await execs["summary_project"]).all()
    summary_preset_rows = (await execs["summary_preset"]).all()

    img_user_rows = (await execs["img_user"]).all()
    img_project_rows = (await execs["img_project"]).all()
    img_preset_rows = (await execs["img_preset"]).all()
    img_model_rows = (await execs["img_model"]).all()
    img_day_rows = (await execs["img_day"]).all()

    tts_user_rows = (await execs["tts_user"]).all()
    stt_user_rows = (await execs["stt_user"]).all()
    tts_day_rows = (await execs["tts_day"]).all()
    stt_day_rows = (await execs["stt_day"]).all()

    # --- merge into per-key aggregates ---------------------------------------

    users: dict = {}
    for user_id, messages, conversations, inp, out, cost, last_activity in msg_user_rows:
        users[str(user_id)] = {
            "user_id": user_id,
            "messages": _num(messages),
            "conversations": _num(conversations),
            "input_tokens": _num(inp),
            "output_tokens": _num(out),
            "cost_rub": _money(cost),
            "last_activity": last_activity,
            "_summary_input": 0,
            "_summary_output": 0,
            "_summary_cost": 0.0,
        }
    for user_id, inp, out, cost in summary_user_rows:
        entry = users.setdefault(
            str(user_id),
            {
                "user_id": user_id,
                "messages": 0,
                "conversations": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_rub": 0.0,
                "last_activity": None,
                "_summary_input": 0,
                "_summary_output": 0,
                "_summary_cost": 0.0,
            },
        )
        entry["_summary_input"] = _num(inp)
        entry["_summary_output"] = _num(out)
        entry["_summary_cost"] = _money(cost)

    projects: dict = {}
    for project_id, name, preset_key, messages, conversations, inp, out, cost in msg_project_rows:
        projects[str(project_id) if project_id else None] = {
            "project_id": project_id,
            "name": name or "",
            "preset_key": preset_key,
            "messages": _num(messages),
            "conversations": _num(conversations),
            "input_tokens": _num(inp),
            "output_tokens": _num(out),
            "cost_rub": _money(cost),
            "_summary_input": 0,
            "_summary_output": 0,
            "_summary_cost": 0.0,
        }
    for project_id, name, preset_key, inp, out, cost in summary_project_rows:
        key = str(project_id) if project_id else None
        entry = projects.setdefault(
            key,
            {
                "project_id": project_id,
                "name": name or "",
                "preset_key": preset_key,
                "messages": 0,
                "conversations": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_rub": 0.0,
                "_summary_input": 0,
                "_summary_output": 0,
                "_summary_cost": 0.0,
            },
        )
        entry["_summary_input"] = _num(inp)
        entry["_summary_output"] = _num(out)
        entry["_summary_cost"] = _money(cost)

    presets: dict = {}
    for conv_preset, proj_preset, messages, conversations, inp, out, cost in msg_preset_rows:
        preset_key = conv_preset or proj_preset or _NONE_PRESET
        presets[str(preset_key)] = {
            "preset_key": preset_key,
            "messages": _num(messages),
            "conversations": _num(conversations),
            "input_tokens": _num(inp),
            "output_tokens": _num(out),
            "cost_rub": _money(cost),
            "_summary_input": 0,
            "_summary_output": 0,
            "_summary_cost": 0.0,
        }
    for conv_preset, proj_preset, inp, out, cost in summary_preset_rows:
        preset_key = conv_preset or proj_preset or _NONE_PRESET
        key = str(preset_key)
        entry = presets.setdefault(
            key,
            {
                "preset_key": key,
                "messages": 0,
                "conversations": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_rub": 0.0,
                "_summary_input": 0,
                "_summary_output": 0,
                "_summary_cost": 0.0,
            },
        )
        entry["_summary_input"] = _num(inp)
        entry["_summary_output"] = _num(out)
        entry["_summary_cost"] = _money(cost)

    models = {
        (model or _UNKNOWN_MODEL): {
            "model": model or _UNKNOWN_MODEL,
            "messages": _num(messages),
            "input_tokens": _num(inp),
            "output_tokens": _num(out),
            "cost_rub": _money(cost),
        }
        for model, messages, inp, out, cost in msg_model_rows
    }

    daily = {
        _date_key(day): {"date": _date_key(day), "messages": _num(m), "cost_rub": _money(c)}
        for day, m, c in msg_day_rows
    }

    # --- merge image-generation cost into the aggregates ----------------------
    # Image generation is metered in ImageUsage (cost, never tokens).
    # It is added to cost_rub of users/models/daily/projects/presets. Totals
    # derive from the merged per-user costs, so images flow into the total too.

    for user_id, cost, _images in img_user_rows:
        entry = users.setdefault(
            str(user_id),
            {
                "user_id": user_id,
                "messages": 0,
                "conversations": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_rub": 0.0,
                "last_activity": None,
                "_summary_input": 0,
                "_summary_output": 0,
                "_summary_cost": 0.0,
            },
        )
        entry["cost_rub"] = _money(entry["cost_rub"] + _money(cost))

    for project_id, name, preset_key, cost, _images in img_project_rows:
        key = str(project_id) if project_id else None
        entry = projects.setdefault(
            key,
            {
                "project_id": project_id,
                "name": name or "",
                "preset_key": preset_key,
                "messages": 0,
                "conversations": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_rub": 0.0,
                "_summary_input": 0,
                "_summary_output": 0,
                "_summary_cost": 0.0,
            },
        )
        entry["cost_rub"] = _money(entry["cost_rub"] + _money(cost))

    for conv_preset, proj_preset, cost, _images in img_preset_rows:
        preset_key = conv_preset or proj_preset or _NONE_PRESET
        key = str(preset_key)
        entry = presets.setdefault(
            key,
            {
                "preset_key": key,
                "messages": 0,
                "conversations": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_rub": 0.0,
                "_summary_input": 0,
                "_summary_output": 0,
                "_summary_cost": 0.0,
            },
        )
        entry["cost_rub"] = _money(entry["cost_rub"] + _money(cost))

    for model, cost, _images in img_model_rows:
        key = model or _UNKNOWN_MODEL
        entry = models.setdefault(
            key,
            {
                "model": key,
                "messages": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_rub": 0.0,
            },
        )
        entry["cost_rub"] = _money(entry["cost_rub"] + _money(cost))

    for day, cost, _images in img_day_rows:
        key = _date_key(day)
        entry = daily.setdefault(key, {"date": key, "messages": 0, "cost_rub": 0.0})
        entry["cost_rub"] = _money(entry["cost_rub"] + _money(cost))

    # --- merge server speech spend into the aggregates -------------------------
    # TTS (tts_usage) and STT (stt_usage) are metered separately (cost, never
    # tokens/messages). They are added to per-user cost and daily cost; totals
    # derive from the merged per-user costs, so speech flows into the total too.
    # Projects/presets/models remain message-scoped and do not include speech.

    for user_id, cost, _characters in tts_user_rows:
        entry = users.setdefault(
            str(user_id),
            {
                "user_id": user_id,
                "messages": 0,
                "conversations": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_rub": 0.0,
                "last_activity": None,
                "_summary_input": 0,
                "_summary_output": 0,
                "_summary_cost": 0.0,
            },
        )
        entry["cost_rub"] = _money(entry["cost_rub"] + _money(cost))

    for user_id, cost, _seconds in stt_user_rows:
        entry = users.setdefault(
            str(user_id),
            {
                "user_id": user_id,
                "messages": 0,
                "conversations": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_rub": 0.0,
                "last_activity": None,
                "_summary_input": 0,
                "_summary_output": 0,
                "_summary_cost": 0.0,
            },
        )
        entry["cost_rub"] = _money(entry["cost_rub"] + _money(cost))

    for day, cost in tts_day_rows:
        key = _date_key(day)
        entry = daily.setdefault(key, {"date": key, "messages": 0, "cost_rub": 0.0})
        entry["cost_rub"] = _money(entry["cost_rub"] + _money(cost))

    for day, cost in stt_day_rows:
        key = _date_key(day)
        entry = daily.setdefault(key, {"date": key, "messages": 0, "cost_rub": 0.0})
        entry["cost_rub"] = _money(entry["cost_rub"] + _money(cost))

    # --- build response rows ------------------------------------------------

    user_email = {}
    user_name = {}
    user_tier = {}
    if users:
        id_list = [u["user_id"] for u in users.values()]
        user_rows = (
            (await session.execute(select(User).where(User.id.in_(id_list)))).scalars().all()
        )
        for u in user_rows:
            user_email[str(u.id)] = u.email
            user_name[str(u.id)] = u.display_name
            user_tier[str(u.id)] = u.tier

    user_list = [
        AnalyticsUser(
            user_id=entry["user_id"],
            email=user_email.get(str(entry["user_id"]), ""),
            display_name=user_name.get(str(entry["user_id"]), ""),
            conversations=entry["conversations"],
            messages=entry["messages"],
            input_tokens=entry["input_tokens"] + entry["_summary_input"],
            output_tokens=entry["output_tokens"] + entry["_summary_output"],
            cost_rub=round(entry["cost_rub"] + entry["_summary_cost"], 4),
            last_activity=entry["last_activity"],
        )
        for entry in users.values()
    ]
    user_list.sort(key=lambda u: (-u.cost_rub, u.display_name, u.email))

    project_list = [
        AnalyticsProject(
            project_id=entry["project_id"],
            name=entry["name"],
            preset_key=entry["preset_key"],
            conversations=entry["conversations"],
            messages=entry["messages"],
            input_tokens=entry["input_tokens"] + entry["_summary_input"],
            output_tokens=entry["output_tokens"] + entry["_summary_output"],
            cost_rub=round(entry["cost_rub"] + entry["_summary_cost"], 4),
        )
        for entry in projects.values()
    ]
    project_list.sort(key=lambda p: (-p.cost_rub, p.name))

    preset_list = [
        AnalyticsPreset(
            preset_key=entry["preset_key"],
            conversations=entry["conversations"],
            messages=entry["messages"],
            input_tokens=entry["input_tokens"] + entry["_summary_input"],
            output_tokens=entry["output_tokens"] + entry["_summary_output"],
            cost_rub=round(entry["cost_rub"] + entry["_summary_cost"], 4),
            avg_cost_per_message=round(
                (entry["cost_rub"] + entry["_summary_cost"]) / entry["messages"], 4
            )
            if entry["messages"]
            else 0.0,
        )
        for entry in presets.values()
    ]
    preset_list.sort(key=lambda p: (-p.cost_rub, p.preset_key or ""))

    model_list = [
        AnalyticsModel(**entry)
        for entry in sorted(models.values(), key=lambda m: (-m["cost_rub"], m["model"]))
    ]

    daily_list = [
        AnalyticsDaily(**entry) for entry in sorted(daily.values(), key=lambda d: d["date"])
    ]

    totals = AnalyticsTotals(
        users=len(user_list),
        conversations=sum(u.conversations for u in user_list),
        messages=sum(u.messages for u in user_list),
        input_tokens=sum(u.input_tokens for u in user_list),
        output_tokens=sum(u.output_tokens for u in user_list),
        cost_rub=round(sum(u.cost_rub for u in user_list), 4),
        by_tier=_by_tier_split(user_list, user_tier),
    )

    return AnalyticsResponse(
        period=AnalyticsPeriod(days=period_days, hours=hours, from_=from_date, to=now),
        totals=totals,
        users=user_list,
        projects=project_list,
        presets=preset_list,
        models=model_list,
        daily=daily_list,
    )
