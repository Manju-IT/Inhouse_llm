"""Schemas for knowledge / index endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class IndexSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_files: int
    by_status: dict[str, int]
    total_chunks: int
    total_bytes: int
    search_root_count: int
    indexing_enabled: bool
    watch_enabled: bool


class IndexRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    started_at: datetime
    finished_at: datetime | None
    total_files: int
    processed_files: int
    indexed_count: int
    skipped_count: int
    failed_count: int
    deleted_count: int
    total_bytes: int
    processed_bytes: int
    chunks_written: int
    current_path: str | None
    cancel_requested: bool
    error: str | None


class IndexRunList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[IndexRunRead]
    total: int


class SupportedFormats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_kinds: list[str]
    file_kinds: list[str]


class IndexStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    search_root_ids: list[int] | None = None
    rebuild: bool = False


class IndexCancelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cancelled: bool
    run_id: int | None = None