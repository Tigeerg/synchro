from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Conversation, Message
from app.models.project import Project
from app.models.user import User
from app.schemas.analytics import (
    AnalyticsDaily,
    AnalyticsModel,
    AnalyticsPeriod,
    AnalyticsPreset,
    AnalyticsProject,
    AnalyticsResponse,
    AnalyticsTotals,
    AnalyticsUser,
)

_NONE_PRESET = "none"
_UNKNOWN_MODEL = "unknown"


def _num(value) -> int:
    return int(value or 0)


def _money(value) -> float:
    return round(float(value or 0), 4)


def _date_key(value) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


async def get_analytics(
    session: AsyncSession, days: int, now: datetime | None = None
) -> AnalyticsResponse:
    now = now or datetime.now(UTC)
    from_date = now - timedelta(days=days)

    preset_expr = func.coalesce(Conversation.preset_key, Project.preset_key, _NONE_PRESET)

    # --- messages: input/output/cost/model/created_at -------------------------

    msg_user_rows = (
        await session.execute(
            select(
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
            .group_by(Conversation.user_id)
        )
    ).all()

    msg_project_rows = (
        await session.execute(
            select(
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
            .group_by(Conversation.project_id, Project.name, Project.preset_key)
        )
    ).all()

    msg_preset_rows = (
        await session.execute(
            select(
                preset_expr,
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
            .group_by(preset_expr)
        )
    ).all()

    msg_model_rows = (
        await session.execute(
            select(
                func.coalesce(Message.model, _UNKNOWN_MODEL),
                func.count(Message.id),
                func.coalesce(func.sum(Message.input_tokens), 0),
                func.coalesce(func.sum(Message.output_tokens), 0),
                func.coalesce(func.sum(Message.cost_rub), 0),
            )
            .where(Message.created_at >= from_date)
            .group_by(func.coalesce(Message.model, _UNKNOWN_MODEL))
        )
    ).all()

    msg_day_rows = (
        await session.execute(
            select(
                func.date(Message.created_at),
                func.count(Message.id),
                func.coalesce(func.sum(Message.cost_rub), 0),
            )
            .where(Message.created_at >= from_date)
            .group_by(func.date(Message.created_at))
        )
    ).all()

    # --- memory: conversations.summary_* -------------------------------------

    summary_user_rows = (
        await session.execute(
            select(
                Conversation.user_id,
                func.coalesce(func.sum(Conversation.summary_input_tokens), 0),
                func.coalesce(func.sum(Conversation.summary_output_tokens), 0),
                func.coalesce(func.sum(Conversation.summary_cost_rub), 0),
            )
            .where(Conversation.updated_at >= from_date)
            .group_by(Conversation.user_id)
        )
    ).all()

    summary_project_rows = (
        await session.execute(
            select(
                Conversation.project_id,
                Project.name,
                Project.preset_key,
                func.coalesce(func.sum(Conversation.summary_input_tokens), 0),
                func.coalesce(func.sum(Conversation.summary_output_tokens), 0),
                func.coalesce(func.sum(Conversation.summary_cost_rub), 0),
            )
            .outerjoin(Project, Project.id == Conversation.project_id)
            .where(Conversation.updated_at >= from_date)
            .group_by(Conversation.project_id, Project.name, Project.preset_key)
        )
    ).all()

    summary_preset_rows = (
        await session.execute(
            select(
                preset_expr,
                func.coalesce(func.sum(Conversation.summary_input_tokens), 0),
                func.coalesce(func.sum(Conversation.summary_output_tokens), 0),
                func.coalesce(func.sum(Conversation.summary_cost_rub), 0),
            )
            .outerjoin(Project, Project.id == Conversation.project_id)
            .where(Conversation.updated_at >= from_date)
            .group_by(preset_expr)
        )
    ).all()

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
    for preset_key, messages, conversations, inp, out, cost in msg_preset_rows:
        presets[str(preset_key)] = {
            "preset_key": str(preset_key),
            "messages": _num(messages),
            "conversations": _num(conversations),
            "input_tokens": _num(inp),
            "output_tokens": _num(out),
            "cost_rub": _money(cost),
            "_summary_input": 0,
            "_summary_output": 0,
            "_summary_cost": 0.0,
        }
    for preset_key, inp, out, cost in summary_preset_rows:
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
        str(model): {
            "model": str(model),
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

    # --- build response rows ------------------------------------------------

    user_email = {}
    user_name = {}
    if users:
        id_list = [u["user_id"] for u in users.values()]
        user_rows = (
            (await session.execute(select(User).where(User.id.in_(id_list)))).scalars().all()
        )
        for u in user_rows:
            user_email[str(u.id)] = u.email
            user_name[str(u.id)] = u.display_name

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
    preset_list.sort(key=lambda p: (-p.cost_rub, p.preset_key))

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
    )

    return AnalyticsResponse(
        period=AnalyticsPeriod(days=days, from_=from_date, to=now),
        totals=totals,
        users=user_list,
        projects=project_list,
        presets=preset_list,
        models=model_list,
        daily=daily_list,
    )
