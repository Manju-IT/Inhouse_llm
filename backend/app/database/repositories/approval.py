"""Repository for :class:`~app.database.models.approval.Approval`."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from .base import BaseRepository
from ..enums import ApprovalStatus
from ..models import Approval


class ApprovalRepository(BaseRepository[Approval]):
    model = Approval

    async def list_recent(
        self, *, status: ApprovalStatus | None = None, limit: int = 100
    ) -> list[Approval]:
        stmt = select(Approval)
        if status is not None:
            stmt = stmt.where(Approval.status == status.value)
        stmt = stmt.order_by(
            Approval.requested_at.desc(), Approval.id.desc()
        ).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def decide(
        self,
        approval: Approval,
        *,
        new_status: ApprovalStatus,
        decided_by: str,
        note: str | None,
    ) -> Approval:
        approval.status = new_status.value
        approval.decided_at = datetime.now(timezone.utc)
        approval.decided_by = decided_by
        if note is not None:
            approval.note = note
        await self.session.flush()
        return approval