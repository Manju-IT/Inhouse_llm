"""Repository for :class:`~app.database.models.task.Task`."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from .base import BaseRepository
from ..enums import TERMINAL_TASK_STATUSES, TaskStatus
from ..models import Task


class TaskRepository(BaseRepository[Task]):
    model = Task

    async def get_by_public_id(self, public_id: str) -> Task | None:
        stmt = select(Task).where(Task.public_id == public_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_recent(self, limit: int = 100) -> list[Task]:
        stmt = select(Task).order_by(Task.created_at.desc(), Task.id.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_by_conversation(
        self, conversation_id: int, limit: int = 100
    ) -> list[Task]:
        stmt = (
            select(Task)
            .where(Task.conversation_id == conversation_id)
            .order_by(Task.created_at.desc(), Task.id.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_pickable(self, limit: int = 5) -> list[Task]:
        """Tasks eligible for the background runner to pick up."""
        stmt = (
            select(Task)
            .where(
                Task.status == TaskStatus.QUEUED.value,
                Task.cancel_requested.is_(False),
            )
            .order_by(Task.priority.desc(), Task.created_at.asc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def transition(
        self,
        task: Task,
        new_status: TaskStatus,
        *,
        error: str | None = None,
        result_summary: str | None = None,
    ) -> Task:
        """Move a task to ``new_status`` with appropriate timestamps."""
        now = datetime.now(timezone.utc)
        task.status = new_status.value

        if new_status == TaskStatus.RUNNING and task.started_at is None:
            task.started_at = now
        if new_status in TERMINAL_TASK_STATUSES:
            task.finished_at = now
        if error is not None:
            task.error = error
        if result_summary is not None:
            task.result_summary = result_summary

        await self.session.flush()
        return task

    async def request_cancel(self, task: Task, reason: str | None = None) -> Task:
        task.cancel_requested = True
        if reason:
            task.cancellation_reason = reason
        await self.session.flush()
        return task