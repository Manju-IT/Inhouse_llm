"""Discovered model metadata cache.

One row per (provider_id, name). The cache is refreshed by an explicit
``POST /api/v1/models/refresh`` (Part 3) and by the first call to
``GET /api/v1/models`` when the cache is empty. The cache is not the
source of truth for the model list: the live provider always wins when
explicitly requested. The cache exists so that the model-management page,
the capabilities endpoint, and the chat composer can render immediately
without hitting Ollama on every request.

``capabilities`` is a JSON column whose shape mirrors
:class:`app.llm.contracts.ModelCapabilities`. ``raw_metadata`` is opaque
provider-specific data kept for debugging; it never contains secrets.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, utcnow


class DiscoveredModel(Base):
    __tablename__ = "discovered_models"
    __table_args__ = (
        UniqueConstraint(
            "provider_id", "name", name="uq_discovered_models_provider_name"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    provider_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)

    family: Mapped[str | None] = mapped_column(String(120), nullable=True)
    parameter_size: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quantization: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    modified_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    context_length: Mapped[int | None] = mapped_column(Integer, nullable=True)

    capabilities: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    raw_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )

    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True,
    )