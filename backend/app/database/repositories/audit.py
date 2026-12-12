"""Repository for :class:`~app.database.models.audit_event.AuditEvent`."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from .base import BaseRepository
from ..enums import AuditSeverity
from ..models import AuditEvent


class AuditRepository(BaseRepository[AuditEvent]):
    model = AuditEvent

    async def record(
        self,
        *,
        category: str,
        action: str,
        message: str = "",
        actor: str = "system",
        severity: AuditSeverity | str = AuditSeverity.INFO,
        task_id: int | None = None,
        conversation_id: int | None = None,
        request_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        severity_value = (
            severity.value if isinstance(severity, AuditSeverity) else str(severity)
        )
        event = AuditEvent(
            task_id=task_id,
            conversation_id=conversation_id,
            category=category,
            action=action,
            actor=actor,
            severity=severity_value,
            message=message,
            details=details,
            request_id=request_id,
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def list_recent(self, limit: int = 200) -> list[AuditEvent]:
        stmt = (
            select(AuditEvent)
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def for_task(self, task_id: int, limit: int = 200) -> list[AuditEvent]:
        stmt = (
            select(AuditEvent)
            .where(AuditEvent.task_id == task_id)
            .order_by(AuditEvent.created_at.asc(), AuditEvent.id.asc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())