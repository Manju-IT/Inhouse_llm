"""Task API.

Phase 1 endpoints are preserved and unchanged in shape:

- ``POST /tasks``              — create (now enqueues for execution)
- ``GET /tasks``               — list
- ``GET /tasks/{public_id}``   — get
- ``POST /tasks/{public_id}/cancel``   — request cancellation
- ``GET /tasks/{public_id}/steps``     — list execution steps (richer schema)

Phase 3 additions:

- ``GET /tasks/{public_id}/plans``   — list plan revisions
- ``GET /tasks/{public_id}/events``  — list persisted events

The SSE stream for events lives in :mod:`app.api.v1.execution`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db, get_settings_dep, require_session_token
from ...agent.schemas_helpers import (
    plan_to_read,
    task_event_to_read,
    execution_step_to_detail,
)
from ...config import Settings
from ...database.enums import TaskStatus
from ...database.models import AgentPlan, TaskEvent
from ...database.repositories import TaskEventRepository, TaskRepository
from ...errors import NotFoundError
from ...schemas.agent import (
    ExecutionStepDetailList,
    PlanList,
    TaskEventList,
)
from ...schemas.tasks import (
    TaskCancelRequest,
    TaskCreate,
    TaskList,
    TaskRead,
)
from ...services.tasks import TaskService


router = APIRouter(prefix="/tasks")


def _service(session: AsyncSession, settings: Settings) -> TaskService:
    return TaskService(session, settings)


@router.post(
    "",
    response_model=TaskRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a task (queued for execution)",
    dependencies=[Depends(require_session_token)],
)
async def create_task(
    payload: TaskCreate,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> TaskRead:
    service = _service(session, settings)
    task = await service.create_task(
        instruction=payload.instruction,
        conversation_id=payload.conversation_id,
        priority=payload.priority,
        max_iterations=payload.max_iterations,
        max_seconds=payload.max_seconds,
        extra=payload.extra,
    )
    # Phase 3: enqueue for the background runner. This is a deliberate
    # change from Phase 1 (where tasks stayed in 'created' with no
    # executor). The audit log records both events.
    await service.transition(task, TaskStatus.QUEUED)
    await session.commit()
    return TaskRead.model_validate(task)


@router.get("", response_model=TaskList, summary="List recent tasks")
async def list_tasks(
    limit: int = Query(default=50, ge=1, le=500),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> TaskList:
    items = await _service(session, settings).list_recent(limit=limit)
    return TaskList(
        items=[TaskRead.model_validate(t) for t in items],
        total=len(items),
    )


@router.get("/{public_id}", response_model=TaskRead, summary="Get a task")
async def get_task(
    public_id: str,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> TaskRead:
    task = await _service(session, settings).get(public_id)
    if task is None:
        raise NotFoundError(f"Task not found: {public_id}")
    return TaskRead.model_validate(task)


@router.post(
    "/{public_id}/cancel",
    response_model=TaskRead,
    summary="Request cancellation",
    dependencies=[Depends(require_session_token)],
)
async def cancel_task(
    public_id: str,
    payload: TaskCancelRequest,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> TaskRead:
    service = _service(session, settings)
    task = await service.get(public_id)
    if task is None:
        raise NotFoundError(f"Task not found: {public_id}")
    if task.status in {
        TaskStatus.COMPLETED.value,
        TaskStatus.PARTIALLY_COMPLETED.value,
        TaskStatus.FAILED.value,
        TaskStatus.CANCELLED.value,
        TaskStatus.INTERRUPTED.value,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Task is already in terminal state: {task.status}",
        )
    await service.request_cancel(task, reason=payload.reason)
    await session.commit()
    return TaskRead.model_validate(task)


@router.get(
    "/{public_id}/steps",
    response_model=ExecutionStepDetailList,
    summary="List execution steps for a task",
)
async def list_steps(
    public_id: str,
    limit: int = Query(default=500, ge=1, le=2000),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> ExecutionStepDetailList:
    service = _service(session, settings)
    task = await service.get(public_id)
    if task is None:
        raise NotFoundError(f"Task not found: {public_id}")
    steps = await service.list_steps(task, limit=limit)
    return ExecutionStepDetailList(
        items=[execution_step_to_detail(s) for s in steps],
        total=len(steps),
    )


@router.get(
    "/{public_id}/plans",
    response_model=PlanList,
    summary="List plan revisions for a task",
)
async def list_plans(
    public_id: str,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> PlanList:
    service = _service(session, settings)
    task = await service.get(public_id)
    if task is None:
        raise NotFoundError(f"Task not found: {public_id}")

    stmt = (
        select(AgentPlan)
        .where(AgentPlan.task_id == task.id)
        .order_by(AgentPlan.revision.asc())
    )
    result = await session.execute(stmt)
    plans = list(result.scalars().all())
    # Ensure steps are loaded for each plan before serializing.
    for plan in plans:
        await session.refresh(plan, attribute_names=["steps"])
    return PlanList(
        items=[plan_to_read(p) for p in plans],
        total=len(plans),
    )


@router.get(
    "/{public_id}/events",
    response_model=TaskEventList,
    summary="List persisted task events",
)
async def list_events(
    public_id: str,
    since: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=2000),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> TaskEventList:
    service = _service(session, settings)
    task = await service.get(public_id)
    if task is None:
        raise NotFoundError(f"Task not found: {public_id}")
    repo = TaskEventRepository(session)
    events: list[TaskEvent] = await repo.list_since(
        task_id=task.id, since_seq=since, limit=limit
    )
    return TaskEventList(
        items=[task_event_to_read(e) for e in events],
        total=len(events),
    )


# --- Small utilities used above ----------------------------------------

# (Listings in this file use the helpers in app/agent/schemas_helpers.py
#  to keep the serialization logic in one place and reusable by the
#  execution stream module if it ever needs to persist full records.)