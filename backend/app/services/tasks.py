"""Task service.

Owns task lifecycle, status transitions, cancellation, and step persistence.
Does not execute tasks — that is the responsibility of the agent orchestrator
(introduced in Phase 3) and the background task runner.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..database.enums import StepKind, StepStatus, TaskStatus
from ..database.models import ExecutionStep, Task
from ..database.repositories import TaskRepository
from ..security.redaction import redact, redact_dict
from .audit import AuditService


class TaskService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.repo = TaskRepository(session)
        self.audit = AuditService(session)

    # --- Creation ------------------------------------------------------
    async def create_task(
        self,
        *,
        instruction: str,
        conversation_id: int | None = None,
        priority: int = 0,
        max_iterations: int | None = None,
        max_seconds: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> Task:
        task = Task(
            public_id=uuid.uuid4().hex,
            conversation_id=conversation_id,
            instruction=redact(instruction) or "",
            status=TaskStatus.CREATED.value,
            priority=priority,
            max_iterations=max_iterations or self.settings.max_tool_iterations,
            max_seconds=max_seconds or self.settings.max_execution_seconds,
            extra=redact_dict(extra) if extra else None,
        )
        await self.repo.add(task)
        await self.audit.record(
            category="task",
            action="created",
            message=f"Task created: {task.public_id}",
            task_id=task.id,
            conversation_id=conversation_id,
            details={"public_id": task.public_id, "priority": priority},
        )
        return task

    # --- Reads ---------------------------------------------------------
    async def get(self, public_id: str) -> Task | None:
        return await self.repo.get_by_public_id(public_id)

    async def list_recent(self, limit: int = 100) -> list[Task]:
        return await self.repo.list_recent(limit=limit)

    async def list_for_conversation(
        self, conversation_id: int, limit: int = 100
    ) -> list[Task]:
        return await self.repo.list_by_conversation(conversation_id, limit)

    # --- State transitions --------------------------------------------
    async def transition(
        self,
        task: Task,
        new_status: TaskStatus,
        *,
        error: str | None = None,
        result_summary: str | None = None,
    ) -> Task:
        await self.repo.transition(
            task,
            new_status,
            error=redact(error) if error else None,
            result_summary=redact(result_summary) if result_summary else None,
        )
        await self.audit.record(
            category="task",
            action=f"status:{new_status.value}",
            message=f"Task {task.public_id} → {new_status.value}",
            task_id=task.id,
            conversation_id=task.conversation_id,
        )
        return task

    async def request_cancel(
        self, task: Task, reason: str | None = None
    ) -> Task:
        await self.repo.request_cancel(task, reason=reason)
        await self.audit.record(
            category="task",
            action="cancel_requested",
            message=f"Cancel requested for task {task.public_id}",
            severity="warning",
            task_id=task.id,
            conversation_id=task.conversation_id,
            details={"reason": redact(reason) if reason else None},
        )
        return task

    # --- Execution steps ----------------------------------------------
    async def record_step(
        self,
        task: Task,
        *,
        kind: StepKind,
        status: StepStatus = StepStatus.PENDING,
        tool_name: str | None = None,
        input_json: dict[str, Any] | None = None,
        output_json: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> ExecutionStep:
        """Append a new step. ``step_index`` is the next integer in the task."""
        # Determine next index from existing steps.
        from sqlalchemy import func, select

        stmt = select(func.coalesce(func.max(ExecutionStep.step_index), -1)).where(
            ExecutionStep.task_id == task.id
        )
        result = await self.session.execute(stmt)
        next_index = int(result.scalar_one() or 0) + 1

        step = ExecutionStep(
            task_id=task.id,
            step_index=next_index,
            kind=kind.value,
            status=status.value,
            tool_name=tool_name,
            input_json=redact_dict(input_json) if input_json else None,
            output_json=redact_dict(output_json) if output_json else None,
            error=redact(error) if error else None,
        )
        self.session.add(step)
        await self.session.flush()
        return step

    async def list_steps(self, task: Task, limit: int = 500) -> list[ExecutionStep]:
        from sqlalchemy import select

        stmt = (
            select(ExecutionStep)
            .where(ExecutionStep.task_id == task.id)
            .order_by(ExecutionStep.step_index.asc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())