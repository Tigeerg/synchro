"""Detect secrets in chat input before they leak into history or a model prompt.

This is a safety net, not a full DLP: it recognises PEM private keys, password
assignments, API tokens and common key prefixes, returns span indexes (never the
raw secret over the API), and can mask them in the message. The client can offer
saving an SSH credential into the encrypted keyring (ServerConnection) first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")
_PASSWORD_ASSIGN = re.compile(
    r"(?i)\b(?:password|passwd|pwd|passphrase|пароль)\b\s*[:=]\s*[\"']?"
    r"([^\s\"'`]{3,})"
)
_TOKEN_ASSIGN = re.compile(
    r"(?i)\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|"
    r"secret|token|ключ(?:\s+api)?)\b\s*[:=]\s*[\"']?([A-Za-z0-9._\-+/=]{6,})"
)
_BEARER = re.compile(r"(?i)\bBearer\s+([A-Za-z0-9._\-]{12,})")
_KNOWN_TOKENS = [
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{36}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
]

_HOST = re.compile(
    r"(?i)(?:\b(?:host|хост|сервер|hostname|address|ip)\b\s*[:=]?\s*|\b)"
    r"((?:\d{1,3}\.){3}\d{1,3}|[a-z0-9](?:[a-z0-9.-]{0,250}[a-z0-9])?\.[a-z]{2,24})\b"
)
_USER = re.compile(
    r"(?i)\b(?:user|username|login|логин|пользователь)\b\s*[:=]?\s*([A-Za-z0-9_.-]{1,64})"
)
_USER_AT_HOST = re.compile(r"\b([A-Za-z0-9_.-]{1,64})@([A-Za-z0-9.-]{2,255})\b")
_PORT = re.compile(r"(?i)\bport\b\s*[:=]?\s*(\d{2,5})\b")
_HOST_LABEL = re.compile(r"(?i)\b(?:host|хост|сервер|hostname|address|ip)\b\s*[:=]\s*([^\s,;]+)")


@dataclass(frozen=True)
class SecretFinding:
    kind: str  # private_key | password | token | api_key
    label: str
    start: int
    end: int
    value: str

    def public(self, content: str) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "label": self.label,
            "start": self.start,
            "end": self.end,
            "masked": "••••••",
            "hints": _connection_hints(content),
        }


def _connection_hints(content: str) -> dict[str, Any]:
    host = None
    username = None
    port = 22
    match = _USER_AT_HOST.search(content)
    if match:
        username = match.group(1)
        host = match.group(2)
    host_match = _HOST_LABEL.search(content)
    if host and host_match:
        # An explicit host label is more reliable than the email-like user@host.
        host = host_match.group(1).strip(".,;")
    elif not host:
        generic_host = _HOST.search(content)
        if generic_host:
            candidate = generic_host.group(1)
            if ":" not in candidate and not candidate.lower().startswith("http"):
                host = candidate
    if not host and host_match:
        host = host_match.group(1).strip(".,;")
    user_match = _USER.search(content)
    if user_match:
        username = user_match.group(1)
    port_match = _PORT.search(content)
    if port_match:
        try:
            parsed_port = int(port_match.group(1))
            if 1 <= parsed_port <= 65535:
                port = parsed_port
        except ValueError:
            pass
    return {"host": host, "port": port, "username": username}


def _dedupe(findings: list[SecretFinding]) -> list[SecretFinding]:
    ordered = sorted(findings, key=lambda item: (item.start, -(item.end - item.start)))
    result: list[SecretFinding] = []
    last_end = -1
    for item in ordered:
        if item.start < last_end:
            continue
        result.append(item)
        last_end = item.end
    return result


def scan_secrets(content: str) -> list[SecretFinding]:
    """Return secret findings in ``content`` sorted by position."""
    if not content:
        return []
    findings: list[SecretFinding] = []
    for match in _PEM.finditer(content):
        findings.append(
            SecretFinding(
                kind="private_key",
                label="приватный ключ",
                start=match.start(),
                end=match.end(),
                value=match.group(0),
            )
        )
    for match in _PASSWORD_ASSIGN.finditer(content):
        findings.append(
            SecretFinding(
                kind="password",
                label="пароль",
                start=match.start(1),
                end=match.end(1),
                value=match.group(1),
            )
        )
    for match in _TOKEN_ASSIGN.finditer(content):
        findings.append(
            SecretFinding(
                kind="token",
                label="токен/API-ключ",
                start=match.start(1),
                end=match.end(1),
                value=match.group(1),
            )
        )
    for match in _BEARER.finditer(content):
        findings.append(
            SecretFinding(
                kind="token",
                label="Bearer-токен",
                start=match.start(1),
                end=match.end(1),
                value=match.group(1),
            )
        )
    for pattern in _KNOWN_TOKENS:
        for match in pattern.finditer(content):
            findings.append(
                SecretFinding(
                    kind="api_key",
                    label="API-ключ",
                    start=match.start(),
                    end=match.end(),
                    value=match.group(0),
                )
            )
    return _dedupe(findings)


def scan_public(content: str) -> list[dict[str, Any]]:
    """Public scan result without raw secret values (for the UI dialog)."""
    return [finding.public(content) for finding in scan_secrets(content)]


def mask_secrets(content: str) -> tuple[str, list[SecretFinding]]:
    """Replace every detected secret value with a safe placeholder."""
    findings = scan_secrets(content)
    if not findings:
        return content, []
    parts: list[str] = []
    cursor = 0
    for finding in findings:
        parts.append(content[cursor : finding.start])
        parts.append("[секрет скрыт]")
        cursor = finding.end
    parts.append(content[cursor:])
    return "".join(parts), findings
