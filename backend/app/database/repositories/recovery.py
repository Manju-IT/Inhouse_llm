"""Repository for :class:`~app.database.models.recovery_checkpoint.RecoveryCheckpoint`."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from .base import BaseRepository
from ..models import RecoveryCheckpoint


class RecoveryRepository(BaseRepository[RecoveryCheckpoint]):
    model = RecoveryCheckpoint

    async def latest_for_task(self, task_id: int) -> RecoveryCheckpoint | None:
        stmt = (
            select(RecoveryCheckpoint)
            .where(RecoveryCheckpoint.task_id == task_id)
            .order_by(RecoveryCheckpoint.created_at.desc(), RecoveryCheckpoint.id.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def save(
        self,
        *,
        task_id: int,
        plan_revision: int,
        next_step_index: int | None,
        iteration_count: int,
        tool_call_count: int,
        last_observation_status: str | None = None,
        state: dict[str, Any] | None = None,
    ) -> RecoveryCheckpoint:
        checkpoint = RecoveryCheckpoint(
            task_id=task_id,
            plan_revision=plan_revision,
            next_step_index=next_step_index,
            iteration_count=iteration_count,
            tool_call_count=tool_call_count,
            last_observation_status=last_observation_status,
            state_json=state or {},
        )
        self.session.add(checkpoint)
        await self.session.flush()
        return checkpoint