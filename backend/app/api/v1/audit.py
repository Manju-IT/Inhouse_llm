"""Audit log API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db
from ...schemas.audit import AuditEventList, AuditEventRead
from ...services.audit import AuditService


router = APIRouter(prefix="/audit")


@router.get("", response_model=AuditEventList, summary="List recent audit events")
async def list_audit_events(
    limit: int = Query(default=200, ge=1, le=1000),
    task_id: int | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
) -> AuditEventList:
    service = AuditService(session)
    if task_id is not None:
        items = await service.for_task(task_id=task_id, limit=limit)
    else:
        items = await service.list_recent(limit=limit)
    return AuditEventList(
        items=[AuditEventRead.model_validate(e) for e in items],
        total=len(items),
    )