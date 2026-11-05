from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.models.user import User
from app.schemas.skills import SkillList, SkillRead
from app.skills.registry import load_skills

router = APIRouter(tags=["skills"])


@router.get("/skills", response_model=SkillList)
async def get_skills(user: User = Depends(get_current_user)) -> SkillList:
    return SkillList(
        items=[
            SkillRead(
                key=skill.key,
                name=skill.name,
                description=skill.description,
                danger=skill.danger,
                input_schema=skill.input_schema,
            )
            for skill in load_skills()
        ]
    )
