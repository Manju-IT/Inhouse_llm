"""Repository for :class:`~app.database.models.index_run.IndexRun`."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from .base import BaseRepository
from ..enums import IndexRunStatus
from ..models import IndexRun


class IndexRunRepository(BaseRepository[IndexRun]):
    model = IndexRun

    async def start_run(self) -> IndexRun:
        run = IndexRun(status=IndexRunStatus.RUNNING.value)
        self.session.add(run)
        await self.session.flush()
        return run

    async def get_running(self) -> IndexRun | None:
        stmt = (
            select(IndexRun)
            .where(IndexRun.status == IndexRunStatus.RUNNING.value)
            .order_by(IndexRun.started_at.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def latest(self) -> IndexRun | None:
        stmt = select(IndexRun).order_by(IndexRun.id.desc()).limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def finish_run(
        self,
        run: IndexRun,
        *,
        status: IndexRunStatus,
        error: str | None = None,
    ) -> IndexRun:
        run.status = status.value
        run.finished_at = datetime.now(timezone.utc)
        if error is not None:
            run.error = error
        await self.session.flush()
        return run

    async def mark_stale_running_as_failed(self) -> int:
        """On startup, transition orphaned ``running`` runs to ``failed``."""
        stmt = select(IndexRun).where(IndexRun.status == IndexRunStatus.RUNNING.value)
        result = await self.session.execute(stmt)
        rows = list(result.scalars().all())
        for row in rows:
            row.status = IndexRunStatus.FAILED.value
            row.error = "Interrupted by application restart."
            row.finished_at = datetime.now(timezone.utc)
        if rows:
            await self.session.flush()
        return len(rows)