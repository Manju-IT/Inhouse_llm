
"""Email, cloud document and calendar integrations (Phase 6).

Submodules:

- errors:
    Provider-agnostic exception hierarchy.

- contracts:
    Typed account, token, item, attachment, and search contracts.

- credentials:
    Windows Credential Manager wrapper using keyring.

- base:
    Abstract IntegrationProvider protocol.

- registry:
    Provider instance registry used by API endpoints and agent tools.

- oauth:
    Shared OAuth helper base.

- gmail:
    Gmail API provider and browser fallback.

- outlook:
    Microsoft Graph mail provider and browser fallback.

- gdrive:
    Google Drive provider.

- google_calendar:
    Google Calendar provider.

- outlook_calendar:
    Outlook Calendar provider.

- attachments:
    Attachment downloading and document extraction bridge.

Security invariants:

- OAuth tokens are never hardcoded in this package.
- OAuth tokens are never persisted in the SQLite database.
- Only the credentials module interacts with the OS credential store.
- Tokens must never be exposed through API responses or application logs.

The package exposes the common integration interfaces, contracts,
credential store, exception hierarchy, and registry utilities.
"""

from __future__ import annotations

# ---------------------------------------------------------------------
# Abstract provider interface
# ---------------------------------------------------------------------

from .base import IntegrationProvider


# ---------------------------------------------------------------------
# Shared typed contracts
# ---------------------------------------------------------------------

from .contracts import (
    AccountInfo,
    AttachmentContent,
    AttachmentRef,
    ConnectionInstructions,
    ItemDetail,
    SearchHit,
    SearchHitList,
    SearchQuery,
    TokenBundle,
)


# ---------------------------------------------------------------------
# Credential management
# ---------------------------------------------------------------------

from .credentials import CredentialStore


# ---------------------------------------------------------------------
# Integration exceptions
# ---------------------------------------------------------------------

from .errors import (
    IntegrationAuthError,
    IntegrationConfigurationError,
    IntegrationError,
    IntegrationNotFoundError,
    IntegrationRateLimitError,
    IntegrationUnavailableError,
)


# ---------------------------------------------------------------------
# Provider registry
# ---------------------------------------------------------------------

from .registry import (
    IntegrationRegistry,
    build_registry,
)


# ---------------------------------------------------------------------
# Public package API
# ---------------------------------------------------------------------

__all__ = [
    # Abstract provider
    "IntegrationProvider",

    # Contracts
    "AccountInfo",
    "AttachmentContent",
    "AttachmentRef",
    "ConnectionInstructions",
    "ItemDetail",
    "SearchHit",
    "SearchHitList",
    "SearchQuery",
    "TokenBundle",

    # Credentials
    "CredentialStore",

    # Exceptions
    "IntegrationError",
    "IntegrationAuthError",
    "IntegrationConfigurationError",
    "IntegrationNotFoundError",
    "IntegrationRateLimitError",
    "IntegrationUnavailableError",

    # Registry
    "IntegrationRegistry",
    "build_registry",
]
