
"""Abstract integration provider protocol.

Every concrete provider (Gmail, Outlook, Drive, Calendar) inherits from
this class and implements the abstract methods.

The API layer and agent tools interact exclusively with this protocol.
The concrete provider is selected by IntegrationRegistry.

Lifecycle invariants:

- connect_start:
    Begins the OAuth flow and returns an authorization URL.
    It may create a short-lived OAuth state row but must not create
    or modify an integration account.

- connect_finish:
    Exchanges the authorization code, saves tokens in the credential
    store, and creates or updates the integration_accounts row.

- disconnect:
    Removes the stored credentials and marks the account as
    disconnected. The database row is retained for audit purposes.

- refresh:
    Refreshes the access token for the given account.

Constructor dependencies:

- settings:
    Application settings. Required.

- credentials:
    Credential store. Required.

- session_factory:
    Optional async SQLAlchemy session factory used for short-lived
    database sessions involving account metadata.

- browser_manager:
    Optional Phase 5 browser session manager used by browser
    authentication fallbacks.

All provider implementations should raise typed exceptions defined
in app.integrations.errors rather than raw exceptions.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from ..config import Settings
from ..database.enums import (
    IntegrationAuthKind,
    IntegrationCapability,
    IntegrationProvider as IntegrationProviderEnum,
)
from ..database.models import IntegrationAccount
from .contracts import (
    AccountInfo,
    AttachmentContent,
    AttachmentRef,
    ConnectionInstructions,
    ItemDetail,
    SearchHit,
    SearchQuery,
)
from .credentials import CredentialStore


if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from ..browser.manager import BrowserSessionManager


class IntegrationProvider(ABC):
    """Common abstract interface implemented by every provider."""

    provider: IntegrationProviderEnum
    display_name: str
    category: str
    capabilities: tuple[IntegrationCapability, ...]
    default_scopes: tuple[str, ...] = ()

    def __init__(
        self,
        *,
        settings: Settings,
        credentials: CredentialStore,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        browser_manager: BrowserSessionManager | None = None,
    ) -> None:
        """Initialize the integration provider."""

        self.settings = settings
        self.credentials = credentials
        self.session_factory = session_factory
        self.browser_manager = browser_manager

    # ------------------------------------------------------------------
    # Configuration & availability
    # ------------------------------------------------------------------

    @abstractmethod
    async def is_configured(self) -> tuple[bool, str | None]:
        """Return (configured, reason_if_not).

        Configured means the OAuth client credentials required to
        attempt a connection are available.

        It does not indicate whether an account is connected.
        """

    @abstractmethod
    def supported_auth_kinds(self) -> tuple[IntegrationAuthKind, ...]:
        """Return supported authentication methods.

        Examples:
            (IntegrationAuthKind.API,)
            (IntegrationAuthKind.BROWSER,)
            (
                IntegrationAuthKind.API,
                IntegrationAuthKind.BROWSER,
            )
        """

    @abstractmethod
    async def connection_instructions(self) -> ConnectionInstructions:
        """Return connection instructions for the frontend.

        Includes configuration status, available authentication
        methods, and remediation hints.
        """

    # ------------------------------------------------------------------
    # OAuth lifecycle
    # ------------------------------------------------------------------

    @abstractmethod
    async def connect_start(self) -> dict:
        """Begin the OAuth authorization flow.

        Returns a dictionary containing:

            authorization_url
            state
            redirect_uri
            expires_in

        The caller opens the authorization URL in the user's browser
        and allows the OAuth callback to reach the configured
        callback endpoint.
        """

    @abstractmethod
    async def connect_finish(
        self,
        *,
        state: str,
        code: str,
    ) -> IntegrationAccount:
        """Complete OAuth authorization.

        Exchanges the authorization code, stores credentials,
        and creates or updates the integration account.
        """

    @abstractmethod
    async def disconnect(
        self,
        account: IntegrationAccount,
    ) -> None:
        """Disconnect an account.

        Removes stored credentials and marks the database account
        as disconnected.

        The account row must be retained for audit purposes.
        """

    @abstractmethod
    async def refresh(
        self,
        account: IntegrationAccount,
    ) -> None:
        """Refresh the access token for the given account."""

    async def ensure_fresh_token(
        self,
        account: IntegrationAccount,
    ) -> str:
        """Return a valid access token.

        Refreshes the token when it is expired or will expire
        within the next 60 seconds.

        Subclasses generally do not need to override this method
        unless their credential format requires additional checks.
        """

        tokens = self.credentials.load_tokens(
            provider=self.provider.value,
            account_key=account.account_key,
        )

        if tokens is None:
            raise self._needs_reauth(
                "No stored credentials for this account. "
                "Reconnect the integration."
            )

        if tokens.expires_at is not None:
            expires_at = tokens.expires_at

            # Normalize naive datetimes to UTC.
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(
                    tzinfo=timezone.utc
                )

            remaining = (
                expires_at - datetime.now(timezone.utc)
            ).total_seconds()

            if remaining < 60:
                await self.refresh(account)

                # Reload credentials after refreshing.
                tokens = self.credentials.load_tokens(
                    provider=self.provider.value,
                    account_key=account.account_key,
                )

                if tokens is None:
                    raise self._needs_reauth(
                        "Token refresh did not produce new "
                        "credentials. Reconnect the integration."
                    )

        return tokens.access_token

    # ------------------------------------------------------------------
    # Account operations
    # ------------------------------------------------------------------

    @abstractmethod
    async def search(
        self,
        account: IntegrationAccount,
        query: SearchQuery,
    ) -> list[SearchHit]:
        """Search the account's items.

        Examples:
            Emails, files, calendar events.
        """

    @abstractmethod
    async def fetch(
        self,
        account: IntegrationAccount,
        item_id: str,
    ) -> ItemDetail:
        """Retrieve a complete item.

        Includes the body or content when available.
        """

    @abstractmethod
    async def list_attachments(
        self,
        account: IntegrationAccount,
        item_id: str,
    ) -> list[AttachmentRef]:
        """List attachments without downloading them."""

    @abstractmethod
    async def download_attachment(
        self,
        account: IntegrationAccount,
        *,
        item_id: str,
        attachment_id: str,
        dest_dir: Path,
    ) -> AttachmentContent:
        """Download one attachment safely.

        Implementations must:

        - Reject files exceeding settings.attachment_max_bytes
          before writing them to disk.

        - Reject extensions not included in
          settings.attachment_allowed_extensions when configured.

        - Write files under dest_dir only.

        - Return the on-disk Path and attachment provenance.

        - Avoid trusting provider-supplied filenames or paths.
        """

    @abstractmethod
    async def open_url(
        self,
        account: IntegrationAccount,
        item_id: str,
    ) -> str:
        """Return the provider web UI URL for an item.

        This method returns a URL only. It does not open a browser.
        """

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _needs_reauth(self, message: str) -> Exception:
        """Create a typed authentication error.

        Used when credentials are missing or need to be restored.
        """

        from .errors import IntegrationAuthError

        return IntegrationAuthError(message)
