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
import hashlib
import re
import threading
import logging
import uuid
from datetime import datetime
from typing import Any

from .contracts import TokenBundle
from .errors import IntegrationConfigurationError, IntegrationError


logger = logging.getLogger(__name__)

# Windows generic credential blobs are limited to 2560 bytes. JSON is ASCII
# (ensure_ascii=True), and Windows keyring may encode it as UTF-16LE.
_CHUNK_CHARS = 900
_MAX_CHUNKS = 128
_MANIFEST_KEY = "personalos_chunked_v1"
_LOCK = threading.RLock()  # One backend worker, as required by PersonalOS.



# ------------------------------------------------------------------
# Keyring import
# ------------------------------------------------------------------

try:
    import keyring


    _KEYRING_AVAILABLE = True

except ImportError:
    keyring = None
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

        provider = "availability-check"
        username = f"probe-{uuid.uuid4().hex}"
        token = TokenBundle(access_token="probe-" + "x" * 3000,
                            refresh_token=None, token_type="Bearer",
                            scopes=(), expires_at=None)
        try:
            self.save_tokens(provider=provider, account_key=username, tokens=token)
            stored = self.load_tokens(provider=provider, account_key=username)
            if stored is None or stored.access_token != token.access_token:
                return False, "Credential storage round-trip failed."
            return True, None
        except IntegrationError as exc:
            return False, str(exc)
        finally:
            try:
                self.delete_tokens(provider=provider, account_key=username)
            except IntegrationError:
                logger.warning("integration.credential_probe_cleanup_failed")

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
            with _LOCK:
                previous = keyring.get_password(service, username)
                previous_manifest = self._manifest(previous)
                manifest = None
                staged = []
                pointer = None
                try:
                    if len(payload) <= _CHUNK_CHARS:
                        pointer = payload
                    else:
                        chunks = [payload[i:i+_CHUNK_CHARS] for i in range(0, len(payload), _CHUNK_CHARS)]
                        if len(chunks) > _MAX_CHUNKS:
                            raise ValueError("credential bundle exceeds safe capacity")
                        manifest = {"generation": uuid.uuid4().hex, "count": len(chunks),
                                    "sha256": hashlib.sha256(payload.encode("ascii")).hexdigest()}
                        for i, chunk in enumerate(chunks):
                            part_service = self._part_service(service, username, manifest, i)
                            staged.append(part_service)
                            keyring.set_password(part_service, username, chunk)
                            if keyring.get_password(part_service, username) != chunk:
                                raise RuntimeError("credential part read-back mismatch")
                        pointer = json.dumps({_MANIFEST_KEY: manifest}, separators=(",", ":"))
                    # Publish only after all staged parts were successfully written.
                    keyring.set_password(service, username, pointer)
                    if keyring.get_password(service, username) != pointer:
                        raise RuntimeError("credential pointer read-back mismatch")
                except Exception:
                    # If publishing failed, preserve the previous generation.
                    # If the active pointer cannot be established, do not delete
                    # possibly live parts: losing credentials would be worse.
                    try:
                        active = keyring.get_password(service, username)
                        if active != previous and pointer is not None and active == pointer:
                            if previous is None:
                                keyring.delete_password(service, username)
                            else:
                                keyring.set_password(service, username, previous)
                            active = keyring.get_password(service, username)
                        if active == previous:
                            for part_service in staged:
                                self._cleanup_part(part_service, username)
                    except Exception:
                        logger.warning("integration.credential_rollback_unconfirmed")
                    raise
                if previous_manifest is not None:
                    self._cleanup_generation(service, username, previous_manifest)
        except Exception as exc:
            raise self._store_error("save", provider, exc, len(payload)) from None

        logger.info("integration.credentials_saved", extra={"provider": provider})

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
            with _LOCK:
                payload = keyring.get_password(service, username)
                if not payload:
                    return None
                manifest = self._manifest(payload)
                if manifest is not None:
                    parts = []
                    for i in range(manifest["count"]):
                        part = keyring.get_password(self._part_service(service, username, manifest, i), username)
                        if not part or len(part) > _CHUNK_CHARS:
                            raise ValueError("missing or invalid credential part")
                        parts.append(part)
                    payload = "".join(parts)
                    if hashlib.sha256(payload.encode("ascii")).hexdigest() != manifest["sha256"]:
                        raise ValueError("credential checksum mismatch")
                result = self._deserialize(payload)
                if result is None:
                    raise ValueError("invalid stored credential")
                return result
        except Exception as exc:
            raise self._store_error("load", provider, exc) from None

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

        self._require_keyring()
        service = self.service_name(provider)
        username = self.username(account_key)
        try:
            with _LOCK:
                previous = keyring.get_password(service, username)
                if previous is None:
                    return
                manifest = self._manifest(previous)
                # Delete the pointer only after all parts are removed. If cleanup
                # fails, keep the pointer so a repeated disconnect can retry.
                if manifest is not None:
                    for i in range(manifest["count"]):
                        self._delete_if_present(self._part_service(service, username, manifest, i), username)
                self._delete_if_present(service, username)
        except Exception as exc:
            raise self._store_error("delete", provider, exc) from None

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
    def _manifest(payload: str | None) -> dict | None:
        if not payload:
            return None
        data = json.loads(payload)
        if not isinstance(data, dict) or _MANIFEST_KEY not in data:
            return None
        value = data[_MANIFEST_KEY]
        if (not isinstance(value, dict)
                or not isinstance(value.get("generation"), str)
                or not re.fullmatch(r"[0-9a-f]{32}", value["generation"])
                or type(value.get("count")) is not int
                or not 1 <= value["count"] <= _MAX_CHUNKS
                or not isinstance(value.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", value["sha256"])):
            raise ValueError("invalid credential manifest")
        return value

    @staticmethod
    def _part_service(service: str, username: str, manifest: dict, index: int) -> str:
        account_hash = hashlib.sha256(username.encode("utf-8")).hexdigest()
        return f"{service}.bundle.{account_hash}.{manifest['generation']}.{index}"

    @staticmethod
    def _delete_if_present(service: str, username: str) -> None:
        if keyring.get_password(service, username) is not None:
            keyring.delete_password(service, username)
            if keyring.get_password(service, username) is not None:
                raise RuntimeError("credential deletion not confirmed")

    def _cleanup_part(self, service: str, username: str) -> None:
        try:
            self._delete_if_present(service, username)
        except Exception:
            logger.warning("integration.credential_part_cleanup_failed")

    def _cleanup_generation(self, service: str, username: str, manifest: dict) -> None:
        for i in range(manifest["count"]):
            self._cleanup_part(self._part_service(service, username, manifest, i), username)

    @staticmethod
    def _store_error(operation: str, provider: str, exc: Exception, chars: int | None = None) -> IntegrationError:
        # Avoid exception text: backend errors might include secret values.
        code = getattr(exc, "winerror", None)
        if not isinstance(code, int) and exc.args and type(exc.args[0]) is int:
            code = exc.args[0]
        code = code if isinstance(code, int) else None
        logger.error("integration.credential_operation_failed", extra={
            "operation": operation, "provider": provider, "error_type": type(exc).__name__,
            "winerror": code, "payload_chars": chars})
        hint = f" (Windows error {code})" if code is not None else f" ({type(exc).__name__})"
        return IntegrationError(
            f"Credential storage {operation} failed{hint}. Check the Integrations credential storage test "
            "and Windows Credential Manager in your signed-in desktop session. Reconnect if necessary.",
            code={"save":"credential_store_failed","load":"credential_load_failed","delete":"credential_delete_failed"}[operation])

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
            "extra": {k: v for k, v in tokens.extra.items() if k != "id_token"},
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
