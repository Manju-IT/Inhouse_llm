"""Schemas for search endpoints.

Field naming is stable: any breaking change requires coordination with the
frontend. ``score`` is a ranking hint, **not** a calibrated probability;
clients must not present it as a confidence percentage.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..database.enums import DocumentKind, FileKind, SearchMode


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    mode: SearchMode = SearchMode.MIXED
    limit: int = Field(default=50, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)
    file_kinds: list[FileKind] | None = None
    document_kinds: list[DocumentKind] | None = None
    extensions: list[str] | None = None
    search_root_ids: list[int] | None = None
    modified_after: datetime | None = None
    modified_before: datetime | None = None
    min_size_bytes: int | None = Field(default=None, ge=0)
    max_size_bytes: int | None = Field(default=None, ge=0)
    enable_semantic: bool | None = None  # override settings default
    snippets: bool = True
    snippet_chars: int = Field(default=200, ge=40, le=800)


class SearchSnippet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_label: str | None = None
    text: str
    char_start: int = 0
    char_end: int = 0


class SearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    filename: str
    extension: str
    file_kind: FileKind
    document_kind: DocumentKind
    size_bytes: int
    modified_at: datetime | None
    score: float
    score_parts: dict[str, float] = Field(default_factory=dict)
    match_reasons: list[str] = Field(default_factory=list)
    snippets: list[SearchSnippet] = Field(default_factory=list)
    indexed: bool = False
    last_indexed_at: datetime | None = None


class SearchResults(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    mode: SearchMode
    total: int
    offset: int
    limit: int
    provider: str
    semantic_used: bool
    coverage_complete: bool = False
    warnings: list[str] = Field(default_factory=list)
    roots_searched: list[str] = Field(default_factory=list)
    results: list[SearchResult]


class ProviderStatusRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Literal["python", "everything"]
    available: bool
    reason: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class SearchProviderStatusList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preferred: str
    providers: list[ProviderStatusRead]