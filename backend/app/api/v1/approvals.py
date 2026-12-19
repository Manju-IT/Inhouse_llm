"""Approval API.

Decisions are authoritative. When an approval is granted, the parent
task — if it is still in ``waiting_for_approval`` — is transitioned back
to ``queued`` so the background runner picks it up. The executor then
re-checks the fingerprint against the live approval, executes the step,
and continues.

Fingerprint and expiry checks are enforced server-side. The frontend
cannot grant an approval that has expired or whose payload does not
match the persisted step.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db, get_event_bus, require_session_token
from ...agent.events import AgentEventWriter, EventBus
from ...agent.contracts import compute_invocation_fingerprint
from ...database.enums import ApprovalStatus, TaskEventKind, TaskStatus
from ...database.models import Approval, Task
from ...database.repositories import TaskRepository
from ...errors import NotFoundError
from ...schemas.approvals import (
    ApprovalDecisionRequest,
    ApprovalList,
    ApprovalRead,
)
from ...services.approvals import ApprovalService
from ...services.audit import AuditService


router = APIRouter(prefix="/approvals")


def _check_fingerprint_intact(approval: Approval) -> None:
    """Ensure the approval still has a live fingerprint.

    The executor recomputes and re-verifies fingerprints at execution
    time. This is a second-line check at the API boundary: if the
    persisted approval lost its fingerprint (unexpected), fail closed.
    """
    payload = approval.payload or {}
    tool_id, arguments = payload.get("tool_id"), payload.get("arguments")
    if (not approval.invocation_fingerprint or not isinstance(tool_id,str) or not isinstance(arguments,dict)
            or approval.invocation_fingerprint != compute_invocation_fingerprint(tool_id,arguments)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approval payload does not match its invocation fingerprint.",
        )


def _check_not_expired(approval: Approval) -> None:
    if approval.expires_at is None:
        return
    if (approval.expires_at if approval.expires_at.tzinfo else approval.expires_at.replace(tzinfo=timezone.utc)) <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approval has expired.",
        )


@router.get("", response_model=ApprovalList, summary="List approvals")
async def list_approvals(
    approval_status: ApprovalStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    session: AsyncSession = Depends(get_db),
) -> ApprovalList:
    items = await ApprovalService(session).list_recent(
        status=approval_status, limit=limit
    )
    return ApprovalList(
        items=[ApprovalRead.model_validate(a) for a in items],
        total=len(items),
    )


@router.get(
    "/{approval_id}", response_model=ApprovalRead, summary="Get an approval"
)
async def get_approval(
    approval_id: int,
    session: AsyncSession = Depends(get_db),
) -> ApprovalRead:
    approval = await ApprovalService(session).get(approval_id)
    if approval is None:
        raise NotFoundError(f"Approval not found: {approval_id}")
    return ApprovalRead.model_validate(approval)


@router.post(
    "/{approval_id}/decision",
    response_model=ApprovalRead,
    summary="Decide an approval",
    dependencies=[Depends(require_session_token)],
)
async def decide_approval(
    approval_id: int,
    payload: ApprovalDecisionRequest,
    session: AsyncSession = Depends(get_db),
    bus: EventBus = Depends(get_event_bus),
) -> ApprovalRead:
    service = ApprovalService(session)
    approval = await service.get(approval_id)
    if approval is None:
        raise NotFoundError(f"Approval not found: {approval_id}")

    try:
        new_status = ApprovalStatus(payload.decision)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid decision: {payload.decision}",
        ) from exc

    if approval.status != ApprovalStatus.PENDING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval is not pending: {approval.status}",
        )

    _check_not_expired(approval)
    _check_fingerprint_intact(approval)

    try:
        await service.decide(
            approval,
            new_status=new_status,
            decided_by="user",
            note=payload.note,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    # Emit an approval-decided event and, on grant, requeue the parent task.
    writer = AgentEventWriter(session, bus)
    parent_task_id = approval.task_id
    requeued = False
    if parent_task_id is not None:
        task = await session.get(Task, parent_task_id)
        if task is not None and task.status == TaskStatus.WAITING_FOR_APPROVAL.value:
            if new_status == ApprovalStatus.GRANTED:
                await TaskRepository(session).transition(task, TaskStatus.QUEUED)
                requeued = True
            else:
                await TaskRepository(session).transition(task, TaskStatus.INTERRUPTED,
                    result_summary="The requested action was denied. No further actions were executed.")
                from sqlalchemy import update
                from ...database.models import ExecutionStep
                await session.execute(update(ExecutionStep).where(ExecutionStep.task_id == parent_task_id,
                    ExecutionStep.status == "pending").values(status="skipped", error="User denied the action."))

    await session.commit()

    if parent_task_id is not None:
        try:
            await writer.emit(
                task_id=parent_task_id,
                kind=TaskEventKind.APPROVAL_DECIDED,
                payload={
                    "approval_id": approval.id,
                    "status": approval.status,
                    "requeued": requeued,
                    "note": payload.note,
                },
            )
        except Exception:  # pragma: no cover - defensive
            # Event emission must not fail the request; the decision has
            # already been persisted.
            pass

    # Also record in the general audit log.
    await AuditService(session).record(
        category="approval",
        action=f"decision:{approval.status}",
        message=f"Approval {approval.id} → {approval.status}",
        severity="warning" if new_status == ApprovalStatus.DENIED else "info",
        task_id=parent_task_id,
        details={"requeued": requeued, "note": payload.note},
    )
    await session.commit()

    return ApprovalRead.model_validate(approval)