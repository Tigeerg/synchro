from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select

from app.api.deps import CurrentUser, DbDep
from app.core.security import generate_api_key
from app.models.api_key import ApiKey
from app.models.audit import AuditLog
from app.schemas.api_key import ApiKeyCreate, ApiKeyCreated, ApiKeyOut

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


@router.get("", response_model=list[ApiKeyOut])
async def list_keys(user: CurrentUser, db: DbDep):
    result = await db.execute(
        select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.created_at.desc())
    )
    return result.scalars().all()


@router.post("", response_model=ApiKeyCreated, status_code=201)
async def create_key(body: ApiKeyCreate, request: Request, user: CurrentUser, db: DbDep):
    raw, key_hash = generate_api_key()
    key = ApiKey(user_id=user.id, name=body.name, key_hash=key_hash, key_prefix=raw[:12])
    db.add(key)
    await db.flush()
    db.add(
        AuditLog(
            user_id=user.id,
            action="api_key_created",
            detail=f"name={body.name}",
            ip=request.client.host if request.client else None,
        )
    )
    await db.commit()
    await db.refresh(key)

    return ApiKeyCreated(
        id=key.id,
        name=key.name,
        key_prefix=key.key_prefix,
        daily_request_limit=key.daily_request_limit,
        daily_token_limit=key.daily_token_limit,
        is_revoked=key.is_revoked,
        last_used_at=key.last_used_at,
        created_at=key.created_at,
        key=raw,
    )


@router.delete("/{key_id}", status_code=204)
async def revoke_key(key_id: int, user: CurrentUser, db: DbDep):
    key = await db.get(ApiKey, key_id)
    if key is None or key.user_id != user.id:
        raise HTTPException(404, "Ключ не найден")
    key.is_revoked = True
    await db.commit()
    return None
