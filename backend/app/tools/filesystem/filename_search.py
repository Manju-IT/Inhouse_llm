"""Filename search tool backed by :class:`SearchService`."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from sqlalchemy import select
from ...database.models import SearchRoot
from ...security.paths import is_under_any
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel, SearchMode
from ...schemas.search import SearchRequest
from ...tools.base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import iso


_FileKind = Literal[
    "document", "source_code", "image", "audio", "video",
    "archive", "binary", "other",
]
_DocumentKind = Literal[
    "pdf", "docx", "xlsx", "pptx", "txt", "markdown", "csv",
    "json", "xml", "html", "source_code", "archive", "unknown",
]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    folder_scope: Literal["desktop", "documents", "downloads"] | None = None
    file_kinds: list[_FileKind] | None = None
    document_kinds: list[_DocumentKind] | None = None
    extensions: list[str] | None = None
    modified_after: datetime | None = None
    modified_before: datetime | None = None
    min_size_bytes: int | None = Field(default=None, ge=0)
    max_size_bytes: int | None = Field(default=None, ge=0)
    limit: int = Field(default=20, ge=1, le=200)


class _ResultItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    filename: str
    extension: str
    file_kind: str
    document_kind: str
    size_bytes: int
    modified_at: str | None
    match_reason: str | None
    score: float


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    provider: str
    results: list[_ResultItem]
    total: int
    coverage_complete: bool = False
    warnings: list[str] = Field(default_factory=list)
    roots_searched: list[str] = Field(default_factory=list)


class SearchFilesTool(Tool):
    id = "filesystem.search_files"
    name = "Search files by name"
    description = (
        "Search approved local files by filename, including unindexed files. Returns up to ``limit`` results "
        "with match reasons and scores. Use this for objectives like "
        '"find my resume" when the user knows part of the filename.'
    )
    category = "filesystem"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 30.0
    input_schema = _Input  # type: ignore[assignment]
    output_schema = _Output  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _Input, context: ToolContext
    ) -> _Output:
        service = context.services.search_service
        if service is None:
            raise ToolPermanentError(
                "Search service is not available.", code="unavailable"
            )
        root_ids = None
        if arguments.folder_scope:
            async with context.session_factory() as session:
                roots = (await session.execute(select(SearchRoot).where(SearchRoot.enabled.is_(True)))).scalars().all()
                root_ids = [root.id for root in roots
                            if Path(root.path).name.casefold() == arguments.folder_scope
                            and is_under_any(Path(root.path), context.settings.approved_roots)]
            if not root_ids:
                raise ToolPermanentError(
                    f"No enabled approved {arguments.folder_scope} search root. Add it in Knowledge Index.",
                    code="search_root_unavailable",
                )
        request = SearchRequest(
            search_root_ids=root_ids,
            query=arguments.query,
            mode=SearchMode.FILENAME,
            limit=arguments.limit,
            file_kinds=arguments.file_kinds or None,  # type: ignore[arg-type]
            document_kinds=arguments.document_kinds or None,  # type: ignore[arg-type]
            extensions=arguments.extensions,
            modified_after=arguments.modified_after,
            modified_before=arguments.modified_before,
            min_size_bytes=arguments.min_size_bytes,
            max_size_bytes=arguments.max_size_bytes,
            enable_semantic=False,
            snippets=False,
        )
        results = await service.search(request)
        return _Output(
            query=results.query,
            provider=results.provider,
            results=[
                _ResultItem(
                    path=r.path,
                    filename=r.filename,
                    extension=r.extension,
                    file_kind=r.file_kind.value,
                    document_kind=r.document_kind.value,
                    size_bytes=r.size_bytes,
                    modified_at=iso(r.modified_at),
                    match_reason=", ".join(r.match_reasons) or None,
                    score=r.score,
                )
                for r in results.results
            ],
            total=results.total,
            coverage_complete=results.coverage_complete,
            warnings=results.warnings,
            roots_searched=results.roots_searched,
        )