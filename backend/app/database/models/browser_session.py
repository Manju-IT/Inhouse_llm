"""Persistent browser session audit record.

**This table is not used to resume a session.** A closed browser
context cannot be resumed; on every backend startup we transition any
row whose ``closed_at`` is null to a closed state with
``exit_reason="application_restart"``.

The table exists so that (a) the UI can list past sessions with their
labels and profiles, and (b) the audit trail records what the browser
was used for. Live session state (tabs, current page, etc.) lives
in-memory in :class:`app.browser.manager.BrowserSessionManager`.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, utcnow


class BrowserSession(Base):
    __tablename__ = "browser_sessions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    public_id: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    profile_name: Mapped[str] = mapped_column(
        String(100), nullable=False, default="default", index=True
    )
    channel: Mapped[str | None] = mapped_column(String(32), nullable=True)
    headless: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default="0"
    )
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    exit_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    initial_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)