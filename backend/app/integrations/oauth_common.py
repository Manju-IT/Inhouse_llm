"""Generic OAuth 2.0 helper for authorization-code + PKCE flows.

Used by every Phase 6 provider. Handles:

- PKCE ``code_verifier`` / ``code_challenge`` generation (S256).
- ``state`` parameter generation and persistence (anti-CSRF).
- Authorization URL construction.
- Token exchange at ``token_endpoint``.
- Token refresh at the same endpoint.
- Preservation of the old refresh token when the token endpoint does
  not return a new one (Google and Microsoft both omit it on refresh).

The helper does **not** know about accounts, keyring, or the database.
The caller (a provider) is responsible for persisting the resulting
:class:`TokenBundle` to the credential store and to the account row.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx

from .contracts import TokenBundle
from .errors import IntegrationAuthError, IntegrationError


logger = logging.getLogger(__name__)


_DEFAULT_HTTP_TIMEOUT = httpx.Timeout(30.0, connect=10.0)


@dataclass(frozen=True)
class OAuthStartResult:
    authorization_url: str
    state: str
    redirect_uri: str
    expires_in_seconds: int


class OAuthHelper:
    """Provider-agnostic authorization-code + PKCE helper."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str | None,
        authorization_endpoint: str,
        token_endpoint: str,
        redirect_uri: str,
        scopes: tuple[str, ...],
        extra_auth_params: dict[str, str] | None = None,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.authorization_endpoint = authorization_endpoint
        self.token_endpoint = token_endpoint
        self.redirect_uri = redirect_uri
        self.scopes = tuple(scopes)
        self.extra_auth_params = dict(extra_auth_params or {})

    # ------------------------------------------------------------------
    # PKCE helpers (public for testability)
    # ------------------------------------------------------------------

    @staticmethod
    def generate_verifier() -> str:
        # 86 chars URL-safe; within the 43-128 char PKCE range.
        return secrets.token_urlsafe(64)

    @staticmethod
    def compute_challenge(verifier: str) -> str:
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    # ------------------------------------------------------------------
    # Authorization URL
    # ------------------------------------------------------------------

    def build_authorization_url(
        self,
        *,
        state: str,
        code_challenge: str,
    ) -> str:
        params: dict[str, str] = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": " ".join(self.scopes),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        for key, value in self.extra_auth_params.items():
            params.setdefault(key, value)
        sep = "&" if "?" in self.authorization_endpoint else "?"
        return f"{self.authorization_endpoint}{sep}{urlencode(params)}"

    # ------------------------------------------------------------------
    # Token exchange
    # ------------------------------------------------------------------

    async def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> TokenBundle:
        payload: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": self.client_id,
            "code_verifier": code_verifier,
        }
        if self.client_secret:
            payload["client_secret"] = self.client_secret

        async with httpx.AsyncClient(timeout=_DEFAULT_HTTP_TIMEOUT) as client:
            try:
                response = await client.post(
                    self.token_endpoint,
                    data=payload,
                    headers={"Accept": "application/json"},
                )
            except httpx.HTTPError as exc:
                raise IntegrationError(
                    f"Token endpoint unreachable: {type(exc).__name__}",
                    code="oauth_unreachable",
                ) from exc

        if not response.is_success:
            raise self._parse_token_error(response, phase="exchange")
        try:
            data = response.json()
        except ValueError as exc:
            raise IntegrationError(
                "Token endpoint returned non-JSON.", code="oauth_bad_response"
            ) from exc
        return self._parse_token_bundle(data, fallback_refresh_token=None)

    async def refresh(self, refresh_token: str) -> TokenBundle:
        payload: dict[str, str] = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": self.client_id,
        }
        if self.client_secret:
            payload["client_secret"] = self.client_secret

        async with httpx.AsyncClient(timeout=_DEFAULT_HTTP_TIMEOUT) as client:
            try:
                response = await client.post(
                    self.token_endpoint,
                    data=payload,
                    headers={"Accept": "application/json"},
                )
            except httpx.HTTPError as exc:
                raise IntegrationAuthError(
                    f"Token endpoint unreachable while refreshing: "
                    f"{type(exc).__name__}. Reconnect the account if this "
                    f"persists."
                ) from exc

        if not response.is_success:
            if response.status_code in (400, 401):
                # Invalid_grant → refresh token is dead. User must reconnect.
                raise IntegrationAuthError(
                    "Refresh token is no longer valid. Reconnect the account."
                )
            raise self._parse_token_error(response, phase="refresh")
        try:
            data = response.json()
        except ValueError as exc:
            raise IntegrationError(
                "Refresh endpoint returned non-JSON.",
                code="oauth_bad_response",
            ) from exc
        return self._parse_token_bundle(
            data, fallback_refresh_token=refresh_token
        )

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    def _parse_token_bundle(
        self,
        data: dict[str, Any],
        *,
        fallback_refresh_token: str | None,
    ) -> TokenBundle:
        access_token = data.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise IntegrationError(
                "Token response is missing 'access_token'.",
                code="oauth_bad_response",
            )
        refresh_token_raw = data.get("refresh_token")
        refresh_token = (
            refresh_token_raw if isinstance(refresh_token_raw, str) and refresh_token_raw
            else fallback_refresh_token
        )
        token_type = data.get("token_type")
        token_type = token_type if isinstance(token_type, str) else "Bearer"

        scope_raw = data.get("scope")
        if isinstance(scope_raw, str):
            scopes = tuple(s for s in scope_raw.split() if s)
        else:
            scopes = self.scopes

        expires_at: datetime | None = None
        expires_in = data.get("expires_in")
        try:
            seconds = int(expires_in)
        except (TypeError, ValueError):
            seconds = 0
        if seconds > 0:
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=seconds)

        extra: dict[str, Any] = {}
        if "id_token" in data and isinstance(data["id_token"], str):
            extra["id_token"] = data["id_token"]

        return TokenBundle(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type=token_type,
            scopes=scopes,
            expires_at=expires_at,
            extra=extra,
        )

    def _parse_token_error(
        self, response: httpx.Response, *, phase: str
    ) -> IntegrationError:
        message = "OAuth token endpoint returned an error."
        code = f"oauth_{phase}_failed"
        try:
            data = response.json()
        except ValueError:
            data = {}
        if isinstance(data, dict):
            err = data.get("error")
            desc = data.get("error_description") or data.get("error_uri")
            if err == "invalid_grant":
                return IntegrationAuthError(
                    "The authorization is no longer valid. Reconnect the account."
                )
            if isinstance(err, str):
                code = f"oauth_{err}"
            if isinstance(desc, str) and desc:
                message = desc
        return IntegrationError(
            message[:500],
            code=code,
            details={"status": response.status_code},
        )