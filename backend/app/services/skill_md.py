from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
import yaml

# SSRF-safe GitHub allowlist for fetching a remote SKILL.md (S2). Raw content
# hosts and the main site are the only hosts we will ever follow.
_ALLOWED_HOSTS = frozenset({"github.com", "raw.githubusercontent.com"})
_MAX_BYTES = 512 * 1024
_MAX_REDIRECTS = 3
_DEFAULT_TIMEOUT = 15.0

# Injection point so tests can hand us a fake httpx.AsyncClient without touching
# the real library.
_CLIENT_CLS = httpx.AsyncClient


class SkillImportError(ValueError):
    """A SKILL.md could not be parsed or fetched safely."""


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #


def _derive_name(content: str) -> str:
    """Infer a skill name from the first heading or first non-empty line."""
    for line in content.splitlines():
        stripped = line.lstrip("# ").strip()
        if stripped:
            return stripped[:80]
    return "Imported skill"


def _split_frontmatter(text: str) -> tuple[str | None, str | None, str | None]:
    """Return (frontmatter, _, body) for ``---``-delimited metadata.

    Returns (None, None, None) when the block has no closing delimiter (treated
    as plain body). The text must start with ``---`` on its first line.
    """
    lines = text.split("\n")
    body_text = "\n".join(lines[1:])
    for index, line in enumerate(lines):
        if index == 0:
            continue
        if line.strip() == "---":
            frontmatter = "\n".join(lines[1:index])
            body = "\n".join(lines[index + 1 :])
            return frontmatter, None, body
    return None, None, body_text if body_text.strip() else None


def parse_skill_md(text: str) -> dict[str, str]:
    """Parse a SKILL.md into ``{"name", "description", "instruction_body"}``.

    Optional ``---``-delimited YAML frontmatter at the top carries ``name`` and
    ``description``; the markdown body is everything after it. When there is no
    frontmatter the whole text is the body and the name is inferred from the
    first heading / non-empty line. Raises ``SkillImportError`` on an empty body.
    """
    stripped = (text or "").strip()
    if not stripped:
        raise SkillImportError("SKILL.md is empty")

    metadata: dict[str, Any] = {}
    content = stripped
    if stripped.startswith("---"):
        frontmatter, _, body = _split_frontmatter(stripped)
        if frontmatter is not None:
            try:
                parsed = yaml.safe_load(frontmatter) or {}
                if isinstance(parsed, dict):
                    metadata = parsed
            except yaml.YAMLError:
                metadata = {}
            if body is not None:
                content = body.strip()

    instruction_body = content.strip()
    if not instruction_body:
        raise SkillImportError("SKILL.md has an empty body")

    name = metadata.get("name")
    name = str(name).strip() if name else _derive_name(instruction_body)
    description = metadata.get("description")
    return {
        "name": (name or "Imported skill")[:80],
        "description": (str(description).strip() if description else ""),
        "instruction_body": instruction_body,
    }


# --------------------------------------------------------------------------- #
# SSRF-safe fetch
# --------------------------------------------------------------------------- #


def _validate_github_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise SkillImportError("only https URLs are allowed")
    if parsed.netloc not in _ALLOWED_HOSTS:
        raise SkillImportError(f"GitHub host not allowed: {parsed.netloc}")
    return url


async def fetch_skill_md(github_url: str, timeout_secs: float = _DEFAULT_TIMEOUT) -> str:
    """Fetch a SKILL.md over an SSRF-safe, redirect-bounded HTTPS request.

    Refuses plain http and non-allowlisted hosts up front and re-validates every
    redirect target; caps the response body size. Tests hand a fake client to the
    module-level ``_CLIENT_CLS`` instead of making real outbound calls.
    """
    timeout = timeout_secs
    redirects = 0
    current = _validate_github_url(github_url)
    async with asyncio.timeout(timeout):
        async with _CLIENT_CLS(timeout=timeout, follow_redirects=False) as client:
            while True:
                response = await client.get(current, headers={"Accept": "text/plain, */*"})
                if response.is_redirect and response.headers.get("location"):
                    redirects += 1
                    if redirects > _MAX_REDIRECTS:
                        raise SkillImportError("too many redirects while fetching SKILL.md")
                    current = urljoin(current, response.headers["location"])
                    _validate_github_url(current)  # only allowlisted redirect targets
                    continue
                if len(response.content) > _MAX_BYTES:
                    raise SkillImportError("SKILL.md is larger than 512 KB")
                response.raise_for_status()
                return response.text


__all__ = [
    "SkillImportError",
    "fetch_skill_md",
    "parse_skill_md",
]
