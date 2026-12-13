"""Transient record for an in-flight OAuth authorization.

A row is created when the user begins an OAuth flow. It stores the
``state`` parameter (anti-CSRF), the PKCE ``code_verifier``, and the
exact redirect URI that will receive the callback.

The row is marked ``consumed_at`` when the callback returns and the
code is exchanged. Expired rows are purged by the repository.

The ``code_verifier`` is a short-lived secret; it is stored here (in
SQLite) because it must survive a page reload between "start" and
"finish". It is deleted on consumption. This is the only short-lived
secret that is persisted in SQLite, and it is bound to a single
authorization attempt.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, utcnow


class IntegrationOAuthState(Base):
    __tablename__ = "integration_oauth_states"
    __table_args__ = (
        UniqueConstraint("provider", "state", name="uq_oauth_states_provider_state"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    code_verifier: Mapped[str] = mapped_column(String(128), nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(2000), nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )