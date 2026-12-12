"""Execution plan models.

An :class:`AgentPlan` is one *revision* of the model's proposed plan for a
task. Multiple revisions may exist per task; the latest is authoritative.
Revisions are immutable — a replan creates a new row.

An :class:`AgentPlanStep` is one proposed step inside a revision. Plan
steps are proposals. Actual executions are recorded separately in
``execution_steps``.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..base import Base, utcnow


if TYPE_CHECKING:  # pragma: no cover
    from .execution_step import ExecutionStep


class AgentPlan(Base):
    __tablename__ = "agent_plans"
    __table_args__ = (
        UniqueConstraint("task_id", "revision", name="uq_agent_plans_task_revision"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    missing_information: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )

    steps: Mapped[list["AgentPlanStep"]] = relationship(
        "AgentPlanStep",
        back_populates="plan",
        cascade="all, delete-orphan",
        order_by="AgentPlanStep.step_index",
    )
    execution_steps: Mapped[list["ExecutionStep"]] = relationship(
        "ExecutionStep", back_populates="plan"
    )


class AgentPlanStep(Base):
    __tablename__ = "agent_plan_steps"
    __table_args__ = (
        UniqueConstraint("plan_id", "step_id", name="uq_agent_plan_steps_plan_step_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("agent_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_id: Mapped[str] = mapped_column(String(64), nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tool_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tool_input: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    depends_on: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk_hint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)

    plan: Mapped["AgentPlan"] = relationship("AgentPlan", back_populates="steps")
    execution_steps: Mapped[list["ExecutionStep"]] = relationship(
        "ExecutionStep", back_populates="plan_step"
    )