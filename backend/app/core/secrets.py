from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

MIN_SECRETS_KEY_LENGTH = 32


class SecretsError(RuntimeError):
    """Base class for safe-to-show secrets configuration failures."""


class SecretsNotConfigured(SecretsError):
    """The master key is absent or too short to be usable."""


class SecretDecryptionError(SecretsError):
    """A stored value cannot be decrypted with the current master key."""


def _secret_text(secret: str | SecretStr | None) -> str:
    value = secret.get_secret_value() if isinstance(secret, SecretStr) else (secret or "")
    value = value.strip()
    if len(value) < MIN_SECRETS_KEY_LENGTH:
        raise SecretsNotConfigured(
            f"SYNCHRO_SECRETS_KEY must be at least {MIN_SECRETS_KEY_LENGTH} characters"
        )
    return value


def _fernet(secret: str | SecretStr | None) -> Fernet:
    digest = hashlib.sha256(_secret_text(secret).encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str, secret: str | SecretStr | None) -> str:
    """Encrypt a value for storage. The ciphertext is safe to persist."""
    return _fernet(secret).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str, secret: str | SecretStr | None) -> str:
    """Decrypt a stored value, mapping Fernet failures to a domain error.

    Neither the ciphertext nor the plaintext is included in the error message.
    """
    try:
        token = ciphertext.encode("ascii")
        return _fernet(secret).decrypt(token).decode("utf-8")
    except (InvalidToken, UnicodeError, AttributeError, TypeError) as exc:
        raise SecretDecryptionError("stored secret cannot be decrypted") from exc


def secret_hint(plaintext: str) -> str:
    """Return the last four characters for display only.

    Very short secrets are not hinted at all: showing the last four of a six
    character key would leak most of it.
    """
    value = (plaintext or "").strip()
    if len(value) < 8:
        return ""
    return value[-4:]
