"""Shared helpers for integration tools.

Resolves an :class:`IntegrationAccount` from the current DB session given
a provider name and an optional account id. Every integration tool starts
by calling :func:`resolve_account` so the user can always add a second
account later without changing the tool surface.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from ...database.enums import IntegrationAuthKind, IntegrationStatus
from ...database.models import IntegrationAccount
from ...database.repositories import IntegrationAccountRepository
from ...integrations.errors import (
    IntegrationAuthError,
    IntegrationConfigurationError,
    IntegrationError,
    IntegrationNotFoundError,
    IntegrationRateLimitError,
    IntegrationUnavailableError,
)
from ..base import ToolContext, ToolPermanentError, ToolRecoverableError


async def resolve_account(
    session: AsyncSession,
    *,
    provider: str,
    account_id: int | None,
) -> IntegrationAccount:
    """Return the target account or raise a ``ToolPermanentError``.

    If ``account_id`` is given, that exact account is used. Otherwise the
    sole connected account for the provider is used. If no account is
    connected, the error message tells the user which page to visit.
    """
    repo = IntegrationAccountRepository(session)
    if account_id is not None:
        row = await repo.get(account_id)
        if row is None or row.provider != provider:
            raise ToolPermanentError(
                f"No {provider} account with id {account_id}.",
                code="account_not_found",
            )
        if row.status != IntegrationStatus.CONNECTED.value:
            raise ToolPermanentError(
                f"The {provider} account needs to be reconnected. "
                f"Open the Integrations page and click Reconnect.",
                code="account_not_connected",
            )
        return row

    accounts = [
        r
        for r in await repo.list_by_provider(provider)
        if r.status == IntegrationStatus.CONNECTED.value
    ]
    if not accounts:
        raise ToolPermanentError(
            f"No {provider} account is connected. Open the Integrations "
            f"page to connect one.",
            code="no_connected_account",
        )
    if len(accounts) != 1:
        raise ToolPermanentError(
            f"Multiple {provider} accounts are connected. Choose an account on Integrations "
            f"and append 'using account ID' to the request. Available account IDs: "
            + ", ".join(str(a.id) for a in accounts),
            code="account_ambiguous",
        )
    return accounts[0]


def require_registry(context: ToolContext):
    if context.services.integration_registry is None:
        raise ToolPermanentError(
            "Integration registry is not initialized.",
            code="unavailable",
        )
    return context.services.integration_registry


def require_attachment_service(context: ToolContext):
    if context.services.attachment_service is None:
        raise ToolPermanentError(
            "Attachment service is not initialized.",
            code="unavailable",
        )
    return context.services.attachment_service


def map_integration_error(exc: Exception) -> ToolPermanentError:
    """Convert an integration exception to a tool-level error.

    All provider errors become permanent tool errors: retrying the same
    arguments will fail the same way. The agent replans instead.
    """
    if isinstance(exc, IntegrationAuthError):
        return ToolPermanentError(
            exc.message, code="needs_reauth"
        )
    if isinstance(exc, IntegrationConfigurationError):
        return ToolPermanentError(
            exc.message, code="not_configured"
        )
    if isinstance(exc, IntegrationNotFoundError):
        return ToolPermanentError(
            exc.message, code="not_found"
        )
    if isinstance(exc, IntegrationRateLimitError):
        # Rate limits are recoverable — the executor may retry.
        raise ToolRecoverableError(
            exc.message, code="rate_limited"
        ) from exc
    if isinstance(exc, IntegrationUnavailableError):
        return ToolPermanentError(
            exc.message, code="unavailable"
        )
    if isinstance(exc, IntegrationError):
        return ToolPermanentError(
            exc.message, code=exc.code
        )
    return ToolPermanentError(
        f"{type(exc).__name__}: {str(exc)[:500]}",
        code="integration_error",
    )


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()