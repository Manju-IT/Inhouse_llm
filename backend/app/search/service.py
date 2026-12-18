"""Top-level search service.

Combines the four capabilities and returns a single :class:`SearchResults`.
The service is deliberately stateless; the API creates one per request.

Mode semantics:

- ``filename`` — provider-based filename matching only.
- ``content``  — FTS5 content matching only.
- ``mixed``    — filename + content fused via :mod:`.hybrid`.

Semantic search, when enabled, runs on the same query and contributes
additional candidates to the fusion. If it produces zero results, that
is reported via ``SearchResults.semantic_used=False`` — the caller can
then know the query was answered with keyword search only.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..database.enums import SearchMode
from ..database.repositories import IndexedFileRepository
from ..llm.errors import ProviderError
from ..llm.manager import LLMManager
from ..schemas.search import (
    SearchProviderStatusList,
    SearchRequest,
    SearchResult,
    SearchResults,
    SearchSnippet,
)
from .live import search_live
from pathlib import Path
from ..database.models import SearchRoot
from ..security.paths import is_under_any, is_within
from .full_text import ContentHit, search_content
from .hybrid import FusedResult, fuse
from .providers.base import SearchCancelToken, SearchFilters
from .providers.registry import ProviderRegistry
from .ranking import RankingContext, normalize_semantic_cosine
from .semantic import (
    SemanticHit,
    resolve_embedding_model,
    search_semantic,
)


logger = logging.getLogger(__name__)


_DATE_SORT_RE = re.compile(r"^modified_(asc|desc)$")


@dataclass
class _SemanticContribution:
    hits: list[SemanticHit]
    model: str | None
    used: bool


class SearchService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        registry: ProviderRegistry,
        manager: LLMManager,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.registry = registry
        self.manager = manager

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def provider_status(self) -> SearchProviderStatusList:
        report = self.registry.availability_report()
        return SearchProviderStatusList(
            preferred=report["preferred"],
            providers=report["providers"],
        )

    async def search(
        self,
        request: SearchRequest,
        *,
        cancel: SearchCancelToken | None = None,
    ) -> SearchResults:
        filters = self._build_filters(request)
        mode = request.mode
        # Clamp limit to settings max.
        limit = min(max(1, request.limit), self.settings.search_max_limit)
        # Internal candidate pool is larger than the page size to allow
        # scoring and fusion before pagination.
        candidate_limit = max((limit + request.offset) * 4, limit)
        candidate_limit = min(candidate_limit, 5000)
        coverage_complete = False
        warnings = []
        async with self.session_factory() as session:
            stmt = select(SearchRoot).where(SearchRoot.enabled.is_(True))
            if filters.search_root_ids is not None:
                stmt = stmt.where(SearchRoot.id.in_(filters.search_root_ids))
            roots = [r for r in (await session.execute(stmt)).scalars().all() if is_under_any(Path(r.path), self.settings.approved_roots)]
        if not roots:
            warnings.append("No enabled approved search roots. Add folders in Knowledge Index.")


        filename_hits = []
        content_hits: list[ContentHit] = []
        semantic = _SemanticContribution(hits=[], model=None, used=False)

        async with self.session_factory() as session:
            if mode in (SearchMode.FILENAME, SearchMode.MIXED):
                filename_hits, coverage_complete, live_warnings = await search_live(
                    roots, self.settings.approved_roots, request.query, filters,
                    candidate_limit, self.settings.search_max_filename_scan, cancel,
                )
                warnings.extend(live_warnings)
                coverage_complete = coverage_complete and bool(roots)
            if mode in (SearchMode.CONTENT, SearchMode.MIXED):
                content_hits = await search_content(
                    session=session,
                    query=request.query,
                    filters=filters,
                    limit=candidate_limit,
                    cancel=cancel,
                )
            if self._semantic_enabled(request):
                semantic = await self._run_semantic(
                    session=session,
                    query=request.query,
                    filters=filters,
                    cancel=cancel,
                )

        context = RankingContext(
            now=datetime.now(timezone.utc),
            sort_by="relevance",
        )

        if mode == SearchMode.FILENAME:
            fused = self._fuse_filename_only(filename_hits, context)
        elif mode == SearchMode.CONTENT:
            fused = self._fuse_content_only(content_hits, context)
        else:
            fused = fuse(
                filename_hits=filename_hits,
                content_hits=content_hits,
                alpha=self.settings.fusion_alpha,
                limit=candidate_limit,
                context=context,
            )

        if semantic.used and semantic.hits:
            fused = self._apply_semantic(fused, semantic.hits, context)

        # Verify actual paths and enabled search roots before exposing results.
        def allowed(result):
            try:
                path = Path(result.path).resolve(strict=True)
                return path.is_file() and is_under_any(path, self.settings.approved_roots) and any(is_within(path, Path(root.path)) and (root.recursive or path.parent == Path(root.path).resolve()) for root in roots)
            except (OSError, RuntimeError, ValueError):
                return False
        fused = [result for result in fused if allowed(result)]
        # Pagination
        if len(fused) >= self.settings.search_max_limit or len(fused) >= candidate_limit:
            coverage_complete = False
            warnings.append("Result pool may be truncated.")
        total = len(fused)
        page = fused[request.offset : request.offset + limit]

        # Fill snippets for filename-only results from the indexed_files
        # table when requested.
        if request.snippets:
            async with self.session_factory() as session:
                page = await self._enrich_snippets(
                    page, request.snippet_chars, session
                )

        return SearchResults(
            query=request.query,
            mode=mode,
            total=total,
            offset=request.offset,
            limit=limit,
            provider="live" if mode in (SearchMode.FILENAME, SearchMode.MIXED) else "fts5",
            coverage_complete=coverage_complete if mode == SearchMode.FILENAME else False,
            warnings=warnings,
            roots_searched=[r.path for r in roots],
            semantic_used=semantic.used,
            results=[
                SearchResult(
                    path=r.path,
                    filename=r.filename,
                    extension=r.extension,
                    file_kind=r.file_kind,
                    document_kind=r.document_kind,
                    size_bytes=r.size_bytes,
                    modified_at=r.modified_at,
                    score=round(r.score, 4),
                    score_parts=r.score_parts,
                    match_reasons=r.match_reasons,
                    snippets=[
                        SearchSnippet(
                            location_label=s.get("location_label"),
                            text=s.get("text", ""),
                            char_start=s.get("char_start", 0),
                            char_end=s.get("char_end", 0),
                        )
                        for s in r.snippets
                    ],
                    indexed=r.indexed,
                    last_indexed_at=r.last_indexed_at,
                )
                for r in page
            ],
        )

    # ------------------------------------------------------------------
    # Filters
    # ------------------------------------------------------------------

    def _build_filters(self, request: SearchRequest) -> SearchFilters:
        return SearchFilters(
            file_kinds=(
                tuple(k.value for k in request.file_kinds)
                if request.file_kinds else None
            ),
            document_kinds=(
                tuple(k.value for k in request.document_kinds)
                if request.document_kinds else None
            ),
            extensions=(
                tuple(request.extensions) if request.extensions else None
            ),
            search_root_ids=(
                tuple(request.search_root_ids)
                if request.search_root_ids is not None else None
            ),
            modified_after=request.modified_after,
            modified_before=request.modified_before,
            min_size_bytes=request.min_size_bytes,
            max_size_bytes=request.max_size_bytes,
        )

    # ------------------------------------------------------------------
    # Semantic
    # ------------------------------------------------------------------

    def _semantic_enabled(self, request: SearchRequest) -> bool:
        if request.mode == SearchMode.FILENAME:
            return False
        if request.enable_semantic is not None:
            return request.enable_semantic and self.settings.enable_semantic_search
        return self.settings.enable_semantic_search

    async def _run_semantic(
        self,
        *,
        session: AsyncSession,
        query: str,
        filters: SearchFilters,
        cancel: SearchCancelToken | None,
    ) -> _SemanticContribution:
        try:
            model = await resolve_embedding_model(
                manager=self.manager, session=session, settings=self.settings
            )
        except ProviderError:
            model = None
        if not model:
            return _SemanticContribution(hits=[], model=None, used=False)
        try:
            hits = await search_semantic(
                session=session,
                manager=self.manager,
                model=model,
                query=query,
                filters=filters,
                top_k=self.settings.semantic_top_k,
                cancel=cancel,
            )
        except ProviderError as exc:
            logger.info(
                "semantic.search_failed", extra={"error": exc.code}
            )
            return _SemanticContribution(hits=[], model=model, used=False)
        return _SemanticContribution(
            hits=hits, model=model, used=bool(hits)
        )

    # ------------------------------------------------------------------
    # Fusion paths
    # ------------------------------------------------------------------

    def _fuse_filename_only(
        self, hits, context: RankingContext
    ) -> list[FusedResult]:
        return fuse(
            filename_hits=hits,
            content_hits=[],
            alpha=1.0,  # irrelevant; no fusion needed
            limit=self.settings.search_max_limit,
            context=context,
        )

    def _fuse_content_only(
        self, hits: list[ContentHit], context: RankingContext
    ) -> list[FusedResult]:
        return fuse(
            filename_hits=[],
            content_hits=hits,
            alpha=1.0,
            limit=self.settings.search_max_limit,
            context=context,
        )

    def _apply_semantic(
        self,
        fused: list[FusedResult],
        semantic_hits: list[SemanticHit],
        context: RankingContext,
    ) -> list[FusedResult]:
        # Merge by path; keep existing fused entries and add new ones.
        by_path: dict[str, FusedResult] = {r.path: r for r in fused}
        for hit in semantic_hits:
            norm = normalize_semantic_cosine(hit.cosine)
            existing = by_path.get(hit.path)
            if existing is not None:
                existing.score_parts["semantic"] = round(
                    existing.score_parts.get("semantic", 0.0) + norm, 4
                )
                if "semantic match" not in existing.match_reasons:
                    existing.match_reasons.append("semantic match")
                existing.score += 0.15 * norm  # small semantic boost
                continue
            by_path[hit.path] = FusedResult(
                path=hit.path,
                filename=hit.filename,
                extension=hit.extension,
                size_bytes=hit.size_bytes,
                modified_at=hit.modified_at,
                file_kind=hit.file_kind,
                document_kind=hit.document_kind,
                score=0.15 * norm,
                score_parts={
                    "filename": 0.0,
                    "content": 0.0,
                    "semantic": round(norm, 4),
                    "metadata": 0.0,
                    "date_boost": 0.0,
                },
                match_reasons=["semantic match"],
                snippets=[
                    {
                        "location_label": hit.location_label,
                        "text": hit.snippet,
                        "char_start": 0,
                        "char_end": 0,
                    }
                ],
            )
        results = list(by_path.values())
        results.sort(key=lambda r: r.score, reverse=True)
        return results

    # ------------------------------------------------------------------
    # Snippet enrichment
    # ------------------------------------------------------------------

    async def _enrich_snippets(
        self,
        page: list[FusedResult],
        snippet_chars: int,
        session: AsyncSession,
    ) -> list[FusedResult]:
        # Only fill if a result already has no snippet; filename hits do
        # not produce snippets.
        index_repo = IndexedFileRepository(session)
        for result in page:
            if result.snippets:
                continue
            try:
                row = await index_repo.get_by_path(result.path)
            except Exception:
                row = None
            if row is None:
                continue
            result.indexed = True
            # Build a snippet from the first chunk of the file. Bounded
            # by snippet_chars.
            from ..database.models import FileChunk  # local import

            stmt = (
                select(FileChunk)
                .where(FileChunk.file_id == row.id)
                .order_by(FileChunk.chunk_index.asc())
                .limit(1)
            )
            chunk = (await session.execute(stmt)).scalar_one_or_none()
            if chunk is None:
                continue
            text = (chunk.text or "")[:snippet_chars].strip()
            if not text:
                continue
            result.snippets.append(
                {
                    "location_label": chunk.location_label,
                    "text": text,
                    "char_start": 0,
                    "char_end": len(text),
                }
            )
        return page