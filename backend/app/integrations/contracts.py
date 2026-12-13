
"""Typed contracts shared across integration providers.

These dataclasses are the canonical types exchanged between providers,
the agent tools, and the API layer.

They are independent of external wire formats:
- The API layer serializes these contracts.
- Agent tools translate them into ToolObservation shapes.
- Concrete providers translate external API responses into these types.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..database.enums import (
    IntegrationAuthKind,
    IntegrationCapability,
    IntegrationItemType,
    IntegrationProvider,
)


# ---------------------------------------------------------------------
# Account information
# ---------------------------------------------------------------------


@dataclass(frozen=True)
class AccountInfo:
    """Information about an authorized integration account."""

    provider: IntegrationProvider
    account_key: str
    display_name: str | None
    email: str | None
    avatar_url: str | None
    scopes: tuple[str, ...]
    extra: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------
# OAuth credentials
# ---------------------------------------------------------------------


@dataclass(frozen=True)
class TokenBundle:
    """OAuth tokens associated with one integration account.

    Security:
        Never serialize this object to application logs.

        Persist tokens exclusively through CredentialStore,
        using Windows Credential Manager encoded as JSON.
    """

    access_token: str
    refresh_token: str | None
    token_type: str
    scopes: tuple[str, ...]
    expires_at: datetime | None
    extra: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------
# Connection instructions
# ---------------------------------------------------------------------


@dataclass(frozen=True)
class ConnectionInstructions:
    """Instructions describing how to enable a provider.

    Intended for consumption by the frontend.
    """

    provider: IntegrationProvider
    category: str

    requires_configuration: bool
    configuration_hint: str | None

    requires_authorization: bool
    authorization_hint: str | None

    supported_auth_kinds: tuple[IntegrationAuthKind, ...]
    capabilities: tuple[IntegrationCapability, ...]

    available_now: bool
    unavailable_reason: str | None = None


# ---------------------------------------------------------------------
# Search parameters
# ---------------------------------------------------------------------


@dataclass(frozen=True)
class SearchQuery:
    """Provider-independent search parameters.

    Fields that do not apply to a provider's category are ignored.

    New providers should introduce new optional fields rather than
    overloading the semantics of existing fields.

    Providers are responsible for validating and translating these
    parameters into their respective API query formats.
    """

    # Generic search
    text: str | None = None

    # Email-specific filters
    from_: str | None = None
    to: str | None = None
    subject: str | None = None
    has_attachments: bool | None = None
    after: datetime | None = None
    before: datetime | None = None

    # Drive-specific filters
    mime_types: tuple[str, ...] | None = None
    file_extensions: tuple[str, ...] | None = None
    modified_after: datetime | None = None
    modified_before: datetime | None = None

    # Calendar-specific filters
    time_min: datetime | None = None
    time_max: datetime | None = None
    calendar_id: str | None = None
    # None means the provider may use its default calendar
    # (typically "primary").

    # Pagination
    limit: int = 25
    page_token: str | None = None

    # Provider-specific free-form filters
    # Example: Gmail's raw query parameter (q).
    raw_query: str | None = None


# ---------------------------------------------------------------------
# Attachment references
# ---------------------------------------------------------------------


@dataclass(frozen=True)
class AttachmentRef:
    """Reference to an attachment without downloading its contents."""

    item_id: str
    attachment_id: str
    filename: str
    mime_type: str | None
    size_bytes: int | None
    is_inline: bool = False


# ---------------------------------------------------------------------
# Downloaded attachment content
# ---------------------------------------------------------------------


@dataclass(frozen=True)
class AttachmentContent:
    """Downloaded attachment on disk, including provenance.

    Contains the local file location and metadata identifying
    the originating provider, account, and parent item.
    """

    attachment: AttachmentRef
    local_path: Path
    content_hash: str | None
    size_bytes: int

    provider: IntegrationProvider
    account_key: str
    item_id: str

    parent_title: str | None = None


# ---------------------------------------------------------------------
# Search results
# ---------------------------------------------------------------------


@dataclass(frozen=True)
class SearchHit:
    """Provider-independent search result.

    retrieval_status indicates how the result was obtained:

    - "api": Retrieved through an authorized provider API.
    - "browser": Retrieved through the browser fallback.
    - "partial": Only metadata was retrieved; the caller may need
      to fetch the full item.

    Metadata can contain provider-specific fields without requiring
    changes to the shared contract.
    """

    provider: IntegrationProvider
    account_key: str
    item_id: str
    item_type: IntegrationItemType

    title: str
    snippet: str

    # Email-related information
    sender: str | None = None
    recipients: tuple[str, ...] = ()

    # Timestamps
    received_at: datetime | None = None
    modified_at: datetime | None = None

    # Navigation
    url: str | None = None

    # Attachment information
    has_attachments: bool = False
    attachment_count: int = 0

    # Provider-specific information
    metadata: dict[str, Any] = field(default_factory=dict)

    # Search relevance information
    match_reasons: tuple[str, ...] = ()

    # Retrieval source
    retrieval_status: str = "api"


# ---------------------------------------------------------------------
# Paginated search results
# ---------------------------------------------------------------------


class SearchHitList(list[SearchHit]):
    """SearchHit collection with optional pagination metadata.

    Providers supporting pagination can return this class instead
    of a plain list.

    Backward compatibility:

    - It behaves like a normal list.
    - Existing callers can iterate over it normally.
    - Existing providers can continue returning list[SearchHit].
    - The API layer can read next_page_token when available.
    """

    next_page_token: str | None

    def __init__(
        self,
        hits: list[SearchHit] | None = None,
        *,
        next_page_token: str | None = None,
    ) -> None:
        super().__init__(hits or [])
        self.next_page_token = next_page_token


# ---------------------------------------------------------------------
# Full item details
# ---------------------------------------------------------------------


@dataclass(frozen=True)
class ItemDetail:
    """Full item retrieval for emails, files, and calendar events.

    The original SearchHit is retained to preserve the item's
    provider-independent metadata and identity.
    """

    hit: SearchHit

    # Text and HTML content
    body_text: str | None = None
    body_html: str | None = None

    # Attachments
    attachments: tuple[AttachmentRef, ...] = ()

    # Email headers or equivalent provider metadata
    headers: dict[str, str] = field(default_factory=dict)

    # Additional provider-specific information
    raw_metadata: dict[str, Any] = field(default_factory=dict)
