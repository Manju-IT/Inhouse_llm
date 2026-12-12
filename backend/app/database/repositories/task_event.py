"""Repository for :class:`~app.database.models.task_event.TaskEvent`."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from .base import BaseRepository
from ..models import TaskEvent


class TaskEventRepository(BaseRepository[TaskEvent]):
    model = TaskEvent

    async def next_seq(self, task_id: int) -> int:
        stmt = select(func.coalesce(func.max(TaskEvent.seq), 0)).where(
            TaskEvent.task_id == task_id
        )
        result = await self.session.execute(stmt)
        return int(result.scalar_one() or 0) + 1

    async def append(
        self,
        *,
        task_id: int,
        kind: str,
        payload: dict[str, Any] | None = None,
    ) -> TaskEvent:
        seq = await self.next_seq(task_id)
        event = TaskEvent(
            task_id=task_id,
            seq=seq,
            kind=kind,
            payload=payload or {},
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def list_since(
        self, task_id: int, since_seq: int = 0, limit: int = 500
    ) -> list[TaskEvent]:
        stmt = (
            select(TaskEvent)
            .where(
                TaskEvent.task_id == task_id,
                TaskEvent.seq > since_seq,
            )
            .order_by(TaskEvent.seq.asc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def last_seq(self, task_id: int) -> int:
        stmt = select(func.coalesce(func.max(TaskEvent.seq), 0)).where(
            TaskEvent.task_id == task_id
        )
        result = await self.session.execute(stmt)
        return int(result.scalar_one() or 0)