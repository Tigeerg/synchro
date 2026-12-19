"""Synchro backend services package.

Public service exports are resolved lazily (PEP 562): importing one pure module
such as ``app.services.spreadsheet`` must not pull in FastAPI, SQLAlchemy and the
whole API service graph. Worker subprocesses (spreadsheet/document/extract) start
per request, so an eager package import here added several seconds to every parse.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_LAZY_IMPORTS: dict[str, str] = {
    "AuthenticationError": "app.services.errors",
    "ChatEvent": "app.services.chat",
    "ConflictError": "app.services.errors",
    "ForbiddenError": "app.services.errors",
    "NotFoundError": "app.services.errors",
    "PreparedChat": "app.services.chat",
    "SecretsUnavailableError": "app.services.errors",
    "ServiceError": "app.services.errors",
    "ValidationError": "app.services.errors",
    "attach_tag": "app.services.conversations",
    "create_conversation": "app.services.conversations",
    "create_device": "app.services.devices",
    "create_profile": "app.services.provider_profiles",
    "create_project": "app.services.projects",
    "create_tag": "app.services.conversations",
    "delete_conversation": "app.services.conversations",
    "delete_profile": "app.services.provider_profiles",
    "delete_project": "app.services.projects",
    "delete_tag": "app.services.conversations",
    "detach_tag": "app.services.conversations",
    "get_owned_conversation": "app.services.conversations",
    "get_owned_project": "app.services.projects",
    "get_project_detail": "app.services.projects",
    "list_conversations": "app.services.conversations",
    "list_devices": "app.services.devices",
    "list_messages": "app.services.messages",
    "list_profiles": "app.services.provider_profiles",
    "list_projects": "app.services.projects",
    "list_tags": "app.services.conversations",
    "login_user": "app.services.auth",
    "logout_user": "app.services.auth",
    "prepare_chat": "app.services.chat",
    "read_conversation": "app.services.conversations",
    "read_profile": "app.services.provider_profiles",
    "refresh_tokens": "app.services.auth",
    "register_user": "app.services.auth",
    "revoke_device": "app.services.devices",
    "search_messages": "app.services.search",
    "set_summary": "app.services.conversations",
    "stream_reply": "app.services.chat",
    "total_message_count": "app.services.messages",
    "update_conversation": "app.services.conversations",
    "update_profile": "app.services.provider_profiles",
    "update_project": "app.services.projects",
    "update_tag": "app.services.conversations",
    "usage_summary": "app.services.usage",
    "user_to_read": "app.services.auth",
}

__all__ = sorted(_LAZY_IMPORTS)


def __getattr__(name: str) -> Any:
    module_name = _LAZY_IMPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module_name), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_IMPORTS))
