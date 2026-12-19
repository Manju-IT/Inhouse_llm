"""Outlook tools."""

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
    require_attachment_service,
    require_registry,
    resolve_account,
)


class _EmailHit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str
    title: str
    sender: str | None
    recipients: list[str]
    snippet: str
    received_at: str | None
    url: str | None
    has_attachments: bool
    attachment_count: int
    retrieval_status: Literal["api", "browser", "partial"]


class _OutlookSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, max_length=2000)
    from_: str | None = Field(default=None, max_length=320)
    to: str | None = Field(default=None, max_length=320)
    subject: str | None = Field(default=None, max_length=500)
    has_attachments: bool | None = None
    after: datetime | None = None
    before: datetime | None = None
    raw_query: str | None = Field(default=None, max_length=2000)
    limit: int = Field(default=15, ge=1, le=100)
    account_id: int | None = None


class _OutlookSearchOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: int
    account_key: str
    account_email: str | None
    query: str | None
    total: int
    hits: list[_EmailHit]
    limit: int
    more_results_possible: bool


class OutlookSearchTool(Tool):
    id = "integrations.outlook_search"
    name = "Search Outlook"
    description = (
        "Search Outlook mail via Microsoft Graph. Accepts query text and "
        "structured filters (from, to, subject, has_attachments, after, "
        "before). Results include subject, sender, snippet, date, "
        "attachment count, and a link. Explicit browser accounts use Outlook Web when a "
        "browser session exists."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 60.0
    input_schema = _OutlookSearchInput  # type: ignore[assignment]
    output_schema = _OutlookSearchOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _OutlookSearchInput, context: ToolContext
    ) -> _OutlookSearchOutput:
        registry = require_registry(context)
        provider = registry.require("outlook")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="outlook", account_id=arguments.account_id
            )
            q = SearchQuery(
                text=arguments.query,
                raw_query=arguments.raw_query,
                from_=arguments.from_,
                to=arguments.to,
                subject=arguments.subject,
                has_attachments=arguments.has_attachments,
                after=arguments.after,
                before=arguments.before,
                limit=arguments.limit,
            )
            try:
                hits = await provider.search(account, q)
            except IntegrationError as exc:
                raise map_integration_error(exc) from exc

        return _OutlookSearchOutput(
            account_id=account.id,
            account_key=account.account_key,
            account_email=account.email,
            query=arguments.query or arguments.raw_query,
            total=len(hits),
            limit=arguments.limit,
            more_results_possible=bool(getattr(hits, "next_page_token", None)) or len(hits) >= arguments.limit,
            hits=[
                _EmailHit(
                    item_id=h.item_id,
                    title=h.title,
                    sender=h.sender,
                    recipients=list(h.recipients),
                    snippet=h.snippet,
                    received_at=iso(h.received_at),
                    url=h.url,
                    has_attachments=h.has_attachments,
                    attachment_count=h.attachment_count,
                    retrieval_status=h.retrieval_status,  # type: ignore[arg-type]
                )
                for h in hits
            ],
        )


class _OutlookReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=500)
    account_id: int | None = None
    max_body_chars: int = Field(default=8000, ge=200, le=200_000)


class _OutlookReadOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: int
    account_key: str
    item_id: str
    title: str
    sender: str | None
    recipients: list[str]
    received_at: str | None
    body_text: str
    body_truncated: bool
    attachments: list[dict[str, Any]]
    url: str | None
    retrieval_status: Literal["api", "browser"]


class OutlookReadMessageTool(Tool):
    id = "integrations.outlook_read_message"
    name = "Read an Outlook message"
    description = (
        "Fetch a full Outlook message via Microsoft Graph. Returns "
        "subject, sender, recipients, date, body text, and the attachment "
        "list. Body is truncated to ``max_body_chars``."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 60.0
    input_schema = _OutlookReadInput  # type: ignore[assignment]
    output_schema = _OutlookReadOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _OutlookReadInput, context: ToolContext
    ) -> _OutlookReadOutput:
        registry = require_registry(context)
        provider = registry.require("outlook")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="outlook", account_id=arguments.account_id
            )
            try:
                detail = await provider.fetch(account, arguments.item_id)
            except IntegrationError as exc:
                raise map_integration_error(exc) from exc

        body = detail.body_text or ""
        truncated = len(body) > arguments.max_body_chars
        if truncated:
            body = body[: arguments.max_body_chars]

        return _OutlookReadOutput(
            account_id=account.id,
            account_key=account.account_key,
            item_id=detail.hit.item_id,
            title=detail.hit.title,
            sender=detail.hit.sender,
            recipients=list(detail.hit.recipients),
            received_at=iso(detail.hit.received_at),
            body_text=body,
            body_truncated=truncated,
            attachments=[
                {
                    "attachment_id": a.attachment_id,
                    "filename": a.filename,
                    "mime_type": a.mime_type,
                    "size_bytes": a.size_bytes,
                    "is_inline": a.is_inline,
                }
                for a in detail.attachments
            ],
            url=detail.hit.url,
            retrieval_status=detail.hit.retrieval_status,  # type: ignore[arg-type]
        )


class _OutlookAttListInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=500)
    account_id: int | None = None


class _OutlookAttListOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: int
    account_key: str
    item_id: str
    attachments: list[dict[str, Any]]
    total: int


class OutlookListAttachmentsTool(Tool):
    id = "integrations.outlook_list_attachments"
    name = "List Outlook attachments"
    description = (
        "List attachments on an Outlook message. Returns filename, mime "
        "type, size, and inline flag. Does not download."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 30.0
    input_schema = _OutlookAttListInput  # type: ignore[assignment]
    output_schema = _OutlookAttListOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _OutlookAttListInput, context: ToolContext
    ) -> _OutlookAttListOutput:
        registry = require_registry(context)
        provider = registry.require("outlook")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="outlook", account_id=arguments.account_id
            )
            try:
                refs = await provider.list_attachments(account, arguments.item_id)
            except IntegrationError as exc:
                raise map_integration_error(exc) from exc

        return _OutlookAttListOutput(
            account_id=account.id,
            account_key=account.account_key,
            item_id=arguments.item_id,
            attachments=[
                {
                    "attachment_id": a.attachment_id,
                    "filename": a.filename,
                    "mime_type": a.mime_type,
                    "size_bytes": a.size_bytes,
                    "is_inline": a.is_inline,
                }
                for a in refs
            ],
            total=len(refs),
        )


class _OutlookRetrieveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=500)
    attachment_id: str = Field(min_length=1, max_length=500)
    account_id: int | None = None


class _OutlookRetrieveOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: int
    account_key: str
    item_id: str
    attachment_id: str
    filename: str
    local_path: str
    size_bytes: int
    content_hash: str | None
    parent_title: str | None
    parent_url: str | None
    extraction_status: str
    extracted_text: str
    extracted_char_count: int
    extracted_word_count: int
    extracted_sections: int
    document_kind: str
    truncated: bool
    extraction_error: str | None
    deduped: bool


class OutlookRetrieveAttachmentTool(Tool):
    id = "integrations.outlook_retrieve_attachment"
    name = "Retrieve an Outlook attachment"
    description = (
        "Download an Outlook attachment and extract its text. Saved under "
        "the app's attachments directory, processed by the document "
        "extractor pipeline, and returned with the parent email's subject "
        "as provenance. This is a local write — approval may be required."
    )
    category = "integrations"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 120.0
    input_schema = _OutlookRetrieveInput  # type: ignore[assignment]
    output_schema = _OutlookRetrieveOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _OutlookRetrieveInput, context: ToolContext
    ) -> _OutlookRetrieveOutput:
        registry = require_registry(context)
        attachment_service = require_attachment_service(context)
        provider = registry.require("outlook")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="outlook", account_id=arguments.account_id
            )
        try:
            enriched = await attachment_service.fetch_and_extract(
                account=account,
                item_id=arguments.item_id,
                attachment_id=arguments.attachment_id,
            )
        except IntegrationError as exc:
            raise map_integration_error(exc) from exc

        return _OutlookRetrieveOutput(
            account_id=account.id,
            account_key=enriched.account_key,
            item_id=enriched.item_id,
            attachment_id=enriched.attachment_id,
            filename=enriched.filename,
            local_path=enriched.local_path,
            size_bytes=enriched.size_bytes,
            content_hash=enriched.content_hash,
            parent_title=enriched.parent_title,
            parent_url=enriched.parent_url,
            extraction_status=enriched.extraction_status.value,
            extracted_text=enriched.extracted_text,
            extracted_char_count=enriched.extracted_char_count,
            extracted_word_count=enriched.extracted_word_count,
            extracted_sections=enriched.extracted_sections,
            document_kind=enriched.document_kind,
            truncated=enriched.truncated,
            extraction_error=enriched.extraction_error,
            deduped=enriched.deduped,
        )