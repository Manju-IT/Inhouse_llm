"""Audit service.

Every meaningful state-changing action should go through this service so it
appears in the activity log. Writes are redacted before persisting.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..database.enums import AuditSeverity
from ..database.models import AuditEvent
from ..database.repositories import AuditRepository
from ..logging_config import request_id_var
from ..security.redaction import redact, redact_dict


class AuditService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = AuditRepository(session)

    async def record(
        self,
        *,
        category: str,
        action: str,
        message: str = "",
        actor: str = "system",
        severity: AuditSeverity = AuditSeverity.INFO,
        task_id: int | None = None,
        conversation_id: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        return await self.repo.record(
            category=category,
            action=action,
            message=redact(message) or "",
            actor=actor,
            severity=severity,
            task_id=task_id,
            conversation_id=conversation_id,
            request_id=request_id_var.get(),
            details=redact_dict(details) if details else None,
        )

    async def list_recent(self, limit: int = 200) -> list[AuditEvent]:
        return await self.repo.list_recent(limit=limit)

    async def for_task(self, task_id: int, limit: int = 200) -> list[AuditEvent]:
        return await self.repo.for_task(task_id=task_id, limit=limit)