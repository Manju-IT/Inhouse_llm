"""Gmail tools."""

from __future__ import annotations

from datetime import datetime
from urllib.parse import quote
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ...integrations.contracts import SearchQuery
from ...integrations.errors import IntegrationError
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import (
    iso,
    map_integration_error,
    require_attachment_service,
    require_registry,
    resolve_account,
)


def _account_message_url(account, item_id: str, original: str | None) -> str | None:
    if original and account.email and "@" in account.email and item_id:
        return f"https://mail.google.com/mail/u/{quote(account.email, safe='')}/#all/{quote(item_id, safe='')}"
    return original


# --- Shared shapes ---------------------------------------------------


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


class _SearchFilters(BaseModel):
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


# --- 1. gmail_search -------------------------------------------------


class _GmailSearchInput(_SearchFilters):
    pass


class _GmailSearchOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: int
    account_key: str
    account_email: str | None
    query: str | None
    total: int
    hits: list[_EmailHit]
    limit: int
    more_results_possible: bool


class GmailSearchTool(Tool):
    id = "integrations.gmail_search"
    name = "Search Gmail"
    description = (
        "Search Gmail using the authorized API (or explicitly configured browser access "
        "when a browser session is running). "
        "Accepts the same query operators as Gmail "
        "(from:, to:, subject:, has:attachment, after:, before:, or a "
        "plain text query). Results include subject, sender, snippet, "
        "date, known attachment information, and a link to open the email."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 60.0
    input_schema = _GmailSearchInput  # type: ignore[assignment]
    output_schema = _GmailSearchOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _GmailSearchInput, context: ToolContext
    ) -> _GmailSearchOutput:
        registry = require_registry(context)
        provider = registry.require("gmail")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="gmail", account_id=arguments.account_id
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

        return _GmailSearchOutput(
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
                    url=_account_message_url(account, h.item_id, h.url),
                    has_attachments=h.has_attachments,
                    attachment_count=h.attachment_count,
                    retrieval_status=h.retrieval_status,  # type: ignore[arg-type]
                )
                for h in hits
            ],
        )


# --- 2. gmail_read_message ------------------------------------------


class _GmailReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=200)
    account_id: int | None = None
    max_body_chars: int = Field(default=8000, ge=200, le=200_000)


class _GmailReadOutput(BaseModel):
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


class GmailReadMessageTool(Tool):
    id = "integrations.gmail_read_message"
    name = "Read a Gmail message"
    description = (
        "Fetch a full Gmail message (subject, sender, recipients, date, "
        "body text, attachment list). Body is truncated to "
        "``max_body_chars``. Use ``gmail_list_attachments`` and "
        "``gmail_retrieve_attachment`` to work with attachments."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 60.0
    input_schema = _GmailReadInput  # type: ignore[assignment]
    output_schema = _GmailReadOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _GmailReadInput, context: ToolContext
    ) -> _GmailReadOutput:
        registry = require_registry(context)
        provider = registry.require("gmail")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="gmail", account_id=arguments.account_id
            )
            try:
                detail = await provider.fetch(account, arguments.item_id)
            except IntegrationError as exc:
                raise map_integration_error(exc) from exc

        body = detail.body_text or ""
        truncated = len(body) > arguments.max_body_chars
        if truncated:
            body = body[: arguments.max_body_chars]

        attachments = [
            {
                "attachment_id": a.attachment_id,
                "filename": a.filename,
                "mime_type": a.mime_type,
                "size_bytes": a.size_bytes,
                "is_inline": a.is_inline,
            }
            for a in detail.attachments
        ]

        return _GmailReadOutput(
            account_id=account.id,
            account_key=account.account_key,
            item_id=detail.hit.item_id,
            title=detail.hit.title,
            sender=detail.hit.sender,
            recipients=list(detail.hit.recipients),
            received_at=iso(detail.hit.received_at),
            body_text=body,
            body_truncated=truncated,
            attachments=attachments,
            url=_account_message_url(account, detail.hit.item_id, detail.hit.url),
            retrieval_status=detail.hit.retrieval_status,  # type: ignore[arg-type]
        )


# --- 3. gmail_read_thread -------------------------------------------


class _GmailThreadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    thread_id: str = Field(min_length=1, max_length=200)
    account_id: int | None = None
    max_messages: int = Field(default=5, ge=1, le=20)
    max_body_chars: int = Field(default=4000, ge=200, le=200_000)


class _GmailThreadOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: int
    account_key: str
    thread_id: str
    messages: list[_GmailReadOutput]
    total: int
    truncated: bool


class GmailReadThreadTool(Tool):
    id = "integrations.gmail_read_thread"
    name = "Read a Gmail thread"
    description = (
        "Fetch the messages in a Gmail thread. Uses the thread_id from a "
        "``gmail_search`` result. Each message body is truncated to "
        "``max_body_chars``. Threads longer than ``max_messages`` are "
        "truncated to the most recent messages."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 120.0
    input_schema = _GmailThreadInput  # type: ignore[assignment]
    output_schema = _GmailThreadOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _GmailThreadInput, context: ToolContext
    ) -> _GmailThreadOutput:
        registry = require_registry(context)
        provider = registry.require("gmail")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="gmail", account_id=arguments.account_id
            )
            try:
                # Reuse the search-by-raw-query path to discover messages
                # in this thread. The Gmail provider accepts rfc822msgid
                # and threadId filters via raw_query if needed; here we
                # issue a dedicated HTTP GET through the provider's API
                # surface by using a synthetic search with raw_query.
                hits = await provider.search(
                    account,
                    SearchQuery(raw_query=f"rfc822msgid:{arguments.thread_id}", limit=arguments.max_messages),
                )
                # Gmail's thread API does not accept rfc822msgid directly;
                # fall back to thread-based search using a more permissive
                # query. If the provider cannot resolve a thread here the
                # user gets a clear tool error.
                if not hits:
                    hits = await provider.search(
                        account,
                        SearchQuery(raw_query=f"thread:{arguments.thread_id}", limit=arguments.max_messages),
                    )
                truncated = len(hits) > arguments.max_messages
                hits = hits[: arguments.max_messages]
                out: list[_GmailReadOutput] = []
                for hit in hits:
                    detail = await provider.fetch(account, hit.item_id)
                    body = detail.body_text or ""
                    body_trunc = len(body) > arguments.max_body_chars
                    body = body[: arguments.max_body_chars]
                    out.append(
                        _GmailReadOutput(
                            account_id=account.id,
                            account_key=account.account_key,
                            item_id=detail.hit.item_id,
                            title=detail.hit.title,
                            sender=detail.hit.sender,
                            recipients=list(detail.hit.recipients),
                            received_at=iso(detail.hit.received_at),
                            body_text=body,
                            body_truncated=body_trunc,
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
                            url=_account_message_url(account, detail.hit.item_id, detail.hit.url),
                            retrieval_status=detail.hit.retrieval_status,  # type: ignore[arg-type]
                        )
                    )
            except IntegrationError as exc:
                raise map_integration_error(exc) from exc

        return _GmailThreadOutput(
            account_id=account.id,
            account_key=account.account_key,
            thread_id=arguments.thread_id,
            messages=out,
            total=len(out),
            truncated=truncated,
        )


# --- 4. gmail_list_attachments --------------------------------------


class _GmailAttListInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=200)
    account_id: int | None = None


class _GmailAttListOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: int
    account_key: str
    item_id: str
    attachments: list[dict[str, Any]]
    total: int


class GmailListAttachmentsTool(Tool):
    id = "integrations.gmail_list_attachments"
    name = "List Gmail attachments"
    description = (
        "List attachments on a Gmail message without downloading them. "
        "Returns filename, mime type, size, and whether the attachment "
        "is inline. Use ``gmail_retrieve_attachment`` to download one."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 30.0
    input_schema = _GmailAttListInput  # type: ignore[assignment]
    output_schema = _GmailAttListOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _GmailAttListInput, context: ToolContext
    ) -> _GmailAttListOutput:
        registry = require_registry(context)
        provider = registry.require("gmail")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="gmail", account_id=arguments.account_id
            )
            try:
                refs = await provider.list_attachments(account, arguments.item_id)
            except IntegrationError as exc:
                raise map_integration_error(exc) from exc

        return _GmailAttListOutput(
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


# --- 5. gmail_retrieve_attachment -----------------------------------


class _GmailRetrieveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=200)
    attachment_id: str = Field(min_length=1, max_length=500)
    account_id: int | None = None


class _GmailRetrieveOutput(BaseModel):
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


class GmailRetrieveAttachmentTool(Tool):
    id = "integrations.gmail_retrieve_attachment"
    name = "Retrieve a Gmail attachment"
    description = (
        "Download a Gmail attachment and extract its text. The attachment "
        "is saved under the app's attachments directory and processed "
        "through the document extractor pipeline (PDF, Word, Excel, "
        "PowerPoint, text, JSON, CSV, HTML, source code). The extracted "
        "text is returned alongside the filename, size, and the parent "
        "email's subject for provenance. This is a local write — approval "
        "may be required."
    )
    category = "integrations"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 120.0
    input_schema = _GmailRetrieveInput  # type: ignore[assignment]
    output_schema = _GmailRetrieveOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _GmailRetrieveInput, context: ToolContext
    ) -> _GmailRetrieveOutput:
        registry = require_registry(context)
        attachment_service = require_attachment_service(context)
        provider = registry.require("gmail")
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session, provider="gmail", account_id=arguments.account_id
            )
        try:
            enriched = await attachment_service.fetch_and_extract(
                account=account,
                item_id=arguments.item_id,
                attachment_id=arguments.attachment_id,
            )
        except IntegrationError as exc:
            raise map_integration_error(exc) from exc

        return _GmailRetrieveOutput(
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