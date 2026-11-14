from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_session
from app.models.user import User
from app.schemas.user_skills import (
    UserSkillCreate,
    UserSkillImport,
    UserSkillList,
    UserSkillRead,
    UserSkillUpdate,
)
from app.services.user_skills import (
    create_user_skill,
    delete_user_skill,
    get_user_skill,
    import_skill_md,
    list_user_skills,
    update_user_skill,
)

router = APIRouter(tags=["user-skills"])


@router.get("/user-skills", response_model=UserSkillList)
async def get_user_skills(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserSkillList:
    return UserSkillList(items=await list_user_skills(session, user))


@router.post("/user-skills", response_model=UserSkillRead, status_code=201)
async def post_user_skill(
    payload: UserSkillCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserSkillRead:
    return await create_user_skill(session, user, payload)


@router.post("/user-skills/import", response_model=UserSkillRead, status_code=201)
async def post_user_skill_import(
    payload: UserSkillImport,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserSkillRead:
    return await import_skill_md(
        session,
        user,
        source=payload.source,
        text=payload.text,
        github_url=payload.github_url,
        name=payload.name,
    )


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
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserSkillRead:
    return await update_user_skill(session, user, skill_id, payload)


@router.delete("/user-skills/{skill_id}", status_code=204)
async def remove_user_skill(
    skill_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await delete_user_skill(session, user, skill_id)
