from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.secrets import (
    SecretDecryptionError,
    SecretsNotConfigured,
    decrypt_secret,
    encrypt_secret,
)
from app.models.invite import Invite
from app.models.user import User
from app.schemas.invite import InviteCreate, InviteStatus
from app.services.errors import NotFoundError

# Invite codes use an unambiguous alphabet (no I, O, 0, 1) so an owner can read
# and retype a code without confusing similar-looking characters.
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
INVITE_CODE_LENGTH = 12
INVITE_HINT_CHARS = 4


def generate_code() -> str:
    """Cryptographically random invite code — never persisted in plaintext."""
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(INVITE_CODE_LENGTH))


def hash_code(code: str) -> str:
    """SHA-256 hex digest of an invite code — what actually gets stored."""
    normalized = code.strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def code_hint(code: str) -> str:
    """Last four characters, shown in lists so the owner can tell invites apart."""
    normalized = code.strip()
    return normalized[-INVITE_HINT_CHARS:]


def _as_utc(value: datetime | None) -> datetime | None:
    """Normalize a DB datetimes to offset-aware UTC (SQLite returns naive)."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def invite_status(invite: Invite, now: datetime | None = None) -> InviteStatus:
    """Resolve the invite's display status (active | used_up | expired | revoked)."""
    now = now or datetime.now(UTC)
    expires_at = _as_utc(invite.expires_at)
    if invite.revoked:
        return "revoked"
    if expires_at is not None and expires_at <= now:
        return "expired"
    if invite.max_uses != 0 and invite.used_count >= invite.max_uses:
        return "used_up"
    return "active"


async def create_invite(
    session: AsyncSession, owner: User, payload: InviteCreate, settings: Settings
) -> tuple[Invite, str]:
    """Persist a new invite and return (row, code).

    The account tier is no longer chosen at creation: every invite is ``byok``
    with no default quota (the tier is set in the user's settings; public
    registration will bind tariffs automatically later). The plaintext ``code``
    is returned once and, when a master key is configured, also stored
    encrypted in ``code_encrypted`` so it can be copied again later; the
    ``code_hash`` remains the lookup key at redemption.
    """
    code = generate_code()
    encrypted = None
    try:
        encrypted = encrypt_secret(code, settings.secrets_key)
    except SecretsNotConfigured:
        # No master key configured: the code is shown once only and cannot be
        # recovered later (''code_encrypted'' stays NULL).
        encrypted = None
    invite = Invite(
        code_hash=hash_code(code),
        code_hint=code_hint(code),
        code_encrypted=encrypted,
        created_by=owner.id,
        tier="byok",
        max_uses=payload.max_uses,
        used_count=0,
        revoked=False,
        default_token_limit=None,
        default_cost_limit=None,
        expires_at=payload.expires_at,
        note=payload.note,
    )
    session.add(invite)
    await session.commit()
    await session.refresh(invite)
    return invite, code


def decrypt_invite_code(invite: Invite, settings: Settings) -> str | None:
    """Recover the plaintext code for an owner-facing read, or ``None``.

    Returns ``None`` when no encrypted copy is stored (no master key at
    creation) or when it cannot be decrypted with the current master key —
    the hint stays available either way. Owner-only callers.
    """
    if not invite.code_encrypted:
        return None
    try:
        return decrypt_secret(invite.code_encrypted, settings.secrets_key)
    except (SecretsNotConfigured, SecretDecryptionError):
        return None


async def list_invites(session: AsyncSession) -> list[Invite]:
    """All invites, newest first. Never includes the plaintext code."""
    result = await session.execute(select(Invite).order_by(Invite.created_at.desc()))
    return list(result.scalars().all())


async def update_invite(
    session: AsyncSession,
    invite_id,
    *,
    fields: set[str],
    max_uses: int | None = None,
    expires_at: datetime | None = None,
    note: str | None = None,
) -> Invite:
    """Apply an owner edit (note / expiry / cap). Only fields present are changed.

    ``fields`` mirrors ``payload.model_fields_set`` so an explicit ``null`` can
    clear the expiry or the note, while omitted fields stay untouched.
    """
    invite = await session.get(Invite, invite_id)
    if invite is None:
        raise NotFoundError("invite not found")
    if "max_uses" in fields and max_uses is not None:
        invite.max_uses = max_uses
    if "expires_at" in fields:
        invite.expires_at = expires_at
    if "note" in fields:
        invite.note = note
    await session.commit()
    await session.refresh(invite)
    return invite


async def revoke_invite(session: AsyncSession, invite_id) -> Invite:
    """Reject an invite so it can no longer be redeemed. 404 when unknown."""
    invite = await session.get(Invite, invite_id)
    if invite is None:
        raise NotFoundError("invite not found")
    invite.revoked = True
    await session.commit()
    await session.refresh(invite)
    return invite


async def delete_invite(session: AsyncSession, invite_id) -> None:
    """Permanently remove an invite row. 404 when unknown."""
    invite = await session.get(Invite, invite_id)
    if invite is None:
        raise NotFoundError("invite not found")
    await session.delete(invite)
    await session.commit()


async def validate_and_consume(session: AsyncSession, code: str) -> Invite | None:
    """Validate a code and atomically claim one use.

    Rejects revoked, expired and used-up invites. On success performs an
    atomic conditional ``UPDATE ... RETURNING`` that increments ``used_count``
    but does **not** commit — the increment joins the caller's transaction, so
    it is only persisted if the caller commits (e.g. together with the user
    row it belongs to). Returns ``None`` for any invalid state without leaking
    which part failed. The caller is responsible for committing; rolling back
    undoes the claim.
    """
    invite_hash = hash_code(code)
    now = datetime.now(UTC)
    invite = await session.scalar(select(Invite).where(Invite.code_hash == invite_hash))
    if invite is None:
        return None
    if invite.revoked:
        return None
    if _as_utc(invite.expires_at) is not None and _as_utc(invite.expires_at) <= now:
        return None
    if invite.max_uses != 0 and invite.used_count >= invite.max_uses:
        return None

    # Atomic claim so two simultaneous registrations cannot over-consume: only
    # one UPDATE will match the still-valid predicate and return a row.
    claimed = await session.scalar(
        update(Invite)
        .where(
            Invite.id == invite.id,
            Invite.revoked.is_(False),
            (Invite.expires_at.is_(None)) | (Invite.expires_at > now),
            (Invite.max_uses == 0) | (Invite.used_count < Invite.max_uses),
        )
        .values(used_count=Invite.used_count + 1)
        .returning(Invite.id)
    )
    if claimed is None:
        return None
    return invite
