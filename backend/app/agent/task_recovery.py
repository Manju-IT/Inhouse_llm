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


async def expire_waiting_approvals(factory, *, bus=None):
    """Terminate stale approval waits without requeueing or running input.

    Read candidates first so idle polling acquires no writer reservation.
    Recheck latest approval and parent status under SQLite's writer lock:
    a concurrently granted decision that requeued its parent wins.
    """
    from datetime import datetime, timezone
    from sqlalchemy import update
    from ..database.enums import ApprovalStatus
    from ..database.models import Approval
    now=datetime.now(timezone.utc)
    async with factory() as session:
        ids=list((await session.scalars(select(Approval.task_id).join(Task,Task.id==Approval.task_id).where(
            Task.status==TaskStatus.WAITING_FOR_APPROVAL.value,
            Approval.status.in_([ApprovalStatus.PENDING.value,ApprovalStatus.EXPIRED.value]),
            Approval.expires_at.is_not(None),Approval.expires_at<=now
        ).distinct().limit(100))).all())
    if not ids:
        return 0
    published=[]
    async with factory() as session:
        await session.execute(text("BEGIN IMMEDIATE"))
        for tid in ids:
            task=await session.get(Task,tid)
            if task is None or task.status!=TaskStatus.WAITING_FOR_APPROVAL.value:
                continue
            approval=(await session.scalars(select(Approval).where(Approval.task_id==tid).order_by(Approval.id.desc()).limit(1))).first()
            if approval is None or approval.status not in {ApprovalStatus.PENDING.value,ApprovalStatus.EXPIRED.value} or approval.expires_at is None:
                continue
            expiry=approval.expires_at if approval.expires_at.tzinfo else approval.expires_at.replace(tzinfo=timezone.utc)
            if expiry>now:
                continue
            approval.status=ApprovalStatus.EXPIRED.value
            approval.decided_at=now;approval.decided_by="system";approval.note="Expired automatically."
            summary="Approval expired. The pending action was not executed. Submit a fresh task if still needed."
            await TaskRepository(session).transition(task,TaskStatus.INTERRUPTED,result_summary=summary)
            await session.execute(update(ExecutionStep).where(ExecutionStep.task_id==tid,ExecutionStep.status==StepStatus.PENDING.value).values(status=StepStatus.SKIPPED.value,error=summary))
            repo=TaskEventRepository(session)
            for kind,payload in [(TaskEventKind.APPROVAL_DECIDED,{"approval_id":approval.id,"status":"expired","requeued":False}),
                                 (TaskEventKind.TASK_FAILED,{"status":"interrupted","summary":summary})]:
                event=await repo.append(task_id=tid,kind=kind.value,payload=payload)
                published.append((tid,{"seq":event.seq,"kind":event.kind,"payload":event.payload,"created_at":event.created_at.isoformat()}))
        await session.commit()
    if bus:
        for tid,event in published:
            bus.publish(tid,event)
    return len(published)//2
