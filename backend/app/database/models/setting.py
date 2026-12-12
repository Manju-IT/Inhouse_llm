"""Runtime setting overrides persisted in SQLite.

Values are JSON-encoded so that lists, booleans and numbers round-trip
cleanly. Environment variables and ``.env`` remain the source of truth for
secrets and paths; this table exists for user-facing preferences that the
frontend will persist (model selection, theme choice, etc.).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, utcnow


class SettingOverride(Base):
    __tablename__ = "setting_overrides"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )