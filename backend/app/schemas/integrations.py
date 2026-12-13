"""Wire schemas for integration endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..database.enums import (
    IntegrationAuthKind,
    IntegrationCapability,
    IntegrationCategory,
    IntegrationItemType,
    IntegrationProvider,
    IntegrationStatus,
)


# --- Provider / account shapes ---------------------------------------


class ConnectionInstructionsRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    display_name: str
    category: IntegrationCategory
    requires_configuration: bool
    configuration_hint: str | None
    requires_authorization: bool
    authorization_hint: str | None
    supported_auth_kinds: list[IntegrationAuthKind]
    capabilities: list[IntegrationCapability]
    available_now: bool
    unavailable_reason: str | None = None


class IntegrationProviderList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ConnectionInstructionsRead]
    total: int


class AccountRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    provider: IntegrationProvider
    account_key: str
    display_name: str | None
    email: str | None
    avatar_url: str | None
    status: IntegrationStatus
    auth_kind: IntegrationAuthKind
    scopes: list[str]
    token_expires_at: datetime | None
    last_refresh_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


class AccountList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AccountRead]
    total: int


# --- OAuth ------------------------------------------------------------


class OAuthStartResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    authorization_url: str
    state: str
    redirect_uri: str
    expires_in_seconds: int


class OAuthFinishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=1, max_length=4096)


# --- Search / fetch ---------------------------------------------------


class IntegrationSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    account_id: int | None = None

    query: str | None = Field(default=None, max_length=2000)
    limit: int = Field(default=25, ge=1, le=500)
    page_token: str | None = Field(default=None, max_length=1000)

    # Email
    from_: str | None = Field(default=None, max_length=320)
    to: str | None = Field(default=None, max_length=320)
    subject: str | None = Field(default=None, max_length=500)
    has_attachments: bool | None = None
    after: datetime | None = None
    before: datetime | None = None

    # Drive
    mime_types: list[str] | None = None
    file_extensions: list[str] | None = None
    modified_after: datetime | None = None
    modified_before: datetime | None = None

    # Calendar
    time_min: datetime | None = None
    time_max: datetime | None = None
    calendar_id: str | None = Field(default=None, max_length=500)

    # Free-form provider filter (Gmail/Outlook raw query)
    raw_query: str | None = Field(default=None, max_length=2000)


class SearchHitRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    account_key: str
    item_id: str
    item_type: IntegrationItemType
    title: str
    snippet: str
    sender: str | None
    recipients: list[str]
    received_at: datetime | None
    modified_at: datetime | None
    url: str | None
    has_attachments: bool
    attachment_count: int
    metadata: dict[str, Any]
    match_reasons: list[str]
    retrieval_status: Literal["api", "browser", "partial"]


class IntegrationSearchResults(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    account_key: str
    query: str | None
    total: int
    next_page_token: str | None
    hits: list[SearchHitRead]


class ItemFetchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    item_id: str = Field(min_length=1, max_length=2000)
    account_id: int | None = None
    max_body_chars: int = Field(default=20_000, ge=200, le=500_000)


class AttachmentRefRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str
    attachment_id: str
    filename: str
    mime_type: str | None
    size_bytes: int | None
    is_inline: bool


class ItemDetailRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hit: SearchHitRead
    body_text: str | None
    body_truncated: bool
    attachments: list[AttachmentRefRead]
    headers: dict[str, str]
    raw_metadata: dict[str, Any]


# --- Attachments ------------------------------------------------------


class AttachmentListRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    item_id: str = Field(min_length=1, max_length=2000)
    account_id: int | None = None


class AttachmentListRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    item_id: str
    items: list[AttachmentRefRead]
    total: int


class DownloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    account_id: int
    item_id: str = Field(min_length=1, max_length=2000)
    attachment_id: str = Field(min_length=1, max_length=2000)


class DownloadResultRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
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


# --- Open URL ---------------------------------------------------------


class OpenUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    item_id: str = Field(min_length=1, max_length=2000)
    account_id: int | None = None


class OpenUrlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: IntegrationProvider
    item_id: str
    url: str


# --- Credentials backend status --------------------------------------


class CredentialBackendRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    available: bool
    backend_name: str
    reason: str | None = None