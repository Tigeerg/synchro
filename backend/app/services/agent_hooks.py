"""User-defined project hooks (pre_tool, post_tool, stop).

Hooks live in the project workspace file ``.synchro/hooks.json`` and run
allowlisted commands (``pytest``, ``python -m compileall -q .``, ``npm test``,
``npm run build``, ``git``) in the chat's sandbox workspace — the same isolated
runner that executes ``run_project_tests``/``git_status``. There is no shell:
the command is an argv array validated by ``validate_workspace_command``.

Contract (documented in docs/03-architecture/architecture.md):
  * ``pre_tool`` runs before a matching skill; ``on_failure=block`` cancels the
    skill call with a clear tool error.
  * ``post_tool`` runs after a successful matching skill; a failure is returned
    to the model as a warning (the tool itself already ran and cannot be undone).
  * ``stop`` runs before the final answer is accepted; ``on_failure=block`` asks
    the model to fix the problem via tools and answer again (bounded retries).
"""

from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.workspace import WorkspaceFile

logger = logging.getLogger(__name__)

HOOKS_PATH = ".synchro/hooks.json"
MAX_HOOKS = 16
MAX_CONFIG_BYTES = 16_000
MAX_COMMAND_ARGS = 16
MAX_COMMAND_CHARS = 500
HOOK_EVENTS = frozenset({"pre_tool", "post_tool", "stop"})
HOOK_ON_FAILURE = frozenset({"block", "warn"})
DEFAULT_TIMEOUT_SECONDS = 10
MAX_TIMEOUT_SECONDS = 30
MAX_OUTPUT_CHARS = 2000


class HookConfigError(ValueError):
    """Raised when .synchro/hooks.json is structurally invalid."""


@dataclass(frozen=True)
class HookSpec:
    name: str
    event: str
    matcher: tuple[str, ...]
    command: tuple[str, ...]
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    on_failure: str = "block"


@dataclass(frozen=True)
class HooksConfig:
    hooks: tuple[HookSpec, ...] = ()
    error: str | None = None

    def matching(self, event: str, skill_key: str = "") -> list[HookSpec]:
        if event not in {"pre_tool", "post_tool"}:
            return [hook for hook in self.hooks if hook.event == event]
        matched: list[HookSpec] = []
        for hook in self.hooks:
            if hook.event != event:
                continue
            if any(fnmatch.fnmatchcase(skill_key, pattern) for pattern in hook.matcher):
                matched.append(hook)
        return matched


@dataclass(frozen=True)
class HookResult:
    hook: HookSpec
    ok: bool
    status: str
    exit_code: int | None = None
    output: str = ""
    duration_ms: int = 0

    @property
    def summary(self) -> str:
        state = "ok" if self.ok else "ошибка"
        head = self.output.splitlines()[0].strip() if self.output.strip() else ""
        suffix = f": {head[:180]}" if head else ""
        return f"хук «{self.hook.name}» ({self.hook.event}) — {state}{suffix}"[:300]

    @property
    def failure_text(self) -> str:
        body = self.output.strip()
        if len(body) > 600:
            body = body[:600] + "…"
        return f"хук «{self.hook.name}» ({self.hook.event}): {body or self.status}"


def parse_hooks_payload(data: Any) -> HooksConfig:
    """Validate a parsed .synchro/hooks.json document."""
    from app.services.code_sandbox import validate_workspace_command

    if not isinstance(data, dict):
        raise HookConfigError("ожидался JSON-объект с полем hooks")
    raw_hooks = data.get("hooks")
    if raw_hooks is None:
        raw_hooks = []
    if not isinstance(raw_hooks, list):
        raise HookConfigError("поле hooks должно быть массивом")
    if len(raw_hooks) > MAX_HOOKS:
        raise HookConfigError(f"не более {MAX_HOOKS} хуков")
    specs: list[HookSpec] = []
    names: set[str] = set()
    for index, raw in enumerate(raw_hooks, start=1):
        if not isinstance(raw, dict):
            raise HookConfigError(f"хук {index}: ожидается объект")
        event = raw.get("event")
        if not isinstance(event, str) or event not in HOOK_EVENTS:
            raise HookConfigError(f"хук {index}: event должен быть pre_tool, post_tool или stop")
        raw_name = raw.get("name")
        name = str(raw_name).strip()[:60] if raw_name is not None else ""
        if not name:
            name = f"hook-{index}"
        if name in names:
            raise HookConfigError(f"хук {index}: имя «{name}» повторяется")
        names.add(name)

        matcher_raw = raw.get("matcher", raw.get("match"))
        if event == "stop":
            matcher: tuple[str, ...] = ()
        else:
            if matcher_raw is None:
                matcher = ("*",)
            elif isinstance(matcher_raw, str):
                matcher = (matcher_raw.strip(),)
            elif isinstance(matcher_raw, list) and all(
                isinstance(item, str) and item.strip() for item in matcher_raw
            ):
                matcher = tuple(item.strip() for item in matcher_raw)
            else:
                raise HookConfigError(f"хук {index}: matcher — строка или массив непустых строк")
            if not matcher or any(not item for item in matcher):
                raise HookConfigError(f"хук {index}: matcher не может быть пустым")
            if any(len(item) > 100 for item in matcher):
                raise HookConfigError(f"хук {index}: matcher слишком длинный")

        command_raw = raw.get("command")
        if (
            not isinstance(command_raw, list)
            or not command_raw
            or not all(isinstance(item, str) for item in command_raw)
        ):
            raise HookConfigError(
                f'хук {index}: command должен быть массивом строк (например ["pytest", "-q"])'
            )
        if (
            len(command_raw) > MAX_COMMAND_ARGS
            or sum(len(item) for item in command_raw) > MAX_COMMAND_CHARS
        ):
            raise HookConfigError(f"хук {index}: команда слишком длинная")
        command = tuple(command_raw)
        command_error = validate_workspace_command(list(command))
        if command_error:
            raise HookConfigError(f"хук {index}: команда не разрешена ({command_error})")

        timeout_raw = raw.get("timeout_seconds", raw.get("timeout", DEFAULT_TIMEOUT_SECONDS))
        if isinstance(timeout_raw, bool) or not isinstance(timeout_raw, int):
            raise HookConfigError(f"хук {index}: timeout_seconds должен быть целым числом")
        if not 1 <= timeout_raw <= MAX_TIMEOUT_SECONDS:
            raise HookConfigError(
                f"хук {index}: timeout_seconds должен быть от 1 до {MAX_TIMEOUT_SECONDS}"
            )
        default_on_failure = "warn" if event == "post_tool" else "block"
        on_failure = raw.get("on_failure", default_on_failure)
        if on_failure not in HOOK_ON_FAILURE:
            raise HookConfigError(f"хук {index}: on_failure должен быть block или warn")
        if event == "post_tool" and on_failure == "block":
            raise HookConfigError(
                f"хук {index}: post_tool не может блокировать уже выполненный "
                "инструмент — используйте on_failure=warn"
            )
        specs.append(
            HookSpec(
                name=name,
                event=event,
                matcher=matcher,
                command=command,
                timeout_seconds=timeout_raw,
                on_failure=str(on_failure),
            )
        )
    return HooksConfig(tuple(specs))


async def load_project_hooks(
    session: AsyncSession,
    conversation: object,
    settings: Settings | None,
) -> HooksConfig:
    """Load and validate the conversation project's .synchro/hooks.json.

    Missing project/file means "no hooks". Invalid JSON or schema is returned as
    ``HooksConfig(error=...)`` so hook errors never break the chat turn.
    """
    project_id = getattr(conversation, "project_id", None)
    if project_id is None:
        return HooksConfig()
    from app.core.config import get_settings
    from app.services.workspace import current_version_condition, resolve_file_path

    resolved = settings or get_settings()
    try:
        row = await session.scalar(
            select(WorkspaceFile).where(
                WorkspaceFile.project_id == project_id,
                WorkspaceFile.user_id == getattr(conversation, "user_id", None),
                WorkspaceFile.path == HOOKS_PATH,
                current_version_condition(),
            )
        )
    except Exception:  # noqa: BLE001 - hooks must never break the chat
        logger.warning("agent_hooks_lookup_failed", exc_info=True)
        return HooksConfig(error="не удалось проверить файл хуков")
    if row is None:
        return HooksConfig()
    if int(row.size_bytes or 0) > MAX_CONFIG_BYTES:
        return HooksConfig(error=f"{HOOKS_PATH} больше {MAX_CONFIG_BYTES} байт")
    try:
        disk = Path(resolve_file_path(resolved, row))
        raw = await asyncio.to_thread(disk.read_bytes)
    except OSError:
        return HooksConfig(error=f"файл {HOOKS_PATH} не найден на диске")
    if len(raw) > MAX_CONFIG_BYTES:
        return HooksConfig(error=f"{HOOKS_PATH} больше {MAX_CONFIG_BYTES} байт")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return HooksConfig(error=f"некорректный JSON в {HOOKS_PATH}: {exc}")
    try:
        return parse_hooks_payload(data)
    except HookConfigError as exc:
        return HooksConfig(error=str(exc))


def hooks_to_payload(config: HooksConfig) -> dict[str, Any]:
    """Canonical JSON payload for GET/PUT /projects/{id}/hooks."""
    items: list[dict[str, Any]] = []
    for hook in config.hooks:
        item: dict[str, Any] = {"name": hook.name, "event": hook.event}
        if hook.event != "stop":
            item["matcher"] = list(hook.matcher) if len(hook.matcher) > 1 else hook.matcher[0]
        item["command"] = list(hook.command)
        item["timeout_seconds"] = hook.timeout_seconds
        item["on_failure"] = hook.on_failure
        items.append(item)
    return {"hooks": items}


async def read_project_hooks(
    session: AsyncSession,
    project: Any,
    settings: Settings | None,
) -> HooksConfig:
    """Load the project's hooks as a conversation-less view for the API."""
    from types import SimpleNamespace

    probe = SimpleNamespace(project_id=project.id, user_id=project.user_id)
    return await load_project_hooks(session, probe, settings)


async def save_project_hooks(
    session: AsyncSession,
    user: Any,
    project: Any,
    payload: Any,
    settings: Settings,
) -> HooksConfig:
    """Validate hooks payload and store it as .synchro/hooks.json (new version)."""
    from app.services.file_versions import _BytesStream
    from app.services.workspace import (
        create_file,
        create_file_version,
        current_version_condition,
    )

    config = parse_hooks_payload(payload)
    text = json.dumps(hooks_to_payload(config), ensure_ascii=False, indent=2)
    data = (text + "\n").encode("utf-8")
    row = await session.scalar(
        select(WorkspaceFile).where(
            WorkspaceFile.project_id == project.id,
            WorkspaceFile.user_id == user.id,
            WorkspaceFile.path == HOOKS_PATH,
            current_version_condition(),
        )
    )
    if row is not None:
        await create_file_version(
            session,
            user,
            project,
            settings,
            row,
            _BytesStream(data),
            "application/json",
        )
    else:
        await create_file(
            session,
            user,
            project,
            settings,
            _BytesStream(data),
            "hooks.json",
            "application/json",
            ".synchro",
        )
    return config


async def execute_hook(
    conversation: object,
    hook: HookSpec,
    settings: Settings | None,
) -> HookResult:
    """Run one hook command in the chat's sandbox workspace."""
    from app.core.config import get_settings
    from app.services.code_sandbox import run_workspace_command

    resolved = settings or get_settings()
    workspace = str(getattr(conversation, "id", ""))
    started = time.perf_counter()
    result = await asyncio.to_thread(
        run_workspace_command,
        workspace,
        list(hook.command),
        runner_url=resolved.sandbox_url or "",
        timeout_seconds=hook.timeout_seconds,
    )
    duration_ms = int((time.perf_counter() - started) * 1000)
    status = str(result.get("status") or "failed")
    ok = status == "ok"
    parts = [
        str(result.get("stdout") or "").strip(),
        str(result.get("stderr") or "").strip(),
    ]
    output = "\n".join(part for part in parts if part).strip()
    if not output:
        output = str(result.get("error") or ("таймаут" if status == "timeout" else ""))
    if len(output) > MAX_OUTPUT_CHARS:
        output = output[: MAX_OUTPUT_CHARS - 1] + "…"
    exit_code = result.get("exit_code")
    return HookResult(
        hook=hook,
        ok=ok,
        status=status,
        exit_code=exit_code if isinstance(exit_code, int) else None,
        output=output,
        duration_ms=duration_ms,
    )
