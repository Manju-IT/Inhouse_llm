"""Google Drive tools."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ...integrations.contracts import SearchQuery
from ...integrations.errors import IntegrationError
from ..base import SideEffectKind, Tool, ToolContext
from ._helpers import (
    iso,
    map_integration_error,
    require_registry,
    resolve_account,
)


class _DriveHit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str
    title: str
    mime_type: str | None
    snippet: str
    modified_at: str | None
    size_bytes: int | None
    url: str | None
    is_google_native: bool
    owners: list[str]
    retrieval_status: Literal["api", "browser", "partial"]


class _GdriveSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, max_length=2000)
    mime_types: list[str] | None = None
    file_extensions: list[str] | None = None
    modified_after: datetime | None = None
    modified_before: datetime | None = None
    limit: int = Field(default=15, ge=1, le=100)
    page_token: str | None = Field(default=None, max_length=500)
    account_id: int | None = None


class _GdriveSearchOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_key: str
    account_email: str | None
    query: str | None
    total: int
    next_page_token: str | None
    hits: list[_DriveHit]


class GdriveSearchTool(Tool):
    id = "integrations.gdrive_search"
    name = "Search Google Drive"
    description = (
        "Search Google Drive files by name, content, mime type, extension, "
        "or modified date. Returns file metadata with the Drive web link. "
        "Google-native docs (Docs, Sheets, Slides, Drawings) are flagged "
        "so you can retrieve them via the metadata tool."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 60.0
    input_schema = _GdriveSearchInput  # type: ignore[assignment]
    output_schema = _GdriveSearchOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _GdriveSearchInput, context: ToolContext
    ) -> _GdriveSearchOutput:
        registry = require_registry(context)
        provider = registry.require("gdrive")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="gdrive", account_id=arguments.account_id
            )
            q = SearchQuery(
                text=arguments.query,
                mime_types=tuple(arguments.mime_types) if arguments.mime_types else None,
                file_extensions=tuple(arguments.file_extensions) if arguments.file_extensions else None,
                modified_after=arguments.modified_after,
                modified_before=arguments.modified_before,
                limit=arguments.limit,
                page_token=arguments.page_token,
            )
            try:
                hits = await provider.search(account, q)
            except IntegrationError as exc:
                raise map_integration_error(exc) from exc

        return _GdriveSearchOutput(
            account_key=account.account_key,
            account_email=account.email,
            query=arguments.query,
            total=len(hits),
            next_page_token=getattr(hits, "next_page_token", None),
            hits=[
                _DriveHit(
                    item_id=h.item_id,
                    title=h.title,
                    mime_type=h.metadata.get("mime_type"),
                    snippet=h.snippet,
                    modified_at=iso(h.modified_at),
                    size_bytes=h.metadata.get("size_bytes"),
                    url=h.url,
                    is_google_native=bool(h.metadata.get("is_google_native")),
                    owners=list(h.metadata.get("owners") or []),
                    retrieval_status=h.retrieval_status,  # type: ignore[arg-type]
                )
                for h in hits
            ],
        )


class _GdriveMetadataInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=500)
    account_id: int | None = None


class _GdriveMetadataOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_key: str
    item_id: str
    title: str
    mime_type: str | None
    size_bytes: int | None
    created_at: str | None
    modified_at: str | None
    url: str | None
    owners: list[str]
    parents: list[str]
    is_google_native: bool


class GdriveMetadataTool(Tool):
    id = "integrations.gdrive_metadata"
    name = "Get Google Drive file metadata"
    description = (
        "Retrieve metadata for a Google Drive file (name, mime type, "
        "size, created/modified dates, owners, parents, web link). Does "
        "not download the file."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 30.0
    input_schema = _GdriveMetadataInput  # type: ignore[assignment]
    output_schema = _GdriveMetadataOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _GdriveMetadataInput, context: ToolContext
    ) -> _GdriveMetadataOutput:
        registry = require_registry(context)
        provider = registry.require("gdrive")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="gdrive", account_id=arguments.account_id
            )
            try:
                detail = await provider.fetch(account, arguments.item_id)
            except IntegrationError as exc:
                raise map_integration_error(exc) from exc

        meta = detail.raw_metadata or {}
        return _GdriveMetadataOutput(
            account_key=account.account_key,
            item_id=detail.hit.item_id,
            title=detail.hit.title,
            mime_type=meta.get("mime_type"),
            size_bytes=meta.get("size_bytes"),
            created_at=meta.get("created_time"),
            modified_at=iso(detail.hit.modified_at),
            url=detail.hit.url,
            owners=list(meta.get("owners") or []),
            parents=list(meta.get("parents") or []),
            is_google_native=bool(meta.get("is_google_native")),
        )