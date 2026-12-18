"""Python-native filename search provider.

Queries the ``indexed_files`` table with structured filters. This is the
fast, dependency-free provider: it depends only on the index having
been built (which the app runs automatically on startup for approved
roots). If the index is empty, the provider reports
``available=False`` and returns no results — the user can start indexing
from the Knowledge page.
"""

from __future__ import annotations

from typing import AsyncIterator
from pathlib import PurePath

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ...database.models import IndexedFile
from ..providers.base import (
    SearchCancelToken,
    SearchFilters,
    SearchHit,
    SearchProvider,
    filename_match_score,
    path_display,
    tokenize,
)


class PythonNativeProvider(SearchProvider):
    name = "python"

    def __init__(
        self, *, session_factory: async_sessionmaker[AsyncSession]
    ) -> None:
        self.session_factory = session_factory

    def is_available(self) -> tuple[bool, str | None]:
        # Always available — it is our baseline provider. The "index not
        # built yet" state is surfaced as an empty result, not as
        # unavailability, because the provider itself is functional.
        return True, None

    async def search(
        self,
        *,
        query: str,
        filters: SearchFilters,
        limit: int,
        cancel: SearchCancelToken | None = None,
    ) -> AsyncIterator[SearchHit]:
        # Fetch up to 4x ``limit`` candidates because we rank in Python
        # (filename match score depends on the query string). Cap at a
        # reasonable bound so a broad filter does not scan everything.
        scan_limit = min(max(limit * 4, limit), 5000)
        async with self.session_factory() as session:
            stmt = select(IndexedFile)
            where_clauses = [
                IndexedFile.status.in_(("indexed", "stale", "failed")),
            ]

            if filters.file_kinds is not None:
                where_clauses.append(
                    IndexedFile.file_kind.in_(filters.file_kinds)
                )
            if filters.document_kinds is not None:
                where_clauses.append(
                    IndexedFile.document_kind.in_(filters.document_kinds)
                )
            if filters.extensions is not None:
                lowered = tuple(e.lower() for e in filters.extensions)
                where_clauses.append(IndexedFile.extension.in_(lowered))
            if filters.search_root_ids is not None:
                where_clauses.append(
                    IndexedFile.search_root_id.in_(filters.search_root_ids)
                )
            if filters.modified_after is not None:
                where_clauses.append(
                    IndexedFile.modified_at >= filters.modified_after
                )
            if filters.modified_before is not None:
                where_clauses.append(
                    IndexedFile.modified_at <= filters.modified_before
                )
            if filters.min_size_bytes is not None:
                where_clauses.append(
                    IndexedFile.size_bytes >= filters.min_size_bytes
                )
            if filters.max_size_bytes is not None:
                where_clauses.append(
                    IndexedFile.size_bytes <= filters.max_size_bytes
                )

            q = query.strip()
            if q:
                # SQL-side narrowing: substring match on filename.
                tokens = tokenize(q)
                if PurePath(q).suffix and not any(c in q for c in "*?"):
                    where_clauses.append(func.lower(IndexedFile.filename) == q.lower())
                elif tokens:
                    where_clauses.extend(IndexedFile.filename.ilike(f"%{token}%") for token in tokens)

            stmt = stmt.where(and_(*where_clauses)).limit(scan_limit)
            # Prefer most recently modified as a coarse sort.
            stmt = stmt.order_by(
                IndexedFile.modified_at.desc().nullslast(),
                IndexedFile.id.desc(),
            )

            result = await session.execute(stmt)
            rows = list(result.scalars().all())

        emitted = 0
        for row in sorted(rows, key=lambda row: filename_match_score(q, row.filename, row.extension)[0], reverse=True):
            if cancel is not None and cancel.is_cancelled():
                return
            if emitted >= limit:
                return
            score, reason = filename_match_score(
                q, row.filename, row.extension
            )
            if q and score == 0.0:
                # SQL pre-filtered on ILIKE; ranking just confirms.
                continue
            yield SearchHit(
                path=path_display(row.path),
                filename=row.filename,
                extension=row.extension,
                size_bytes=row.size_bytes,
                modified_at=row.modified_at,
                file_kind=row.file_kind,
                document_kind=row.document_kind,
                provider_score=score if q else 0.5,
                provider=self.name,
                match_reason=reason or ("recent" if not q else ""),
            )
            emitted += 1