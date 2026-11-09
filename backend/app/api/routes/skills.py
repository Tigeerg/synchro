from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_app_settings, get_current_user
from app.core.config import Settings
from app.models.user import User
from app.schemas.skills import SkillList, SkillRead
from app.skills.registry import filter_skills_by_tier, load_skills

router = APIRouter(tags=["skills"])


@router.get("/skills", response_model=SkillList)
async def get_skills(
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> SkillList:
    skills = filter_skills_by_tier(load_skills(), settings.allowed_skill_tiers)
    return SkillList(
        items=[
            SkillRead(
                key=skill.key,
                name=skill.name,
                description=skill.description,
                danger=skill.danger,
                input_schema=skill.input_schema,
            )
            for skill in skills
        ]
    )
