"""Approval model: a request for explicit user authorization.

Approvals are bound to an **exact** proposed action. The
``invocation_fingerprint`` captures ``sha256(tool_id + ":" +
canonical_json(arguments))`` and is re-verified immediately before
execution. A model that changes arguments after approval has its new
invocation rejected because the fingerprint no longer matches — the user
must approve a fresh request.

``expires_at`` bounds how long a pending approval is valid. The
executor will transition stale pending approvals to ``expired``.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..base import Base, utcnow
from ..enums import ApprovalStatus


if TYPE_CHECKING:  # pragma: no cover
    from .execution_step import ExecutionStep
    from .task import Task


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True, index=True
    )
    step_id: Mapped[int | None] = mapped_column(
        ForeignKey("execution_steps.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    scope: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ApprovalStatus.PENDING.value, index=True
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decided_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Phase 3 additions ---------------------------------------------
    invocation_fingerprint: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    task: Mapped["Task | None"] = relationship("Task", back_populates="approvals")
    step: Mapped["ExecutionStep | None"] = relationship(
        "ExecutionStep", back_populates="approvals"
    )