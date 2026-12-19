"""OAuth loopback callback handler.

The user's browser is redirected here from Google or Microsoft after
they approve (or reject) the application. We exchange the authorization
code for tokens via the provider's ``connect_finish`` and respond with
a small HTML page telling the user they can close the window.

This handler is intentionally unauthenticated: the user is coming from
the provider's site, not from our frontend. The ``state`` parameter
(10-minute TTL, single-use) is the CSRF defense — it is validated by
``provider.connect_finish``.

No tokens or secrets are ever written to the HTML response. Only the
connected account's email is shown (which the user just authenticated
as, and which the provider already displayed on the consent screen).
"""

from __future__ import annotations

import html
import logging

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse

from ..deps import get_integration_registry, get_settings_dep
from ...config import Settings
from ...integrations.errors import (
    IntegrationAuthError,
    IntegrationConfigurationError,
    IntegrationError,
    IntegrationNotFoundError,
)
from ...integrations.registry import IntegrationRegistry


logger = logging.getLogger(__name__)


router = APIRouter(prefix="/integrations/oauth/callback")


_STYLE = """
  body { font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
         background: #0f1117; color: #e5e7eb; margin: 0;
         display: flex; align-items: center; justify-content: center;
         min-height: 100vh; }
  .card { background: #1a1d26; border: 1px solid #2c3040;
          border-radius: 12px; padding: 32px 40px; max-width: 480px;
          box-shadow: 0 8px 32px rgba(0,0,0,0.4); }
  h1 { font-size: 20px; margin: 0 0 8px; }
  h1.error { color: #f87171; }
  h1.success { color: #4ade80; }
  p { color: #9ca3af; margin: 8px 0; line-height: 1.5; }
  .note { font-size: 13px; color: #6b7280; margin-top: 20px; }
  .provider { font-family: ui-monospace, Menlo, Consolas, monospace;
              color: #93c5fd; }
  code { background: #0f1117; padding: 2px 6px; border-radius: 4px;
         font-size: 12px; }
"""


def _page(title: str, body_html: str) -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
  <meta name="color-scheme" content="dark">
  <style>{_STYLE}</style>
</head>
<body>
  <div class="card">
    {body_html}
  </div>
</body>
</html>""",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


def _error_page(title: str, message: str, *, detail: str | None = None) -> HTMLResponse:
    detail_html = ""
    if detail:
        detail_html = f'<p class="note">Details: <code>{html.escape(detail)}</code></p>'
    return _page(
        title,
        f"""
    <h1 class="error">{html.escape(title)}</h1>
    <p>{html.escape(message)}</p>
    {detail_html}
    <p class="note">You may close this window and return to PersonalOS.</p>
    """,
    )


def _success_page(provider: str, email: str | None) -> HTMLResponse:
    account_html = ""
    if email:
        account_html = f"<p>Connected as <code>{html.escape(email)}</code>.</p>"
    return _page(
        "Connected",
        f"""
    <h1 class="success">Connected</h1>
    <p><span class="provider">{html.escape(provider)}</span> is now connected to PersonalOS.</p>
    {account_html}
    <p class="note">You may close this window and return to PersonalOS.</p>
    """,
    )


@router.get(
    "/{provider}",
    summary="OAuth loopback callback (provider redirect)",
    response_class=HTMLResponse,
)
async def oauth_callback(
    provider: str,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> HTMLResponse:
    if not settings.integrations_enabled:
        return _error_page(
            "Integrations disabled",
            "PersonalOS is not accepting integrations. Ask the user to "
            "enable PERSONALOS_INTEGRATIONS_ENABLED.",
        )

    if error:
        logger.info(
            "integration.oauth.provider_error",
            extra={"provider": provider, "error": error},
        )
        return _error_page(
            "Authorization cancelled",
            "The provider reported an error before returning an authorization code. "
            "If you cancelled the consent screen, no changes were made.",
            detail=f"{error}: {error_description}" if error_description else error,
        )

    if not code or not state:
        return _error_page(
            "Invalid callback",
            "The callback did not include the expected 'code' and 'state' parameters.",
        )

    prov = registry.get(provider)
    if prov is None:
        return _error_page(
            "Unknown provider",
            f"PersonalOS does not have a provider registered as '{provider}'.",
        )

    try:
        account = await prov.connect_finish(state=state, code=code)
    except IntegrationAuthError as exc:
        logger.warning(
            "integration.oauth.auth_error",
            extra={"provider": provider, "error": exc.code},
        )
        return _error_page(
            "Authorization rejected",
            "The provider did not accept the authorization. Try connecting again.",
            detail=exc.message,
        )
    except IntegrationConfigurationError as exc:
        logger.warning(
            "integration.oauth.config_error",
            extra={"provider": provider, "error": exc.code},
        )
        return _error_page(
            "Configuration error",
            "PersonalOS is not correctly configured for this provider.",
            detail=exc.message,
        )
    except IntegrationNotFoundError as exc:
        return _error_page(
            "Authorization not found",
            "The authorization attempt has expired or already been used. "
            "Start a new connection from the Integrations page.",
            detail=exc.message,
        )
    except IntegrationError as exc:
        logger.exception(
            "integration.oauth.failed", extra={"provider": provider}
        )
        return _error_page(
            "Connection failed",
            "Something went wrong while completing the connection.",
            detail=exc.message,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception(
            "integration.oauth.unexpected",
            extra={
                "provider": provider,
                "exception_type": type(exc).__name__,
            },
        )

        return _error_page(
            "Unexpected error",
            "An unexpected error occurred while completing the connection.",
            detail=(
                f"{type(exc).__name__}. "
                "Check the backend terminal for the full traceback."
            ),
        )
    logger.info(
        "integration.oauth.connected",
        extra={
            "provider": provider,
            "account_key": account.account_key,
        },
    )
    return _success_page(provider=provider, email=account.email)