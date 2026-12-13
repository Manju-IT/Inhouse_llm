"""Provider-agnostic integration errors.

Every provider raises one of these; the API layer maps them to HTTP
status codes and the agent tools map them to ``ToolPermanentError`` /
``ToolRecoverableError``.
"""

from __future__ import annotations


class IntegrationError(Exception):
    code = "integration_error"
    default_message = "The integration reported an error."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict | None = None,
    ) -> None:
        super().__init__(message or self.default_message)
        self.message = message or self.default_message
        if code is not None:
            self.code = code
        self.details = details or {}


class IntegrationConfigurationError(IntegrationError):
    """OAuth client not configured, or required library missing."""

    code = "integration_not_configured"
    default_message = (
        "This integration is not configured. "
        "Add the OAuth client ID and secret to backend/.env."
    )


class IntegrationAuthError(IntegrationError):
    """The account needs re-authorization (expired or revoked)."""

    code = "integration_needs_reauth"
    default_message = (
        "The connected account needs to be re-authorized. Reconnect it "
        "from the Integrations page."
    )


class IntegrationNotFoundError(IntegrationError):
    code = "integration_not_found"
    default_message = "The requested item or account was not found."


class IntegrationRateLimitError(IntegrationError):
    code = "integration_rate_limited"
    default_message = "The provider rate-limited the request. Try again shortly."


class IntegrationUnavailableError(IntegrationError):
    """Provider is reachable but the specific capability is not available."""

    code = "integration_unavailable"
    default_message = "This capability is not available for this account."