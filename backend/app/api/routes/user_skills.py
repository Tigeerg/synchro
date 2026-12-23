from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_provider, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.user_skills import (
    SkillEvalRequest,
    SkillEvalResult,
    UserSkillCreate,
    UserSkillImport,
    UserSkillList,
    UserSkillRead,
    UserSkillSummaryList,
    UserSkillUpdate,
)
from app.services.agents import push_to_user_devices
from app.services.ai.base import ChatProvider
from app.services.quotas import check_quota
from app.services.skill_eval import evaluate_user_skill
from app.services.user_skills import (
    build_skill_diff,
    create_user_skill,
    delete_user_skill,
    get_owned_user_skill,
    get_user_skill,
    import_skill_md,
    list_user_skills,
    list_user_skills_summary,
    update_user_skill,
)

router = APIRouter(tags=["user-skills"])


async def _notify_skill_changed(request: Request, session: AsyncSession, user: User) -> None:
    """Best-effort push to the user's online devices; never fails the request."""
    try:
        await push_to_user_devices(
            session, user.id, request.app.state.agent_connections, {"type": "skills_changed"}
        )
    except Exception:  # noqa: BLE001 - notification is best-effort
        pass


@router.get("/user-skills", response_model=UserSkillList)
async def get_user_skills(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserSkillList:
    return UserSkillList(items=await list_user_skills(session, user))


@router.get("/user-skills/summary", response_model=UserSkillSummaryList)
async def get_user_skills_summary(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserSkillSummaryList:
    return UserSkillSummaryList(items=await list_user_skills_summary(session, user.id))


@router.get("/user-skills/diff")
async def get_user_skills_diff(
    since: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    return await build_skill_diff(session, user.id, since)


@router.post("/user-skills", response_model=UserSkillRead, status_code=201)
async def post_user_skill(
    payload: UserSkillCreate,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserSkillRead:
    result = await create_user_skill(session, user, payload)
    await _notify_skill_changed(request, session, user)
    return result


@router.post("/user-skills/import", response_model=UserSkillRead, status_code=201)
async def post_user_skill_import(
    payload: UserSkillImport,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserSkillRead:
    result = await import_skill_md(
        session,
        user,
        source=payload.source,
        text=payload.text,
        github_url=payload.github_url,
        name=payload.name,
        resources=payload.resources,
    )
    await _notify_skill_changed(request, session, user)
    return result


@router.get("/user-skills/{skill_id}", response_model=UserSkillRead)
async def get_single_user_skill(
    skill_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserSkillRead:
    return await get_user_skill(session, user, skill_id)


@router.patch("/user-skills/{skill_id}", response_model=UserSkillRead)
async def patch_user_skill(
    skill_id: uuid.UUID,
    payload: UserSkillUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserSkillRead:
    result = await update_user_skill(session, user, skill_id, payload)
    await _notify_skill_changed(request, session, user)
    return result


@router.post("/user-skills/{skill_id}/eval", response_model=SkillEvalResult)
async def post_user_skill_eval(
    skill_id: uuid.UUID,
    payload: SkillEvalRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    provider: ChatProvider = Depends(get_provider),
) -> SkillEvalResult:
    """Compare answers with vs without this skill on the user's test prompts."""
    await check_quota(session, user.id, settings)
    skill = await get_owned_user_skill(session, user, skill_id)
    return await evaluate_user_skill(
        session,
        provider,
        settings,
        user,
        skill,
        payload.cases,
        instruction_body=payload.instruction_body,
        resources=payload.resources,
    )


@router.delete("/user-skills/{skill_id}", status_code=204)
async def remove_user_skill(
    skill_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await delete_user_skill(session, user, skill_id)
    await _notify_skill_changed(request, session, user)
