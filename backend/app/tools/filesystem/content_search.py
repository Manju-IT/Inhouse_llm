"""Content search tool (FTS5 over extracted text)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel, SearchMode
from ...schemas.search import SearchRequest
from ...tools.base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import iso


_DocumentKind = Literal[
    "pdf", "docx", "xlsx", "pptx", "txt", "markdown", "csv",
    "json", "xml", "html", "source_code", "archive", "unknown",
]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    document_kinds: list[_DocumentKind] | None = None
    extensions: list[str] | None = None
    modified_after: datetime | None = None
    modified_before: datetime | None = None
    limit: int = Field(default=20, ge=1, le=100)


class _Snippet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_label: str | None
    text: str


class _ResultItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    filename: str
    document_kind: str
    size_bytes: int
    modified_at: str | None
    score: float
    snippets: list[_Snippet]


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    results: list[_ResultItem]
    total: int


class SearchContentTool(Tool):
    id = "filesystem.search_content"
    name = "Search document contents"
    description = (
        "Full-text search over extracted document content (PDF, Word, "
        "Excel, PowerPoint, plain text, Markdown, CSV, JSON, XML, HTML). "
        "Returns matching files with snippet context and location labels "
        "(e.g. 'page 4' or 'sheet Sheet1')."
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
        request = SearchRequest(
            query=arguments.query,
            mode=SearchMode.CONTENT,
            limit=arguments.limit,
            document_kinds=arguments.document_kinds or None,  # type: ignore[arg-type]
            extensions=arguments.extensions,
            modified_after=arguments.modified_after,
            modified_before=arguments.modified_before,
            enable_semantic=False,
            snippets=True,
        )
        results = await service.search(request)
        return _Output(
            query=results.query,
            results=[
                _ResultItem(
                    path=r.path,
                    filename=r.filename,
                    document_kind=r.document_kind.value,
                    size_bytes=r.size_bytes,
                    modified_at=iso(r.modified_at),
                    score=r.score,
                    snippets=[
                        _Snippet(
                            location_label=s.location_label,
                            text=s.text,
                        )
                        for s in r.snippets
                    ],
                )
                for r in results.results
            ],
            total=results.total,
        )