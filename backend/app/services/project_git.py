from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from anyio import to_thread
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.project import Project
from app.models.workspace import WorkspaceFile
from app.services.workspace import current_version_condition, resolve_file_path

# Git subcommands the project mirror may run (no shell, allowlist only).
ALLOWED_GIT_SUBCOMMANDS = frozenset(
    {
        "status",
        "diff",
        "log",
        "add",
        "commit",
        "init",
        "rev-parse",
        "ls-files",
        "show",
        "branch",
        "remote",
        "config",
        "fetch",
        "pull",
        "push",
    }
)
GIT_TIMEOUT_SECONDS = 30
# Skip very large files from the mirror so the repo stays reasonable.
MAX_MIRROR_FILE_BYTES = 5 * 1024 * 1024
MAX_MIRROR_FILES = 2000


def mirror_dir(settings: Settings, project: Project) -> Path:
    """The git working directory for a project's content mirror."""
    return Path(settings.workspace_dir) / str(project.user_id) / str(project.id) / "_git"


def _git_subcommand(args: list[str]) -> str | None:
    skip_next = False
    for item in args:
        if skip_next:
            skip_next = False
            continue
        if item in {"-c", "-C", "--git-dir", "--work-tree"}:
            skip_next = True
            continue
        if item.startswith("-"):
            continue
        return item
    return None


def run_git(
    repo: Path,
    args: list[str],
    timeout: int = GIT_TIMEOUT_SECONDS,
    env_extra: dict[str, str] | None = None,
) -> dict:
    """Run an allowlisted git command in ``repo`` (no shell)."""
    if not args or _git_subcommand(args) not in ALLOWED_GIT_SUBCOMMANDS:
        return {"status": "failed", "error": "git subcommand not allowed"}
    repo.mkdir(parents=True, exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", str(repo.parent)),
        "GIT_TERMINAL_PROMPT": "0",
        "LANG": "C.UTF-8",
    }
    if env_extra:
        env.update(env_extra)
    command = [
        "git",
        "-c",
        "user.email=synchro@local",
        "-c",
        "user.name=Synchro",
        "-c",
        "safe.directory=*",
        *args,
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=str(repo),
            env=env,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return {"status": "failed", "error": "git не установлен"}
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "exit_code": None, "stdout": "", "stderr": "таймаут git"}
    return {
        "status": "ok" if completed.returncode == 0 else "failed",
        "exit_code": completed.returncode,
        "stdout": completed.stdout.decode("utf-8", "replace")[:32_000],
        "stderr": completed.stderr.decode("utf-8", "replace")[:16_000],
    }


def _clear_worktree(repo: Path) -> None:
    if not repo.exists():
        return
    for item in repo.iterdir():
        if item.name == ".git":
            continue
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)


def _write_tree(repo: Path, files: list[tuple[str, bytes]]) -> int:
    """Replace the worktree contents with ``files`` (runs in a worker thread)."""
    repo.mkdir(parents=True, exist_ok=True)
    _clear_worktree(repo)
    written = 0
    for rel, data in files:
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        written += 1
    return written


async def run_git_async(
    repo: Path,
    args: list[str],
    timeout_seconds: int = GIT_TIMEOUT_SECONDS,
    env_extra: dict[str, str] | None = None,
) -> dict:
    """Run git off the event loop so a slow repository never blocks the worker."""
    return await to_thread.run_sync(lambda: run_git(repo, args, timeout_seconds, env_extra))


async def materialize(session: AsyncSession, settings: Settings, project: Project) -> dict:
    """Copy the project's logical file tree into the git mirror directory."""
    repo = mirror_dir(settings, project)
    rows = (
        await session.scalars(
            select(WorkspaceFile)
            .where(
                WorkspaceFile.project_id == project.id,
                current_version_condition(),
            )
            .order_by(WorkspaceFile.path)
        )
    ).all()
    files: list[tuple[str, bytes]] = []
    skipped = 0
    for row in rows:
        if len(files) >= MAX_MIRROR_FILES:
            skipped += 1
            continue
        if row.size_bytes > MAX_MIRROR_FILE_BYTES:
            skipped += 1
            continue
        rel = row.path or row.name
        if (
            not rel
            or rel.startswith("/")
            or ".." in Path(rel).parts
            or ":" in rel
            or Path(rel).is_absolute()
        ):
            skipped += 1
            continue
        try:
            data = await to_thread.run_sync(resolve_file_path(settings, row).read_bytes)
        except OSError:
            skipped += 1
            continue
        files.append((rel, data))
    written = await to_thread.run_sync(_write_tree, repo, files)
    return {"repo": repo, "written": written, "skipped": skipped}


async def ensure_repo(session: AsyncSession, settings: Settings, project: Project) -> Path:
    repo = mirror_dir(settings, project)
    if not (repo / ".git").exists():
        result = await run_git_async(repo, ["init"])
        if result.get("status") != "ok":
            raise RuntimeError(result.get("error") or result.get("stderr") or "git init failed")
    return repo


async def project_git_status(session: AsyncSession, settings: Settings, project: Project) -> dict:
    repo = await ensure_repo(session, settings, project)
    info = await materialize(session, settings, project)
    status = await run_git_async(repo, ["status", "--short"])
    return {
        "status": status.get("status"),
        "files": status.get("stdout", ""),
        "written": info["written"],
        "skipped": info["skipped"],
        "initialized": True,
    }


async def project_git_log(
    session: AsyncSession, settings: Settings, project: Project, limit: int = 20
) -> list[dict]:
    repo = await ensure_repo(session, settings, project)
    result = await run_git_async(
        repo,
        [
            "log",
            f"-n{max(1, min(limit, 100))}",
            "--pretty=format:%H%x1f%an%x1f%ad%x1f%s",
            "--date=iso",
        ],
    )
    if result.get("status") != "ok":
        return []
    entries: list[dict] = []
    for line in (result.get("stdout") or "").splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            entries.append(
                {"sha": parts[0], "author": parts[1], "date": parts[2], "subject": parts[3]}
            )
    return entries


ALLOWED_REMOTE_HOSTS = frozenset({"github.com"})


def _normalize_remote(url: str) -> tuple[str, str]:
    """Validate an https GitHub remote URL; return (normalized_url, provider)."""
    from urllib.parse import urlparse

    parsed = urlparse((url or "").strip())
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("remote must be an https URL")
    if parsed.hostname.lower() not in ALLOWED_REMOTE_HOSTS:
        raise ValueError("только github.com поддерживается")
    if parsed.username or parsed.password:
        raise ValueError("не встраивайте логин/токен в URL")
    path = parsed.path if parsed.path.endswith(".git") else f"{parsed.path}.git"
    if path in {".git", "/.git"}:
        raise ValueError("укажите репозиторий в URL")
    return f"https://{parsed.hostname.lower()}{path}", "github"


async def connect_remote(
    session: AsyncSession,
    settings: Settings,
    project: Project,
    url: str,
    token: str,
) -> dict:
    """Save an optional GitHub remote and its encrypted token on the project."""
    from app.core.secrets import encrypt_secret
    from app.services.errors import ValidationError

    try:
        normalized, provider = _normalize_remote(url)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if not (token or "").strip():
        raise ValidationError("нужен токен доступа GitHub")
    project.git_remote_url = normalized
    project.git_provider = provider
    project.git_token_encrypted = encrypt_secret(token.strip(), settings.secrets_key)
    await session.commit()
    return remote_info(project)


async def disconnect_remote(session: AsyncSession, project: Project) -> dict:
    project.git_remote_url = None
    project.git_provider = None
    project.git_token_encrypted = None
    await session.commit()
    return remote_info(project)


def remote_info(project: Project) -> dict:
    """Public remote info (never includes the token)."""
    return {
        "connected": bool(project.git_remote_url),
        "url": project.git_remote_url,
        "provider": project.git_provider,
    }


def _auth_env(remote_url: str, token: str) -> dict[str, str]:
    """Auth via env-based git config so the token never appears in argv."""
    import base64

    auth = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"http.{remote_url}/.extraheader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {auth}",
    }


async def project_git_push(
    session: AsyncSession,
    settings: Settings,
    project: Project,
    message: str = "synchro sync",
) -> dict:
    """Commit the project mirror (if needed) and push it to the connected remote."""
    from app.core.secrets import decrypt_secret
    from app.services.errors import ValidationError

    if not project.git_remote_url or not project.git_token_encrypted:
        raise ValidationError("GitHub не подключён для этого проекта")
    token = decrypt_secret(project.git_token_encrypted, settings.secrets_key)
    if not token:
        raise ValidationError("токен GitHub недоступен")
    repo = await ensure_repo(session, settings, project)
    commit = await project_git_commit(session, settings, project, message)
    if commit.get("status") != "ok":
        return commit
    await run_git_async(repo, ["remote", "remove", "origin"])
    add_remote = await run_git_async(repo, ["remote", "add", "origin", project.git_remote_url])
    if add_remote.get("status") != "ok":
        return {"status": "failed", "error": add_remote.get("stderr") or "remote add failed"}
    pushed = await run_git_async(
        repo,
        ["push", "origin", "HEAD"],
        timeout_seconds=60,
        env_extra=_auth_env(project.git_remote_url, token),
    )
    if pushed.get("status") != "ok":
        return {
            "status": "failed",
            "error": (pushed.get("stderr") or pushed.get("stdout") or "git push failed")[:4_000],
        }
    return {"status": "ok", "output": (pushed.get("stdout") or "").strip()[:4_000]}


async def project_git_commit(
    session: AsyncSession, settings: Settings, project: Project, message: str
) -> dict:
    message = (message or "").strip()
    if not message:
        return {"status": "failed", "error": "message is required"}
    repo = await ensure_repo(session, settings, project)
    info = await materialize(session, settings, project)
    add = await run_git_async(repo, ["add", "-A"])
    if add.get("status") != "ok":
        return {"status": "failed", "error": add.get("stderr") or "git add failed"}
    commit = await run_git_async(repo, ["commit", "-m", message[:200]])
    out = ((commit.get("stdout") or "") + (commit.get("stderr") or "")).strip()
    if commit.get("status") != "ok" and "nothing to commit" not in out:
        return {"status": "failed", "error": out or "git commit failed"}
    return {
        "status": "ok",
        "committed": commit.get("status") == "ok",
        "written": info["written"],
        "output": out[:4_000],
    }
