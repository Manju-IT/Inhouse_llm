"""Small, atomic recovery transactions. Never replay an uncertain action."""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from ..database.enums import ObservationStatus, StepStatus, TaskEventKind, TaskStatus, TERMINAL_TASK_STATUSES
from ..database.models import ExecutionStep, Task
from ..database.repositories import TaskEventRepository, TaskRepository

logger = logging.getLogger(__name__)


async def record_terminal_failure(factory, task_id: int, summary: str, *, bus=None,
                                  interrupted: bool = False, include_stage: bool = False):
    """Retry only the database transaction, never the tool invocation."""
    for attempt in range(4):
        try:
            async with factory() as session:
                # Acquire writer reservation before reading task/event state.
                await session.execute(text("BEGIN IMMEDIATE"))
                task = await session.get(Task, task_id)
                if task is None or task.status in {s.value for s in TERMINAL_TASK_STATUSES}:
                    return
                if include_stage:
                    events = await TaskEventRepository(session).list_since(task_id, limit=1000)
                    phase = next((e.payload for e in reversed(events) if e.kind == TaskEventKind.EXECUTION_PHASE.value), {})
                    message = f"{summary} Last recorded stage: {phase.get('stage', 'before routing')} — {phase.get('message', 'No stage recorded')}."
                else:
                    message = summary
                if task.cancel_requested:
                    status = TaskStatus.CANCELLED
                    kind = TaskEventKind.TASK_CANCELLED
                else:
                    status = TaskStatus.INTERRUPTED if interrupted else TaskStatus.FAILED
                    kind = TaskEventKind.TASK_FAILED
                running = list((await session.scalars(select(ExecutionStep).where(
                    ExecutionStep.task_id == task_id, ExecutionStep.status == StepStatus.RUNNING.value
                ))).all())
                from .service import AgentPersistenceService
                for step in running:
                    await AgentPersistenceService(session).complete_step(
                        step, status=StepStatus.FAILED,
                        observation_status=ObservationStatus.TIMEOUT if include_stage else ObservationStatus.FAILED_PERMANENT,
                        error=message + " Review the application before retrying; the action may have partially happened.")
                await TaskRepository(session).transition(task, status, error=message, result_summary=message)
                event = await TaskEventRepository(session).append(task_id=task_id, kind=kind.value, payload={"summary": message, "status": status.value})
                await session.commit()
                if bus:
                    bus.publish(task_id, {"seq": event.seq, "kind": event.kind, "payload": event.payload, "created_at": event.created_at.isoformat()})
                return
        except OperationalError as exc:
            if not any(word in str(exc).lower() for word in ("locked", "busy")) or attempt == 3:
                raise
            logger.warning("task.recovery.sqlite_busy task=%s attempt=%s", task_id, attempt + 1)
            await asyncio.sleep(.25 * (2 ** attempt))


async def recover_orphaned_tasks(factory):
    """Single-backend startup only; running work from the old process is uncertain."""
    async with factory() as session:
        ids = list((await session.scalars(select(Task.id).where(Task.status == TaskStatus.RUNNING.value))).all())
    for task_id in ids:
        await record_terminal_failure(factory, task_id,
            "The previous backend stopped before this task finished. Review any partial actions and submit a new task.",
            interrupted=True)
    return len(ids)
