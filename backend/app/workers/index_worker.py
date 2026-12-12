"""Background index worker.

Responsibilities:

- On startup: transition stale ``running`` ``IndexRun`` rows to
  ``failed`` (they are orphaned by a crash). Ensures default
  ``SearchRoot`` rows exist. Kicks off an initial indexing pass in the
  background so search is populated by the time the user reaches the
  Search page.
- Periodically: if no indexing pass is in flight, trigger an incremental
  pass. This catches changes the watcher missed (e.g. changes made
  while the app was closed, or files under roots the watcher is not
  monitoring).
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..database.repositories import IndexRunRepository
from ..indexing.service import IndexService


logger = logging.getLogger(__name__)


class IndexWorker:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        index_service: IndexService,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.index_service = index_service
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._initial_task: asyncio.Task[None] | None = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        await self._startup_reconciliation()
        if not self.settings.indexing_enabled:
            logger.info("index_worker.disabled")
            return
        # Kick off an initial pass in the background.
        self._initial_task = asyncio.create_task(
            self._initial_pass(), name="index-worker-initial"
        )
        self._task = asyncio.create_task(self._loop(), name="index-worker")
        logger.info(
            "index_worker.started",
            extra={"reconcile_interval": self.settings.watch_reconcile_interval_seconds},
        )

    async def stop(self) -> None:
        self._stop_event.set()
        for task in (self._task, self._initial_task):
            if task is not None and not task.done():
                try:
                    task.cancel()
                except Exception:
                    pass
        for task in (self._task, self._initial_task):
            if task is not None:
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self._task = None
        self._initial_task = None
        logger.info("index_worker.stopped")

    # ------------------------------------------------------------------
    # Startup
    # ------------------------------------------------------------------

    async def _startup_reconciliation(self) -> None:
        async with self.session_factory() as session:
            repo = IndexRunRepository(session)
            count = await repo.mark_stale_running_as_failed()
            await session.commit()
        if count:
            logger.info("index_worker.marked_stale_runs", extra={"count": count})
        try:
            await self.index_service.ensure_roots()
        except Exception:
            logger.exception("index_worker.ensure_roots_failed")

    async def _initial_pass(self) -> None:
        if self.index_service.is_running():
            return
        try:
            await self.index_service.run_now(rebuild=False)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("index_worker.initial_pass_failed")

    # ------------------------------------------------------------------
    # Reconcile loop
    # ------------------------------------------------------------------

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.settings.watch_reconcile_interval_seconds,
                )
                return
            except asyncio.TimeoutError:
                pass
            if self.index_service.is_running():
                continue
            try:
                await self.index_service.run_now(rebuild=False)
            except Exception:
                logger.exception("index_worker.reconcile_failed")