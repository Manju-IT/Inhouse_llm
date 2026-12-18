"""The indexer.

Runs a full pass or an incremental pass over specific paths.

- :meth:`run` — walk each root, extract, chunk, reconcile deletions.
- :meth:`run_paths` — process exactly the given paths (used by the
  watcher). For each path: extract + re-chunk if it exists on disk, or
  mark as deleted if it does not. No walk; no deletion reconciliation
  beyond the provided paths.

The indexer is single-threaded per pass; concurrency is managed by
:class:`IndexService`.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..database.enums import (
    ExtractionStatus,
    IndexRunStatus,
    IndexStatus,
)
from ..database.models import IndexRun, SearchRoot
from ..database.repositories import (
    FileChunkRepository,
    IndexRunRepository,
    IndexedFileRepository,
    SearchRootRepository,
)
from ..documents.registry import ExtractorRegistry
from ..documents.types import ExtractionResult
from ..filesystem.safety import should_exclude_file
from ..filesystem.type_detection import detect_from_path, is_indexable
from ..filesystem.types import DiscoveredFile, SearchRootSpec
from ..security.paths import is_under_any
from .chunker import chunk_sections
from .fingerprint import compute_file_fingerprint_from_stat, hash_sections
from .walker import WalkCancelToken, walk_root


logger = logging.getLogger(__name__)


@dataclass
class IndexOutcome:
    run_id: int
    status: str
    total_files: int = 0
    processed_files: int = 0
    indexed_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    deleted_count: int = 0
    chunks_written: int = 0
    error: str | None = None


class Indexer:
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
        self._cancel = WalkCancelToken()

    def cancel(self) -> None:
        self._cancel.cancel()

    # ------------------------------------------------------------------
    # Full pass
    # ------------------------------------------------------------------

    async def run(
        self,
        *,
        search_root_ids: list[int] | None = None,
        rebuild: bool = False,
    ) -> IndexOutcome:
        async with self.session_factory() as session:
            roots = await self._ensure_roots(session, search_root_ids)
            if not roots:
                run = await IndexRunRepository(session).start_run()
                await session.commit()
                repo = IndexRunRepository(session)
                await repo.finish_run(run, status=IndexRunStatus.COMPLETED)
                await session.commit()
                return IndexOutcome(run_id=run.id, status=IndexRunStatus.COMPLETED.value)

            run = await IndexRunRepository(session).start_run()
            await session.commit()
            run_id = run.id

        root_ids = [r.id for r in roots]
        specs = [self._spec_from_row(r) for r in roots]
        logger.info(
            "indexer.run_start",
            extra={"run_id": run_id, "root_count": len(specs), "rebuild": rebuild},
        )

        outcome = IndexOutcome(run_id=run_id, status=IndexRunStatus.RUNNING.value)
        try:
            for root_id, spec in zip(root_ids, specs):
                if self._cancel.is_cancelled():
                    break
                await self._process_root(
                    run_id=run_id, root_id=root_id, spec=spec,
                    rebuild=rebuild, outcome=outcome,
                )
        except Exception as exc:
            logger.exception("indexer.run_failed")
            outcome.error = f"{type(exc).__name__}: {str(exc)[:500]}"
            async with self.session_factory() as session:
                repo = IndexRunRepository(session)
                run_row = await repo.get(run_id)
                if run_row is not None:
                    await repo.finish_run(
                        run_row, status=IndexRunStatus.FAILED, error=outcome.error,
                    )
                    await session.commit()
            outcome.status = IndexRunStatus.FAILED.value
            return outcome

        final_status = (
            IndexRunStatus.CANCELLED
            if self._cancel.is_cancelled() else IndexRunStatus.COMPLETED
        )
        async with self.session_factory() as session:
            repo = IndexRunRepository(session)
            run_row = await repo.get(run_id)
            if run_row is not None:
                await repo.finish_run(run_row, status=final_status, error=outcome.error)
                await session.commit()
        outcome.status = final_status.value
        logger.info(
            "indexer.run_done",
            extra={
                "run_id": run_id, "status": outcome.status,
                "processed": outcome.processed_files,
                "indexed": outcome.indexed_count,
                "skipped": outcome.skipped_count,
                "failed": outcome.failed_count,
                "deleted": outcome.deleted_count,
                "chunks": outcome.chunks_written,
            },
        )
        return outcome

    # ------------------------------------------------------------------
    # Incremental pass (specific paths)
    # ------------------------------------------------------------------

    async def run_paths(
        self,
        paths_by_root: dict[int, list[str] | set[str]],
    ) -> IndexOutcome:
        """Process a specific set of paths.

        Used by the watcher. For each path:

        - If it exists as a file: apply standard exclusions, then
          re-extract and re-chunk. The fast path (fingerprint unchanged
          and indexed) still applies.
        - If it does not exist: mark the indexed row as deleted.
        - If it is a directory: skip (we rely on the watcher emitting
          per-file events).

        No deletion reconciliation beyond the provided paths — the
        periodic reconcile loop covers the rest.
        """
        async with self.session_factory() as session:
            run = await IndexRunRepository(session).start_run()
            await session.commit()
            run_id = run.id

        outcome = IndexOutcome(run_id=run_id, status=IndexRunStatus.RUNNING.value)
        try:
            async with self.session_factory() as session:
                run_row = await session.get(IndexRun, run_id)
                if run_row is None:
                    return outcome
                file_repo = IndexedFileRepository(session)
                chunk_repo = FileChunkRepository(session)

                for root_id, paths in paths_by_root.items():
                    if self._cancel.is_cancelled():
                        run_row.cancel_requested = True
                        break
                    for path_str in paths:
                        if self._cancel.is_cancelled():
                            run_row.cancel_requested = True
                            break
                        await self._process_path(
                            session=session, root_id=root_id, path_str=path_str,
                            file_repo=file_repo, chunk_repo=chunk_repo,
                            run_row=run_row, outcome=outcome,
                        )
                        await session.commit()
                    await asyncio.sleep(0)

                await session.commit()
        except Exception as exc:
            logger.exception("indexer.run_paths_failed")
            outcome.error = f"{type(exc).__name__}: {str(exc)[:500]}"
            outcome.status = IndexRunStatus.FAILED.value

        final_status = (
            IndexRunStatus.CANCELLED
            if self._cancel.is_cancelled() else IndexRunStatus.COMPLETED
        )
        async with self.session_factory() as session:
            repo = IndexRunRepository(session)
            run_row = await repo.get(run_id)
            if run_row is not None:
                await repo.finish_run(run_row, status=final_status, error=outcome.error)
                await session.commit()
        outcome.status = final_status.value
        return outcome

    async def _process_path(
        self,
        *,
        session: AsyncSession,
        root_id: int,
        path_str: str,
        file_repo: IndexedFileRepository,
        chunk_repo: FileChunkRepository,
        run_row: IndexRun,
        outcome: IndexOutcome,
    ) -> None:
        path = Path(path_str)
        if not path.is_file():
            row = await file_repo.get_by_path(path_str)
            if row is not None and row.status != IndexStatus.DELETED.value:
                await chunk_repo.delete_for_file(row.id)
                await file_repo.mark_deleted(row)
                outcome.deleted_count += 1
                run_row.deleted_count += 1
            return

        info = detect_from_path(path)
        if should_exclude_file(
            path.name, info.extension, include_hidden=False
        ):
            return

        try:
            stat_result = path.stat()
        except OSError:
            return

        modified_at = (
            datetime.fromtimestamp(stat_result.st_mtime, tz=timezone.utc)
            if stat_result.st_mtime else None
        )
        discovered = DiscoveredFile(
            path=path.resolve(strict=False),
            size_bytes=int(stat_result.st_size),
            modified_at=modified_at,
            extension=info.extension,
            file_kind=info.file_kind,
            document_kind=info.document_kind,
            language=info.language,
        )
        outcome.processed_files += 1
        run_row.processed_files += 1
        run_row.processed_bytes += discovered.size_bytes
        run_row.current_path = path_str
        try:
            await self._process_one(
                session=session, root_id=root_id, discovered=discovered,
                rebuild=False, file_repo=file_repo, chunk_repo=chunk_repo,
                run_row=run_row, outcome=outcome,
            )
        except Exception:
            await session.rollback()
            await session.refresh(run_row)
            run_row.failed_count += 1
            outcome.failed_count += 1
            logger.exception("indexer.path_failed", extra={"path": path_str[:200]})

    # ------------------------------------------------------------------
    # Roots
    # ------------------------------------------------------------------

    async def _ensure_roots(
        self, session: AsyncSession, requested_ids: list[int] | None
    ) -> list[SearchRoot]:
        repo = SearchRootRepository(session)
        all_rows = await repo.list_all_sorted()
        if not all_rows:
            for path in self.settings.approved_roots:
                if path.is_dir():
                    await repo.upsert_default(path, label=path.name)
            await session.commit()
            all_rows = await repo.list_all_sorted()

        if requested_ids is None:
            return [r for r in all_rows if r.enabled]

        wanted = set(requested_ids)
        selected = [r for r in all_rows if r.id in wanted and r.enabled]
        verified: list[SearchRoot] = []
        for row in selected:
            try:
                path = Path(row.path).resolve(strict=True)
            except OSError:
                continue
            if not is_under_any(path, self.settings.approved_roots):
                continue
            verified.append(row)
        return verified

    @staticmethod
    def _spec_from_row(row: SearchRoot) -> SearchRootSpec:
        return SearchRootSpec(
            path=Path(row.path), enabled=row.enabled, recursive=row.recursive,
            follow_symlinks=row.follow_symlinks, include_hidden=row.include_hidden,
            include_extensions=(
                tuple(row.include_extensions) if row.include_extensions else None
            ),
            exclude_directories=(
                tuple(row.exclude_directories) if row.exclude_directories else None
            ),
            exclude_extensions=(
                tuple(row.exclude_extensions) if row.exclude_extensions else None
            ),
            extra=dict(row.extra or {}),
        )

    # ------------------------------------------------------------------
    # Per-root walk (unchanged from Part 3)
    # ------------------------------------------------------------------

    async def _process_root(
        self, *, run_id: int, root_id: int, spec: SearchRootSpec,
        rebuild: bool, outcome: IndexOutcome,
    ) -> None:
        started_at = await self._run_started_at(run_id)
        files = walk_root(
            spec, self.settings, cancel=self._cancel,
            max_files=self.settings.search_max_filename_scan,
        )
        batch: list[DiscoveredFile] = []
        batch_size = self.settings.index_batch_size
        for discovered in files:
            if self._cancel.is_cancelled():
                break
            batch.append(discovered)
            if len(batch) >= batch_size:
                await self._process_batch(
                    run_id=run_id, root_id=root_id, batch=batch,
                    rebuild=rebuild, outcome=outcome,
                )
                batch = []
                await asyncio.sleep(0)
        if batch and not self._cancel.is_cancelled():
            await self._process_batch(
                run_id=run_id, root_id=root_id, batch=batch,
                rebuild=rebuild, outcome=outcome,
            )
        if not self._cancel.is_cancelled() and started_at is not None:
            await self._reconcile_deleted(
                run_id=run_id, root_id=root_id,
                started_at=started_at, outcome=outcome,
            )

    async def _run_started_at(self, run_id: int) -> datetime | None:
        async with self.session_factory() as session:
            run = await session.get(IndexRun, run_id)
            return run.started_at if run else None

    async def _process_batch(
        self, *, run_id: int, root_id: int, batch: list[DiscoveredFile],
        rebuild: bool, outcome: IndexOutcome,
    ) -> None:
        async with self.session_factory() as session:
            run_row = await session.get(IndexRun, run_id)
            if run_row is None:
                return
            if run_row.cancel_requested:
                self._cancel.cancel()
                return

            file_repo = IndexedFileRepository(session)
            chunk_repo = FileChunkRepository(session)

            for discovered in batch:
                if self._cancel.is_cancelled():
                    break
                run_row.processed_files += 1
                run_row.processed_bytes += discovered.size_bytes
                run_row.current_path = str(discovered.path)
                try:
                    await self._process_one(
                        session=session, root_id=root_id, discovered=discovered,
                        rebuild=rebuild, file_repo=file_repo,
                        chunk_repo=chunk_repo, run_row=run_row, outcome=outcome,
                    )
                except Exception:
                    # Do not continue on a failed SQLAlchemy transaction.
                    await session.rollback()
                    logger.exception("indexer.file_failed", extra={"path": str(discovered.path)[:200]})
                    await session.refresh(run_row)
                    outcome.failed_count += 1
                    run_row.failed_count += 1
                await session.commit()
                await asyncio.sleep(0)

            outcome.total_files = run_row.total_files
            outcome.processed_files = run_row.processed_files
            outcome.indexed_count = run_row.indexed_count
            outcome.skipped_count = run_row.skipped_count
            outcome.failed_count = run_row.failed_count
            outcome.deleted_count = run_row.deleted_count
            outcome.chunks_written = run_row.chunks_written
            await session.commit()

    async def _process_one(
        self, *, session: AsyncSession, root_id: int,
        discovered: DiscoveredFile, rebuild: bool,
        file_repo: IndexedFileRepository, chunk_repo: FileChunkRepository,
        run_row: IndexRun, outcome: IndexOutcome,
    ) -> None:
        path_str = str(discovered.path)
        try:
            stat_result = discovered.path.stat()
        except OSError:
            outcome.failed_count += 1
            run_row.failed_count += 1
            return

        fingerprint = compute_file_fingerprint_from_stat(stat_result)
        existing = await file_repo.get_by_path(path_str)
        now = datetime.now(timezone.utc)

        # Extraction can take 30s per document. Never hold a SQLite write
        # transaction during document IO (including the run progress update).
        unchanged = (not rebuild and existing is not None
                     and existing.file_fingerprint == fingerprint
                     and existing.status == IndexStatus.INDEXED.value)
        result = None
        if not unchanged and discovered.size_bytes <= self.settings.index_max_file_size_bytes and is_indexable(discovered.file_kind):
            await session.commit()
            result = await self._extract(discovered.path, discovered.document_kind)
        row = await file_repo.upsert_file(
            path=path_str, filename=discovered.path.name,
            extension=discovered.extension, size_bytes=discovered.size_bytes,
            modified_at=discovered.modified_at, file_kind=discovered.file_kind,
            document_kind=discovered.document_kind, search_root_id=root_id,
        )
        run_row.total_files += 1

        if (
            not rebuild
            and existing is not None
            and existing.file_fingerprint == fingerprint
            and existing.status == IndexStatus.INDEXED.value
        ):
            row.last_indexed_at = now
            outcome.skipped_count += 1
            run_row.skipped_count += 1
            return

        if discovered.size_bytes > self.settings.index_max_file_size_bytes:
            await file_repo.update_extraction(
                row, status=IndexStatus.INDEXED,
                extraction_status=ExtractionStatus.TOO_LARGE.value,
                file_fingerprint=fingerprint, chunk_count=0, last_error=None,
            )
            await chunk_repo.delete_for_file(row.id)
            outcome.indexed_count += 1
            run_row.indexed_count += 1
            return

        if not is_indexable(discovered.file_kind):
            await file_repo.update_extraction(
                row, status=IndexStatus.INDEXED,
                extraction_status=ExtractionStatus.UNSUPPORTED.value,
                file_fingerprint=fingerprint, chunk_count=0, last_error=None,
            )
            await chunk_repo.delete_for_file(row.id)
            outcome.indexed_count += 1
            run_row.indexed_count += 1
            return

        assert result is not None
        if result.status == ExtractionStatus.ERROR:
            await file_repo.update_extraction(
                row, status=IndexStatus.FAILED,
                extraction_status=result.status.value,
                file_fingerprint=fingerprint, chunk_count=0,
                last_error=result.error_message,
            )
            await chunk_repo.delete_for_file(row.id)
            outcome.failed_count += 1
            run_row.failed_count += 1
            return

        if result.status in (
            ExtractionStatus.UNSUPPORTED,
            ExtractionStatus.TOO_LARGE,
            ExtractionStatus.TIMED_OUT,
        ):
            await file_repo.update_extraction(
                row, status=IndexStatus.INDEXED,
                extraction_status=result.status.value,
                file_fingerprint=fingerprint, chunk_count=0, last_error=None,
            )
            await chunk_repo.delete_for_file(row.id)
            outcome.indexed_count += 1
            run_row.indexed_count += 1
            return

        text_hash = hash_sections([s.text for s in result.sections])
        if (
            existing is not None and not rebuild
            and existing.extracted_text_hash == text_hash
            and existing.status == IndexStatus.INDEXED.value
        ):
            await file_repo.update_extraction(
                row, status=IndexStatus.INDEXED,
                extraction_status=result.status.value,
                file_fingerprint=fingerprint,
                extracted_text_hash=text_hash, last_error=None,
            )
            outcome.skipped_count += 1
            run_row.skipped_count += 1
            return

        await chunk_repo.delete_for_file(row.id)
        chunk_dicts = chunk_sections(
            result.sections,
            chunk_size_chars=self.settings.index_chunk_size_chars,
            overlap_chars=self.settings.index_chunk_overlap_chars,
        )
        await chunk_repo.bulk_insert(row.id, chunk_dicts)
        await file_repo.update_extraction(
            row,
            status=(
                IndexStatus.INDEXED
                if result.status == ExtractionStatus.SUCCESS
                else IndexStatus.EXCLUDED
            ),
            extraction_status=result.status.value,
            file_fingerprint=fingerprint, extracted_text_hash=text_hash,
            chunk_count=len(chunk_dicts), word_count=result.total_words,
            char_count=result.total_chars, truncated=result.truncated,
            page_count=result.page_count, sheet_count=result.sheet_count,
            slide_count=result.slide_count, language=result.language,
            last_error=None,
        )
        outcome.indexed_count += 1
        run_row.indexed_count += 1
        run_row.chunks_written += len(chunk_dicts)

    async def _extract(
        self, path: Path, document_kind: str
    ) -> ExtractionResult:
        loop = asyncio.get_running_loop()
        try:
            return await asyncio.wait_for(
                loop.run_in_executor(None, self._extract_sync, path, document_kind),
                timeout=self.settings.index_extractor_timeout_seconds,
            )
        except asyncio.TimeoutError:
            return ExtractionResult(
                status=ExtractionStatus.TIMED_OUT,
                document_kind=document_kind,
                error_message=(
                    f"extractor exceeded {self.settings.index_extractor_timeout_seconds}s"
                ),
            )

    def _extract_sync(self, path: Path, document_kind: str) -> ExtractionResult:
        return self.registry.extract(
            path, document_kind,
            max_chars=self.settings.index_max_extracted_chars,
            max_size_bytes=self.settings.index_max_file_size_bytes,
        )

    async def _reconcile_deleted(
        self, *, run_id: int, root_id: int,
        started_at: datetime, outcome: IndexOutcome,
    ) -> None:
        from ..database.models import IndexedFile

        async with self.session_factory() as session:
            run_row = await session.get(IndexRun, run_id)
            if run_row is None or run_row.cancel_requested:
                return
            stmt = select(IndexedFile).where(
                IndexedFile.search_root_id == root_id,
                IndexedFile.status != IndexStatus.DELETED.value,
                (IndexedFile.last_indexed_at.is_(None))
                | (IndexedFile.last_indexed_at < started_at),
            )
            stale = list((await session.execute(stmt)).scalars().all())
            if not stale:
                return
            chunk_repo = FileChunkRepository(session)
            file_repo = IndexedFileRepository(session)
            for row in stale:
                await chunk_repo.delete_for_file(row.id)
                await file_repo.mark_deleted(row)
                outcome.deleted_count += 1
                run_row.deleted_count += 1
            await session.commit()