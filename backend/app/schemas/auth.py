from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

SupportedLocale = Literal["ru", "en"]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserRead(ORMModel):
    id: uuid.UUID
    email: EmailStr
    display_name: str
    locale: SupportedLocale
    created_at: datetime
    is_owner: bool
    # The user's default provider profile used for unassigned chats without an
    # explicit profile. NULL keeps the global provider.
    default_provider_profile_id: uuid.UUID | None = None
    # The account-wide default image-generation model snapshotted onto new chats.
    default_image_model: str | None = None
    # Per-category model preferences (Step 2.6.11). Empty when unset.
    model_preferences: dict = Field(default_factory=dict)
    # Account tier ("byok" = bring-your-own-key, "managed" = platform key,
    # "trial" = trial window). Lets the UI hide the "server default key"
    # selector when the account does not bring its own key.
    tier: str = "byok"
    # The platform provider key assigned to this account (managed/trial).
    # NULL keeps the global .env provider / server default key.
    platform_provider_id: uuid.UUID | None = None


class LocaleUpdate(BaseModel):
    locale: SupportedLocale


class ProfileUpdate(BaseModel):
    """Mutable user preferences editable by the authenticated account."""

    default_provider_profile_id: uuid.UUID | None = None
    default_image_model: str | None = Field(default=None, max_length=120)
    locale: SupportedLocale | None = None
    # Per-category model preferences (Step 2.6.11): known categories each carry
    # {"available": list[str] (<=200), "default": str|null}. Sanitized on write.
    model_preferences: dict | None = None


class TokenPairRead(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class AuthResponse(BaseModel):
    user: UserRead
    tokens: TokenPairRead


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    display_name: str = Field(default="Owner", min_length=1, max_length=100)
    locale: SupportedLocale = "ru"
    # Step 2.10.1: required when the platform runs invite-only. Carried in the
    # registration link ("/?invite=<code>") or typed by the user.
    invite_code: str | None = Field(default=None, max_length=64)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return value.lower()

    @field_validator("invite_code")
    @classmethod
    def strip_invite_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return value.lower()


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class MessageResponse(BaseModel):
    detail: str


class AdminPasswordResetRequest(BaseModel):
    """Owner-initiated password reset. ``new_password`` is optional: when
    omitted the server generates a random one that is returned exactly once."""

    new_password: str | None = Field(default=None, max_length=128)


class AdminPasswordResetResponse(BaseModel):
    """The account email and the plaintext password, returned once so the UI can
    show it. The password is the generated one or the owner-supplied one."""

    email: EmailStr
    password: str


class DeviceKeyRead(ORMModel):
    id: uuid.UUID
    name: str
    key_prefix: str
    last_used_at: datetime | None
    created_at: datetime


class DeviceKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("device name is empty")
        return stripped


class DeviceKeyCreated(BaseModel):
    device: DeviceKeyRead
    key: str


class DeviceKeyList(BaseModel):
    items: list[DeviceKeyRead]
