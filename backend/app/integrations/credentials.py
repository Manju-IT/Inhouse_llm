"""Windows Credential Manager wrapper.

All OAuth tokens live in the OS credential store, indexed by
(service_name, username).

Storage scheme:
- Service name: f"{prefix}.{provider}"
- Username: account_key
- Value: JSON-serialized TokenBundle

OAuth tokens are never logged or stored in the database.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from typing import Any

from .contracts import TokenBundle
from .errors import IntegrationConfigurationError, IntegrationError


logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Keyring import
# ------------------------------------------------------------------

try:
    import keyring

    from keyring.errors import KeyringError

    _KEYRING_AVAILABLE = True

except ImportError:
    keyring = None
    KeyringError = Exception
    _KEYRING_AVAILABLE = False


class CredentialStore:
    """Secure credential storage using the operating system keyring."""

    def __init__(self, *, service_prefix: str) -> None:
        self.service_prefix = service_prefix

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    def is_available(self) -> tuple[bool, str | None]:
        """Verify that the configured keyring can actually store secrets.

        Performs a temporary write/read/delete operation.

        No real OAuth credentials are used during this check.
        """

        if not _KEYRING_AVAILABLE:
            return (
                False,
                "The 'keyring' package is not installed. "
                "Install it using: pip install keyring",
            )

        service = f"{self.service_prefix}.availability-check"
        username = f"probe-{uuid.uuid4().hex}"
        test_value = uuid.uuid4().hex

        try:
            backend = keyring.get_keyring()

            # A backend object existing does not guarantee that
            # Windows Credential Manager is operational.
            keyring.set_password(
                service,
                username,
                test_value,
            )

            stored_value = keyring.get_password(
                service,
                username,
            )

            if stored_value != test_value:
                return (
                    False,
                    "Credential storage verification failed: "
                    "stored value could not be retrieved correctly.",
                )

            return True, None

        except Exception as exc:
            logger.warning(
                "integration.credential_backend_unavailable",
                extra={
                    "backend": (
                        type(keyring.get_keyring()).__name__
                        if _KEYRING_AVAILABLE
                        else "unavailable"
                    ),
                    "error": type(exc).__name__,
                },
            )

            return (
                False,
                f"Keyring backend unavailable: {type(exc).__name__}",
            )

        finally:
            # Always attempt to remove the temporary test credential.
            try:
                if _KEYRING_AVAILABLE:
                    keyring.delete_password(service, username)
            except Exception:
                logger.warning(
                    "integration.credential_probe_cleanup_failed",
                    extra={"username": username},
                )

    def describe_backend(self) -> str:
        """Return the configured keyring backend name."""

        if not _KEYRING_AVAILABLE:
            return "unavailable"

        try:
            backend = keyring.get_keyring()

            return (
                getattr(backend, "name", None)
                or type(backend).__name__
            )

        except Exception as exc:
            logger.warning(
                "integration.credential_backend_detection_failed",
                extra={"error": type(exc).__name__},
            )

            return "unknown"

    # ------------------------------------------------------------------
    # Naming
    # ------------------------------------------------------------------

    def service_name(self, provider: str) -> str:
        """Build the keyring service name for a provider."""

        return f"{self.service_prefix}.{provider}"

    def username(self, account_key: str) -> str:
        """Use the provider account key as the keyring username."""

        return account_key

    # ------------------------------------------------------------------
    # Save
    # ------------------------------------------------------------------

    def save_tokens(
        self,
        *,
        provider: str,
        account_key: str,
        tokens: TokenBundle,
    ) -> None:
        """Save OAuth tokens securely in the OS credential store."""

        self._require_keyring()

        payload = self._serialize(tokens)
        service = self.service_name(provider)
        username = self.username(account_key)

        try:
            keyring.set_password(
                service,
                username,
                payload,
            )

        except Exception as exc:
            logger.error(
                "integration.credentials_save_failed",
                extra={
                    "provider": provider,
                    "error": type(exc).__name__,
                },
            )

            raise IntegrationError(
                f"Failed to store credentials: {type(exc).__name__}",
                code="credential_store_failed",
            ) from exc

        logger.info(
            "integration.credentials_saved",
            extra={
                "provider": provider,
                "account_key": account_key,
            },
        )

    # ------------------------------------------------------------------
    # Load
    # ------------------------------------------------------------------

    def load_tokens(
        self,
        *,
        provider: str,
        account_key: str,
    ) -> TokenBundle | None:
        """Retrieve OAuth tokens from the OS credential store."""

        self._require_keyring()

        service = self.service_name(provider)
        username = self.username(account_key)

        try:
            payload = keyring.get_password(
                service,
                username,
            )

        except Exception as exc:
            logger.warning(
                "integration.credential_load_failed",
                extra={
                    "provider": provider,
                    "error": type(exc).__name__,
                },
            )

            raise IntegrationError(
                f"Failed to retrieve credentials: {type(exc).__name__}",
                code="credential_load_failed",
            ) from exc

        if not payload:
            return None

        return self._deserialize(payload)

    # ------------------------------------------------------------------
    # Delete
    # ------------------------------------------------------------------

    def delete_tokens(
        self,
        *,
        provider: str,
        account_key: str,
    ) -> None:
        """Delete OAuth tokens from the OS credential store."""

        if not _KEYRING_AVAILABLE:
            return

        service = self.service_name(provider)
        username = self.username(account_key)

        try:
            keyring.delete_password(
                service,
                username,
            )

        except KeyringError:
            # Missing credentials are normal during repeated deletion.
            pass

        except Exception as exc:
            logger.warning(
                "integration.credential_delete_failed",
                extra={
                    "provider": provider,
                    "error": type(exc).__name__,
                },
            )

    # ------------------------------------------------------------------
    # Existence
    # ------------------------------------------------------------------

    def has_tokens(
        self,
        *,
        provider: str,
        account_key: str,
    ) -> bool:
        """Check whether an account has stored OAuth credentials."""

        return (
            self.load_tokens(
                provider=provider,
                account_key=account_key,
            )
            is not None
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _require_keyring() -> None:
        """Ensure the keyring package is installed."""

        if not _KEYRING_AVAILABLE:
            raise IntegrationConfigurationError(
                "Credential storage is unavailable. "
                "Install the 'keyring' package."
            )

    @staticmethod
    def _serialize(tokens: TokenBundle) -> str:
        """Serialize a TokenBundle into JSON."""

        payload: dict[str, Any] = {
            "access_token": tokens.access_token,
            "refresh_token": tokens.refresh_token,
            "token_type": tokens.token_type,
            "scopes": list(tokens.scopes),
            "expires_at": (
                tokens.expires_at.isoformat()
                if tokens.expires_at
                else None
            ),
            "extra": tokens.extra,
        }

        return json.dumps(
            payload,
            separators=(",", ":"),
        )

    @staticmethod
    def _deserialize(payload: str) -> TokenBundle | None:
        """Deserialize JSON into a validated TokenBundle."""

        try:
            data = json.loads(payload)

            if not isinstance(data, dict):
                return None

        except (TypeError, ValueError):
            return None

        access_token = data.get("access_token")

        if not isinstance(access_token, str) or not access_token:
            return None

        refresh_token = data.get("refresh_token")

        if not isinstance(refresh_token, str):
            refresh_token = None

        token_type = data.get("token_type")

        if not isinstance(token_type, str):
            token_type = "Bearer"

        expires_at: datetime | None = None
        expires_raw = data.get("expires_at")

        if isinstance(expires_raw, str):
            try:
                expires_at = datetime.fromisoformat(expires_raw)
            except ValueError:
                expires_at = None

        scopes_raw = data.get("scopes") or []

        if not isinstance(scopes_raw, (list, tuple)):
            scopes_raw = []

        scopes = tuple(
            scope
            for scope in scopes_raw
            if isinstance(scope, str)
        )

        extra = data.get("extra")

        if not isinstance(extra, dict):
            extra = {}

        return TokenBundle(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type=token_type,
            scopes=scopes,
            expires_at=expires_at,
            extra=extra,
        )
