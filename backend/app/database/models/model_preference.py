"""User model preferences.

One row per provider. Fields with ``None`` fall back to the corresponding
:class:`app.config.Settings` value or to the model's own reported
context length.

The four ``*_model`` fields let the user pin specific models to specific
roles. When a role's model is ``NULL`` the resolver falls back to the
``chat_model``. The four fields exist independently because the resource
policy explicitly allows the *same* model to serve multiple roles — the
configuration supports role separation without requiring it.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Float, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class ModelPreference(Base, TimestampMixin):
    __tablename__ = "model_preferences"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    provider_id: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )

    chat_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    planner_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    vision_model: Mapped[str | None] = mapped_column(String(200), nullable=True)

    temperature: Mapped[float | None] = mapped_column(Float, nullable=True)
    context_length: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_timeout_seconds: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    keep_alive: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Per-model capability overrides, e.g.
    #   {"qwen3:4b": {"structured_output": true, "tool_calling": false}}
    # These override the provider's reported capabilities. ``None`` means
    # "provider value wins". ``false`` is a deliberate override; do not
    # treat it as "unknown".
    capability_overrides: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )