"""Index service — the API/worker/watcher-facing wrapper around :class:`Indexer`."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..database.enums import IndexRunStatus
from ..database.models import IndexRun, SearchRoot
from ..database.repositories import IndexRunRepository, IndexedFileRepository, SearchRootRepository
from ..documents.registry import ExtractorRegistry
from .indexer import Indexer, IndexOutcome


logger = logging.getLogger(__name__)


@dataclass
class SummarySnapshot:
    total_files: int
    by_status: dict[str, int]
    total_chunks: int
    total_bytes: int
    search_root_count: int


class IndexService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        extractor_registry: ExtractorRegistry,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.registry = extractor_registry
        self._active_indexer: Indexer | None = None
        self._active_task: asyncio.Task[IndexOutcome] | None = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Full pass
    # ------------------------------------------------------------------

    async def run_now(
        self,
        *,
        search_root_ids: list[int] | None = None,
        rebuild: bool = False,
    ) -> IndexOutcome:
        async with self._lock:
            indexer = Indexer(
                session_factory=self.session_factory,
                settings=self.settings,
                extractor_registry=self.registry,
            )
            self._active_indexer = indexer
            try:
                return await indexer.run(
                    search_root_ids=search_root_ids, rebuild=rebuild
                )
            finally:
                self._active_indexer = None

    def start_background(
        self,
        *,
        search_root_ids: list[int] | None = None,
        rebuild: bool = False,
    ) -> bool:
        if self._active_task is not None and not self._active_task.done():
            return False
        self._active_task = asyncio.create_task(
            self._background_run(search_root_ids, rebuild), name="indexer-pass",
        )
        return True

    async def _background_run(
        self, search_root_ids: list[int] | None, rebuild: bool
    ) -> IndexOutcome:
        async with self._lock:
            indexer = Indexer(
                session_factory=self.session_factory,
                settings=self.settings,
                extractor_registry=self.registry,
            )
            self._active_indexer = indexer
            try:
                return await indexer.run(
                    search_root_ids=search_root_ids, rebuild=rebuild
                )
            finally:
                self._active_indexer = None

    # ------------------------------------------------------------------
    # Incremental pass (used by the watcher)
    # ------------------------------------------------------------------

    async def run_paths(
        self, paths_by_root: dict[int, list[str] | set[str]]
    ) -> IndexOutcome:
        async with self._lock:
            indexer = Indexer(
                session_factory=self.session_factory,
                settings=self.settings,
                extractor_registry=self.registry,
            )
            self._active_indexer = indexer
            try:
                return await indexer.run_paths(paths_by_root)
            finally:
                self._active_indexer = None

    # ------------------------------------------------------------------
    # Control
    # ------------------------------------------------------------------

    def cancel(self) -> bool:
        if self._active_indexer is None:
            return False
        self._active_indexer.cancel()
        return True

    def is_running(self) -> bool:
        if self._active_task is not None and not self._active_task.done():
            return True
        return self._lock.locked()

    # ------------------------------------------------------------------
    # Status / summary
    # ------------------------------------------------------------------

    async def current_run(self) -> IndexRun | None:
        async with self.session_factory() as session:
            return await IndexRunRepository(session).get_running()

    async def latest_run(self) -> IndexRun | None:
        async with self.session_factory() as session:
            return await IndexRunRepository(session).latest()

    async def list_recent_runs(self, limit: int = 20) -> list[IndexRun]:
        async with self.session_factory() as session:
            stmt = select(IndexRun).order_by(IndexRun.id.desc()).limit(limit)
            return list((await session.execute(stmt)).scalars().all())

    async def request_cancel_run(self, run_id: int) -> bool:
        async with self.session_factory() as session:
            run = await session.get(IndexRun, run_id)
            if run is None or run.status != IndexRunStatus.RUNNING.value:
                return False
            run.cancel_requested = True
            await session.commit()
        self.cancel()
        return True

    async def summary(self) -> SummarySnapshot:
        async with self.session_factory() as session:
            raw = await IndexedFileRepository(session).summary()
            root_count = await session.scalar(
                select(func.count()).select_from(SearchRoot)
            )
            return SummarySnapshot(
                total_files=raw["total_files"], by_status=raw["by_status"],
                total_chunks=raw["total_chunks"], total_bytes=raw["total_bytes"],
                search_root_count=int(root_count or 0),
            )

    async def ensure_roots(self) -> int:
        async with self.session_factory() as session:
            repo = SearchRootRepository(session)
            existing = await repo.list_all_sorted()
            if existing:
                return 0
            created = 0
            for path in self.settings.approved_roots:
                if path.is_dir():
                    await repo.upsert_default(path, label=path.name)
                    created += 1
            await session.commit()
            return created

    def supported_formats(self) -> dict[str, list[str]]:
        report = self.registry.availability_report()
        available_kinds: set[str] = set()
        for info in report.values():
            if not info["available"]:
                continue
            for kind in info["document_kinds"]:
                available_kinds.add(kind)
        return {
            "document_kinds": sorted(available_kinds),
            "file_kinds": ["document", "source_code"],
        }