"""Persistence helpers used by the executor.

Wraps the repositories to provide the exact shapes the executor needs:
record a step, update a step, write a checkpoint, load the last step,
and record the final result on the task. No business logic here — that
lives in :mod:`app.agent.executor`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database.enums import (
    ObservationStatus,
    StepKind,
    StepStatus,
    VerificationStatus,
)
from ..database.models import ExecutionStep, Task
from ..database.repositories import (
    AgentPlanRepository,
    ApprovalRepository,
    RecoveryRepository,
)
from ..security.redaction import redact, redact_dict
from .contracts import Evidence


class AgentPersistenceService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.plans = AgentPlanRepository(session)
        self.approvals = ApprovalRepository(session)
        self.recovery = RecoveryRepository(session)

    # --- Steps ---------------------------------------------------------

    async def next_step_index(self, task_id: int) -> int:
        stmt = select(func.coalesce(func.max(ExecutionStep.step_index), -1)).where(
            ExecutionStep.task_id == task_id
        )
        result = await self.session.execute(stmt)
        return int(result.scalar_one() or 0) + 1 if result.scalar_one() != -1 else 0

    async def record_step(
        self,
        *,
        task_id: int,
        step_index: int,
        kind: StepKind,
        status: StepStatus,
        plan_id: int | None = None,
        plan_step_id: int | None = None,
        tool_name: str | None = None,
        input_json: dict[str, Any] | None = None,
        risk_level: str | None = None,
        scope: str | None = None,
        attempt_number: int = 1,
        invocation_fingerprint: str | None = None,
    ) -> ExecutionStep:
        safe_input = redact_dict(input_json) if input_json else None
        step = ExecutionStep(
            task_id=task_id,
            step_index=step_index,
            kind=kind.value,
            status=status.value,
            plan_id=plan_id,
            plan_step_id=plan_step_id,
            tool_name=tool_name,
            input_json=safe_input,
            risk_level=risk_level,
            scope=scope,
            attempt_number=attempt_number,
            invocation_fingerprint=invocation_fingerprint,
            started_at=datetime.now(timezone.utc)
            if status == StepStatus.RUNNING
            else None,
        )
        self.session.add(step)
        await self.session.flush()
        return step

    async def complete_step(
        self,
        step: ExecutionStep,
        *,
        status: StepStatus,
        observation_status: ObservationStatus | None = None,
        output_json: dict[str, Any] | None = None,
        error: str | None = None,
        evidence: list[Evidence] | None = None,
        verification_status: VerificationStatus | None = None,
        verification_summary: str | None = None,
        duration_ms: float | None = None,
    ) -> ExecutionStep:
        now = datetime.now(timezone.utc)
        step.status = status.value
        step.finished_at = now
        step.duration_ms = duration_ms
        if observation_status is not None:
            step.observation_status = observation_status.value
        if output_json is not None:
            safe = redact_dict(output_json)
            step.output_json = safe if isinstance(safe, dict) else None
        if error is not None:
            step.error = redact(error)
        if evidence is not None:
            step.evidence_json = [e.model_dump(mode="json") for e in evidence]
        if verification_status is not None:
            step.verification_status = verification_status.value
        if verification_summary is not None:
            step.verification_summary = redact(verification_summary)
        await self.session.flush()
        return step

    async def last_step(self, task_id: int) -> ExecutionStep | None:
        stmt = (
            select(ExecutionStep)
            .where(ExecutionStep.task_id == task_id)
            .order_by(ExecutionStep.step_index.desc(), ExecutionStep.id.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def succeeded_plan_step_ids(self, plan_id: int) -> set[str]:
        """Return the set of ``step_id`` values from the plan that have
        already succeeded in an execution step."""
        from ..database.models import AgentPlanStep

        stmt = (
            select(AgentPlanStep.step_id)
            .join(ExecutionStep, ExecutionStep.plan_step_id == AgentPlanStep.id)
            .where(
                AgentPlanStep.plan_id == plan_id,
                ExecutionStep.status == StepStatus.SUCCEEDED.value,
            )
        )
        result = await self.session.execute(stmt)
        return {row[0] for row in result.all()}

    # --- Checkpoint ----------------------------------------------------

    async def write_checkpoint(
        self,
        *,
        task_id: int,
        plan_revision: int,
        next_step_index: int | None,
        iteration_count: int,
        tool_call_count: int,
        last_observation_status: ObservationStatus | None,
        state: dict[str, Any] | None = None,
    ) -> None:
        await self.recovery.save(
            task_id=task_id,
            plan_revision=plan_revision,
            next_step_index=next_step_index,
            iteration_count=iteration_count,
            tool_call_count=tool_call_count,
            last_observation_status=(
                last_observation_status.value if last_observation_status else None
            ),
            state=state or {},
        )
        await self.session.flush()

    async def latest_checkpoint(self, task_id: int):
        return await self.recovery.latest_for_task(task_id)

    # --- Task result ---------------------------------------------------

    async def finalize_task(
        self,
        task: Task,
        *,
        status: str,
        summary: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Persist the final task state. ``status`` is a
        :class:`TaskStatus` value."""
        from ..database.enums import TaskStatus

        now = datetime.now(timezone.utc)
        task.status = status
        task.finished_at = now
        task.result_summary = redact(summary)
        if extra is not None:
            existing = dict(task.extra or {})
            safe = redact_dict(extra)
            if isinstance(safe, dict):
                existing.update(safe)
            task.extra = existing
        if status == TaskStatus.FAILED.value:
            task.error = redact(summary)
        if status in (
            TaskStatus.COMPLETED.value,
            TaskStatus.PARTIALLY_COMPLETED.value,
        ):
            task.error = None
        await self.session.flush()