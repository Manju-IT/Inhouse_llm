"""Execution step model: an ordered record of actual executions.

Each row represents one attempt at executing a step (a tool invocation,
a finalisation, a replan marker). Retries of the same plan step create
*new* rows with a new ``step_index`` and an incremented ``attempt_number``,
preserving the full execution history.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..base import Base, utcnow
from ..enums import StepStatus


if TYPE_CHECKING:  # pragma: no cover
    from .agent_plan import AgentPlan, AgentPlanStep
    from .approval import Approval
    from .task import Task


class ExecutionStep(Base):
    __tablename__ = "execution_steps"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "step_index", name="uq_execution_steps_task_step"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=StepStatus.PENDING.value, index=True
    )
    tool_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    input_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    output_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )

    # --- Phase 3 additions ---------------------------------------------
    plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_plans.id", ondelete="SET NULL"), nullable=True, index=True
    )
    plan_step_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_plan_steps.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    observation_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True, index=True
    )
    evidence_json: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON, nullable=True
    )
    verification_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    verification_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    scope: Mapped[str | None] = mapped_column(String(200), nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    attempt_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    invocation_fingerprint: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )

    task: Mapped["Task"] = relationship("Task", back_populates="steps")
    approvals: Mapped[list["Approval"]] = relationship(
        "Approval",
        back_populates="step",
        cascade="all, delete-orphan",
    )
    plan: Mapped["AgentPlan | None"] = relationship(
        "AgentPlan", back_populates="execution_steps"
    )
    plan_step: Mapped["AgentPlanStep | None"] = relationship(
        "AgentPlanStep", back_populates="execution_steps"
    )