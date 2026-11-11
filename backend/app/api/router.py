from fastapi import APIRouter

from app.api.routes import (
    admin,
    agent,
    attachments,
    auth,
    branches,
    capabilities,
    conversations,
    devices,
    export_import,
    flow,
    health,
    image_models,
    models,
    oauth,
    projects,
    provider_profiles,
    search,
    skills,
    speech,
    speech_device,
    speech_stt_tasks,
    tags,
    tool_runs,
    usage,
    user_presets,
    workspace,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(image_models.router)
api_router.include_router(admin.router)
api_router.include_router(agent.router)
api_router.include_router(capabilities.router)
api_router.include_router(auth.router)
api_router.include_router(models.router)
api_router.include_router(attachments.router)
api_router.include_router(branches.router)
api_router.include_router(conversations.router)
api_router.include_router(flow.router)
api_router.include_router(oauth.router)
api_router.include_router(projects.router)
api_router.include_router(provider_profiles.router)
api_router.include_router(tags.router)
api_router.include_router(search.router)
api_router.include_router(speech.router)
api_router.include_router(speech_device.router)
api_router.include_router(speech_stt_tasks.router)
api_router.include_router(usage.router)
api_router.include_router(devices.router)
api_router.include_router(export_import.router)
api_router.include_router(skills.router)
api_router.include_router(tool_runs.router)
api_router.include_router(user_presets.router)
api_router.include_router(workspace.router)
