"""Filesystem watcher.

Wraps ``watchdog`` to emit incremental indexing runs on file changes.

Design:

- One observer per process. Schedules a handler per enabled search
  root. Watchdog runs its callbacks on its own thread; we push paths
  into a thread-safe pending set.
- A single asyncio flush task wakes every ``watch_debounce_seconds``,
  drains the pending set, and invokes ``IndexService.run_paths``.
- If the queue overflows ``watch_queue_max``, we drop the pending set
  and mark an overflow; the next flush triggers a full ``run_now`` (a
  full incremental pass) instead of a targeted one. This bounds memory.
- Pause/resume is exposed for future UIs.

If ``watchdog`` is not installed, ``start()`` logs a warning and
returns. The periodic reconcile loop in :mod:`app.workers.index_worker`
continues to detect changes on its own schedule.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..database.repositories import SearchRootRepository
from .service import IndexService


logger = logging.getLogger(__name__)


try:
    from watchdog.events import FileSystemEventHandler  # type: ignore
    from watchdog.observers import Observer  # type: ignore
    _WATCHDOG_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    FileSystemEventHandler = object  # type: ignore
    Observer = None  # type: ignore
    _WATCHDOG_AVAILABLE = False


_WATCH_EVENTS = frozenset({"created", "modified", "moved", "deleted"})


class FilesystemWatcher:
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
        self._observer = None
        self._flush_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._pending: dict[int, set[str]] = {}
        self._lock = threading.Lock()
        self._overflow = False
        self._paused = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        if not self.settings.watch_enabled:
            logger.info("watcher.disabled")
            return
        if not _WATCHDOG_AVAILABLE:
            logger.warning("watcher.watchdog_missing")
            return
        async with self.session_factory() as session:
            roots = await SearchRootRepository(session).list_enabled()
        if not roots:
            logger.info("watcher.no_roots")
            return

        self._observer = Observer()
        scheduled = 0
        for root in roots:
            try:
                handler = _make_handler(self, root.id)
                self._observer.schedule(handler, root.path, recursive=root.recursive)
                scheduled += 1
            except Exception:
                logger.exception(
                    "watcher.schedule_failed", extra={"path": root.path}
                )
        try:
            self._observer.start()
        except Exception:
            logger.exception("watcher.start_failed")
            self._observer = None
            return
        self._flush_task = asyncio.create_task(self._flush_loop(), name="watcher-flush")
        logger.info("watcher.started", extra={"roots": scheduled})

    async def stop(self) -> None:
        self._stop_event.set()
        if self._flush_task is not None:
            try:
                await self._flush_task
            except Exception:
                logger.exception("watcher.flush_task_error")
            self._flush_task = None
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=5.0)
            except Exception:  # pragma: no cover - defensive
                logger.exception("watcher.observer_stop_failed")
            self._observer = None
        logger.info("watcher.stopped")

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    # ------------------------------------------------------------------
    # Enqueue (called from watchdog thread)
    # ------------------------------------------------------------------

    def enqueue(self, root_id: int, path: str) -> None:
        if self._paused:
            return
        with self._lock:
            bucket = self._pending.setdefault(root_id, set())
            bucket.add(path)
            total = sum(len(s) for s in self._pending.values())
            if total > self.settings.watch_queue_max:
                self._overflow = True

    # ------------------------------------------------------------------
    # Flush loop
    # ------------------------------------------------------------------

    async def _flush_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.settings.watch_debounce_seconds,
                )
                return
            except asyncio.TimeoutError:
                pass
            try:
                await self._flush()
            except Exception:
                logger.exception("watcher.flush_failed")

    async def _flush(self) -> None:
        with self._lock:
            pending = self._pending
            self._pending = {}
            overflow = self._overflow
            self._overflow = False

        if self._paused:
            # Discard if paused; the periodic reconcile loop will catch up.
            return

        if overflow:
            logger.warning("watcher.queue_overflow", extra={"action": "full_rescan"})
            try:
                await self.index_service.run_now(rebuild=False)
            except Exception:
                logger.exception("watcher.overflow_rescan_failed")
            return

        if not pending:
            return
        try:
            await self.index_service.run_paths(
                {rid: list(paths) for rid, paths in pending.items()}
            )
        except Exception:
            logger.exception("watcher.run_paths_failed")


# ---------------------------------------------------------------------
# Handler factory
# ---------------------------------------------------------------------


def _make_handler(watcher: FilesystemWatcher, root_id: int):
    class _Handler(FileSystemEventHandler):  # type: ignore[misc]
        def on_any_event(self, event) -> None:  # noqa: ANN001
            try:
                if getattr(event, "is_directory", False):
                    return
                etype = getattr(event, "event_type", "")
                if etype not in _WATCH_EVENTS:
                    return
                src = getattr(event, "src_path", None) or getattr(event, "path", None)
                if src:
                    watcher.enqueue(root_id, str(src))
                if etype == "moved":
                    dest = getattr(event, "dest_path", None)
                    if dest:
                        watcher.enqueue(root_id, str(dest))
            except Exception:  # pragma: no cover - defensive
                # Watchdog callbacks must never raise.
                pass

    return _Handler()