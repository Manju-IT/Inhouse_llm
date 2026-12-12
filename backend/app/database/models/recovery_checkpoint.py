"""Recovery checkpoints for safe task resumption.

A checkpoint captures enough state for the executor to know, after a
restart, exactly where a task was paused. **Safe resumption is only
allowed for steps with no external side effects.** The executor consults
the last checkpoint and the task's current step before resuming.

Checkpoints are append-only; only the most recent per task is used for
resumption. Older rows are retained for diagnostic value.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, utcnow


class RecoveryCheckpoint(Base):
    __tablename__ = "recovery_checkpoints"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    next_step_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    iteration_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tool_call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_observation_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    state_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )