"""Source-code search tool.

Same backend as content search, but the file_kinds filter is fixed to
``source_code``. Kept as a separate tool so the planner can select it by
name (and so its permission scope is distinct from document content).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import FileKind, RiskLevel, SearchMode
from ...schemas.search import SearchRequest
from ...tools.base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import iso


_LanguageHint = Literal[
    "python", "javascript", "typescript", "java", "go", "rust",
    "c", "cpp", "csharp", "ruby", "php", "shell", "powershell",
    "sql", "yaml", "html", "css", "other",
]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    extensions: list[str] | None = Field(
        default=None,
        description="Optional extension filter, e.g. ['.py', '.ts']",
    )
    limit: int = Field(default=20, ge=1, le=100)


class _Snippet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_label: str | None
    text: str


class _ResultItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    filename: str
    size_bytes: int
    score: float
    snippets: list[_Snippet]


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    results: list[_ResultItem]
    total: int


class SearchSourceCodeTool(Tool):
    id = "filesystem.search_source_code"
    name = "Search source code"
    description = (
        "Full-text search restricted to source-code files. Returns files "
        "with line-range snippets so the user can jump straight to the "
        "matching lines."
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
            file_kinds=[FileKind.SOURCE_CODE],
            extensions=arguments.extensions,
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
                    size_bytes=r.size_bytes,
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