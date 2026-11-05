from fastapi import APIRouter

from app.api.routes import api_keys, auth, chat, health, models, users

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(chat.router)
api_router.include_router(models.router)
api_router.include_router(api_keys.router)
