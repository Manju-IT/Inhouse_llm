"""Provider configuration model.

One row per provider (currently ``ollama``). Stores overrides applied on
top of :class:`app.config.Settings`. All nullable override fields fall
back to the compiled defaults in the settings object when ``NULL``, so
changing an environment variable still affects runtime behaviour unless
the user has explicitly overridden that field here.

Fields that are never overridable (host binding, allowed origins, data
directory) intentionally live only in :class:`app.config.Settings`.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, Float, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class ProviderConfig(Base, TimestampMixin):
    __tablename__ = "provider_configs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    provider_id: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )

    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )

    # Override for settings.ollama_base_url. NULL means "use settings".
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Override for settings.ollama_request_timeout_seconds.
    request_timeout_seconds: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )

    # Maximum concurrent inference requests for this provider.
    # Default of 1 protects the CPU-only, 16 GB laptop target.
    concurrency_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )

    # Default keep-alive, e.g. "5m" or "-1" (forever). NULL lets the
    # provider decide. Passed through to the provider request body.
    keep_alive: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Reserved for provider-specific toggles. Never used to store secrets.
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)