from __future__ import annotations

import uuid

from sqlalchemy import JSON, Boolean, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ProviderProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An encrypted, user-owned API provider configuration.

    The API key is stored as Fernet ciphertext and is never returned by the API.
    ``api_key_hint`` is the only key material shown to the owner.
    """

    __tablename__ = "provider_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_key_hint: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Optional HTTP/HTTPS/SOCKS5 proxy for THIS provider's outbound traffic
    # (egress egress, idea 7.19): e.g. `http://user:pass@host:8445` to route an
    # otherwise-blocked provider (OpenRouter) through the owner's VPN. Stored
    # Fernet-encrypted like the API key; never returned by the API.
    proxy_url_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    proxy_url_hint: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # RUB-per-USD rate used to convert this provider's catalog prices (OpenRouter
    # idea 7.18) at discovery time. NULL = fall back to the env default.
    rub_per_usd: Mapped[float | None] = mapped_column(nullable=True)
    models: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # Per-category selected model ids (Step 2.6.12). ``models`` holds the text
    # models; ``image_models``/``video_models``/``speech_models`` hold the ids
    # selected per task category. They persist chosen checkboxes from the
    # provider discovery dialog and are used to filter catalogs per category.
    image_models: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    video_models: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    speech_models: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    model_providers: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    default_model: Mapped[str] = mapped_column(String(120), nullable=False)
    # Per-category DEFAULT models (Step 2.6.12). Each is a single model id
    # chosen from the profile's pool of that category (``image_models``,
    # ``video_models``, ``speech_models``), or null when the category has no
    # usable default. These carry the same meaning as ``default_model`` does
    # for the text category, but are optional.
    default_image_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    default_video_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    default_audio_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    prices: Mapped[dict[str, list[float]]] = mapped_column(JSON, nullable=False, default=dict)
    # Per-model context-window sizes (tokens) overriding the global defaults
    # (Step 2.6.8, §6.3). Keys are exact model ids that may appear in
    # profile.models; resolve_context_window prefers them. Nullable so pre-
    # migration rows read back cleanly; code treats None as {}.
    model_context_windows: Mapped[dict[str, int]] = mapped_column(JSON, nullable=True, default=dict)
    # Full snapshot of models discovered from the provider (BUG-008/009): each
    # entry is a DiscoveredModel dict (id, category, selectable, price_unit,
    # input/output price, price_from/price_to, context_length). Image models can
    # carry a real per-image RUB price (price_from) that /image-models prefers
    # over the global env price table. Nullable so pre-migration rows read back
    # cleanly; code treats None as [].
    discovered_models: Mapped[list[dict]] = mapped_column(JSON, nullable=True, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_provider_profiles_user_name"),)
