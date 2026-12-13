"""Persisted metadata for a connected integration account.

This table does **not** store credentials. Only the pointer to the
keyring entry is persisted. All OAuth tokens live in Windows Credential
Manager and are accessed through :mod:`app.integrations.credentials`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class IntegrationAccount(Base, TimestampMixin):
    __tablename__ = "integration_accounts"
    __table_args__ = (
        UniqueConstraint(
            "provider", "account_key", name="uq_integration_accounts_provider_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    account_key: Mapped[str] = mapped_column(
        String(320), nullable=False, index=True
    )
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True, index=True)
    avatar_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)

    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="disconnected", index=True
    )
    auth_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="api"
    )
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    keyring_service: Mapped[str] = mapped_column(String(100), nullable=False)
    keyring_username: Mapped[str] = mapped_column(String(400), nullable=False)

    token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    last_refresh_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)