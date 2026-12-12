"""Approval service."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ..database.enums import ApprovalStatus
from ..database.models import Approval
from ..database.repositories import ApprovalRepository
from .audit import AuditService


class ApprovalService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ApprovalRepository(session)
        self.audit = AuditService(session)

    async def get(self, approval_id: int) -> Approval | None:
        return await self.repo.get(approval_id)

    async def list_recent(
        self, *, status: ApprovalStatus | None = None, limit: int = 100
    ) -> list[Approval]:
        return await self.repo.list_recent(status=status, limit=limit)

    async def decide(
        self,
        approval: Approval,
        *,
        new_status: ApprovalStatus,
        decided_by: str = "user",
        note: str | None = None,
    ) -> Approval:
        if approval.status != ApprovalStatus.PENDING.value:
            raise ValueError("Approval is not in pending state.")
        await self.repo.decide(
            approval,
            new_status=new_status,
            decided_by=decided_by,
            note=note,
        )
        await self.audit.record(
            category="approval",
            action=f"decided:{new_status.value}",
            message=f"Approval {approval.id} → {new_status.value}",
            severity="warning" if new_status == ApprovalStatus.DENIED else "info",
            task_id=approval.task_id,
        )
        return approval