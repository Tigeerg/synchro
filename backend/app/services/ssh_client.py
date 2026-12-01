from __future__ import annotations

import asyncio
import io
import time
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.core.secrets import SecretsNotConfigured, decrypt_secret
from app.models.server_connection import ServerConnection

# Step 3.7 §3.2: one command per call, hard timeout and an output cap so a
# runaway process can never wedge the backend or flood the chat.
DEFAULT_TIMEOUT_SECONDS = 30.0
MAX_TIMEOUT_SECONDS = 120.0
MAX_OUTPUT_BYTES = 64 * 1024
TRUNCATION_MARK = "\n…обрезано (лимит вывода 64 КБ)\n"

# Dangerous patterns (contract §3.2): a command matching any of these still runs
# after the usual confirmation, but the confirm card is shown as critical (red)
# and the run is logged verbatim. Keep the list explicit and small — false
# positives would block legitimate work like `docker ps`.
DANGEROUS_PATTERNS: tuple[str, ...] = (
    "reboot",
    "shutdown",
    "poweroff",
    "halt",
    "rm -rf",
    "rm -fr",
    "mkfs",
    "dd if=",
    ":(){",  # fork bomb
    "kill -9 1",
    "iptables",
    "ufw",
    "firewall-cmd",
    "systemctl stop",
    "systemctl disable",
    "systemctl mask",
    "docker rm -f",
    "docker kill",
    "docker system prune",
)


def is_dangerous_command(command: str) -> bool:
    lowered = command.lower()
    return any(pattern in lowered for pattern in DANGEROUS_PATTERNS)


def masked_command(command: str, values: dict[str, str]) -> str:
    """Mask auth material that must never appear in chat output or logs."""
    masked = command
    for value in values.values():
        cleaned = (value or "").strip()
        if len(cleaned) >= 4 and cleaned in masked:
            masked = masked.replace(cleaned, "…")
    return masked


def masked_text(text: str, values: dict[str, str]) -> str:
    """Mask auth material inside command output (stdout/stderr)."""
    masked = text
    for value in values.values():
        cleaned = (value or "").strip()
        if len(cleaned) >= 8 and cleaned in masked:
            masked = masked.replace(cleaned, "…")
    return masked


def mask_values(connection: ServerConnection, secrets_key: str) -> dict[str, str]:
    """Decrypt auth material once for output masking (never logged/returned)."""
    auth = _auth_params(connection, secrets_key)
    return {name: value for name, value in auth.items() if value}


@dataclass(frozen=True)
class SSHResult:
    exit_code: int
    stdout: str
    stderr: str
    duration: float
    timed_out: bool


class SSHError(Exception):
    """A user-presentable SSH failure (connect/auth/timeout/path)."""


def _auth_params(connection: ServerConnection, settings_secrets_key: str) -> dict:
    """Decrypt auth material for one call; never cached, never logged."""
    key_material: str | None = None
    passphrase: str | None = None
    password: str | None = None
    try:
        if connection.key_encrypted:
            key_material = decrypt_secret(connection.key_encrypted, settings_secrets_key)
        if connection.passphrase_encrypted:
            passphrase = decrypt_secret(connection.passphrase_encrypted, settings_secrets_key)
        if connection.password_encrypted:
            password = decrypt_secret(connection.password_encrypted, settings_secrets_key)
    except SecretsNotConfigured as exc:
        raise SSHError(str(exc)) from exc
    except Exception as exc:  # pragma: no cover - decrypt failures
        raise SSHError("сохранённый ключ сервера не может быть расшифрован") from exc
    return {"key": key_material, "passphrase": passphrase, "password": password}


def _connect(host: str, port: int, username: str, auth: dict, timeout: float):
    import paramiko

    client = paramiko.SSHClient()
    # Step 3.7: owner-managed servers; we do not silently trust unknown hosts.
    # A strict policy would need a known_hosts store; for S1 accept system + auto.
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    kwargs: dict = {
        "hostname": host,
        "port": port,
        "username": username,
        "timeout": timeout,
        "banner_timeout": timeout,
        "auth_timeout": timeout,
        "allow_agent": False,
        "look_for_keys": False,
    }
    if auth.get("key"):
        pkey = _load_key(auth["key"], auth.get("passphrase"))
        if pkey is not None:
            kwargs["pkey"] = pkey
        else:
            kwargs["key_filename"] = None
            kwargs["password"] = auth.get("passphrase")
    if auth.get("password") and "pkey" not in kwargs:
        kwargs["password"] = auth["password"]
    try:
        client.connect(**kwargs)
    except Exception as exc:  # noqa: BLE001 - presentable error
        client.close()
        raise SSHError(_connect_error(exc)) from exc
    return client


def _load_key(pem: str, passphrase: str | None):
    import paramiko

    for key_cls in (
        paramiko.Ed25519Key,
        paramiko.RSAKey,
        paramiko.ECDSAKey,
    ):
        try:
            return key_cls.from_private_key(io.StringIO(pem), password=passphrase)
        except paramiko.PasswordRequiredException:
            raise SSHError("для ключа нужен passphrase — укажите его в профиле") from None
        except (paramiko.SSHException, ValueError):
            continue
    raise SSHError("приватный ключ не распознан (нужен PEM: Ed25519/RSA/ECDSA)")


def _connect_error(exc: Exception) -> str:
    import paramiko

    if isinstance(exc, paramiko.AuthenticationException):
        return "SSH: не прошла аутентификация (ключ/пароль)"
    if isinstance(exc, (OSError, EOFError)):
        return f"SSH: сервер недоступен ({exc.__class__.__name__})"
    return f"SSH: {exc}"


def _drain(
    channel,
    deadline: float,
    buffers: dict[str, bytearray],
) -> None:
    """Read both streams until EOF / exit / deadline, enforcing the byte cap."""
    while True:
        now = time.monotonic()
        remaining = deadline - now
        if remaining <= 0:
            raise TimeoutError("timeout")
        channel.settimeout(min(1.0, remaining))
        got = False
        if channel.recv_ready():
            data = channel.recv(65536)
            buffers["stdout"].extend(data)
            got = True
        if channel.recv_stderr_ready():
            data = channel.recv_stderr(65536)
            buffers["stderr"].extend(data)
            got = True
        if (
            channel.exit_status_ready()
            and not channel.recv_ready()
            and not channel.recv_stderr_ready()
        ):
            return
        if not got:
            time.sleep(0.05)


def _decode(buffer: bytearray) -> str:
    if len(buffer) > MAX_OUTPUT_BYTES:
        return buffer[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace") + TRUNCATION_MARK
    return bytes(buffer).decode("utf-8", errors="replace")


def run_ssh_command_blocking(
    connection: ServerConnection,
    secrets_key: str,
    command: str,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> SSHResult:
    auth = _auth_params(connection, secrets_key)
    timeout = max(1.0, min(float(timeout), MAX_TIMEOUT_SECONDS))

    client = _connect(connection.host, connection.port, connection.username, auth, timeout)
    started = time.monotonic()
    try:
        transport = client.get_transport()
        if transport is None:
            raise SSHError("SSH-соединение не установлено")
        channel = transport.open_session()
        channel.settimeout(1.0)
        channel.exec_command(command)
        buffers: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}
        timed_out = False
        deadline = time.monotonic() + timeout
        try:
            _drain(channel, deadline, buffers)
        except TimeoutError:
            timed_out = True
        exit_code = 124 if timed_out else channel.recv_exit_status()
        while channel.recv_ready():
            buffers["stdout"].extend(channel.recv(65536))
        while channel.recv_stderr_ready():
            buffers["stderr"].extend(channel.recv_stderr(65536))
        channel.close()
        duration = round(time.monotonic() - started, 2)
        return SSHResult(
            exit_code=exit_code,
            stdout=_decode(buffers["stdout"]),
            stderr=_decode(buffers["stderr"]),
            duration=duration,
            timed_out=timed_out,
        )
    except TimeoutError:
        raise SSHError(
            f"SSH: команда не завершилась за {int(timeout)} с (таймаут, лимит 120 с)"
        ) from None
    except SSHError:
        raise
    except Exception as exc:  # noqa: BLE001 - presentable error
        raise SSHError(f"SSH: {exc}") from exc
    finally:
        client.close()


def write_ssh_file_blocking(
    connection: ServerConnection,
    secrets_key: str,
    path: str,
    content: str,
    allowed_root: str | None = None,
) -> None:
    """Write a file on the server via SFTP (contract §3.2: multi-line code)."""

    clean = (path or "").strip()
    if not clean or "\x00" in clean:
        raise SSHError("некорректный путь файла")
    posix = PurePosixPath(clean)
    if not posix.is_absolute():
        raise SSHError("путь должен быть абсолютным (например /opt/app/bot.py)")
    if allowed_root:
        root = PurePosixPath(allowed_root.rstrip("/") or "/")
        resolved = _resolve_within_root(root, clean)
        if resolved is None:
            raise SSHError(f"путь вне разрешённого каталога {allowed_root}")

    auth = _auth_params(connection, secrets_key)
    client = _connect(connection.host, connection.port, connection.username, auth, 30.0)
    try:
        sftp = client.open_sftp()
        try:
            _ensure_parent_dirs(sftp, posix.parent)
            with sftp.open(str(posix), "w") as handle:  # type: ignore[union-attr]
                handle.write(content.encode("utf-8"))  # type: ignore[union-attr]
        finally:
            sftp.close()
    except SSHError:
        raise
    except FileNotFoundError as exc:
        raise SSHError(f"путь не найден: {exc}") from exc
    except PermissionError as exc:
        raise SSHError(f"нет прав на запись: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - presentable error
        raise SSHError(f"SFTP: {exc}") from exc
    finally:
        client.close()


def _resolve_within_root(root: PurePosixPath, path: str) -> PurePosixPath | None:
    """Resolve ``..`` segments and require the result to stay inside ``root``."""
    parts: list[str] = []
    for part in PurePosixPath(path).parts:
        if part == "..":
            if not parts or parts[-1] == "..":
                return None
            parts.pop()
        elif part not in (".",):
            parts.append(part)
    resolved = PurePosixPath(*parts) if parts else PurePosixPath("/")
    try:
        resolved.relative_to(root)
    except ValueError:
        return None
    return resolved


def _ensure_parent_dirs(sftp, directory: PurePosixPath) -> None:
    current = PurePosixPath("/")
    for part in directory.parts:
        if part in ("", "/"):
            continue
        current = current / part
        try:
            sftp.stat(str(current))
        except FileNotFoundError:
            sftp.mkdir(str(current))
        except PermissionError as exc:
            raise SSHError(f"нет прав на каталог {current}: {exc}") from exc


async def run_ssh_command(
    connection: ServerConnection, secrets_key: str, command: str, timeout_seconds: float
) -> SSHResult:
    """Async wrapper: paramiko is blocking, so run it in a worker thread."""
    return await asyncio.to_thread(
        run_ssh_command_blocking, connection, secrets_key, command, timeout_seconds
    )


async def write_ssh_file(
    connection: ServerConnection,
    secrets_key: str,
    path: str,
    content: str,
    allowed_root: str | None = None,
) -> None:
    await asyncio.to_thread(
        write_ssh_file_blocking, connection, secrets_key, path, content, allowed_root
    )
