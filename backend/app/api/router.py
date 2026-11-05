from fastapi import APIRouter

from app.api.routes import (
    auth,
    conversations,
    devices,
    health,
    models,
    projects,
    search,
    tags,
    usage,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(models.router)
api_router.include_router(conversations.router)
api_router.include_router(projects.router)
api_router.include_router(tags.router)
api_router.include_router(search.router)
api_router.include_router(usage.router)
api_router.include_router(devices.router)
