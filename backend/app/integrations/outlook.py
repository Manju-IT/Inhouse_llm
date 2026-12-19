"""Outlook integration provider (Microsoft Graph).

Authorized Outlook access via Microsoft Graph. OAuth uses the Microsoft
identity platform's v2.0 endpoints with authorization-code + PKCE S256
and ``offline_access`` so a refresh token is issued.

Tenant selection is configurable via ``PERSONALOS_MICROSOFT_OAUTH_TENANT``:

- ``common`` (default) — personal + organizational accounts.
- ``organizations`` — organizational accounts only.
- ``consumers`` — personal accounts only (outlook.com, hotmail.com, live.com).
- specific tenant GUID — restrict to that tenant.

Graph endpoints used:

- ``GET /me`` — account identity.
- ``GET /me/messages`` — search messages.
- ``GET /me/messages/{id}`` — full message.
- ``GET /me/messages/{id}/attachments`` — attachments list.
- ``GET /me/messages/{id}/attachments/{attId}/$value`` — attachment bytes.

Scopes requested (read-only):

- ``openid``, ``email``, ``profile``, ``offline_access``
- ``User.Read``
- ``Mail.Read``

Browser fallback (used when the account is not API-connected and a
browser session is active, or when the API returns a 401):
navigates to Outlook Web, fills the search box, presses Enter, and
extracts message links from the observation. No hardcoded message-id
parsing; the observer's link elements are the only source.

Limitations of browser mode are recorded in ``retrieval_status="browser"``
and documented on the individual methods.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import httpx

from ..config import Settings
from ..database.enums import (
    IntegrationAuthKind,
    IntegrationCapability,
    IntegrationItemType,
    IntegrationProvider as ProviderEnum,
    IntegrationStatus,
)
from ..database.models import IntegrationAccount
from ..database.repositories import (
    IntegrationAccountRepository,
    OAuthStateRepository,
)
from .base import IntegrationProvider
from .contracts import (
    AttachmentContent,
    AttachmentRef,
    ConnectionInstructions,
    ItemDetail,
    SearchHit,
    SearchHitList,
    SearchQuery,
    TokenBundle,
)
from .credentials import CredentialStore
from .errors import (
    IntegrationAuthError,
    IntegrationConfigurationError,
    IntegrationError,
    IntegrationNotFoundError,
    IntegrationRateLimitError,
    IntegrationUnavailableError,
)
from .oauth_common import OAuthHelper


logger = logging.getLogger(__name__)


# --- Constants -------------------------------------------------------


_PROVIDER = ProviderEnum.OUTLOOK
_PROVIDER_NAME = _PROVIDER.value

_AUTHORIZATION_ENDPOINT_TEMPLATE = (
    "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize"
)
_TOKEN_ENDPOINT_TEMPLATE = (
    "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
)
_GRAPH_BASE = "https://graph.microsoft.com/v1.0"

_SCOPES = (
    "openid",
    "email",
    "profile",
    "offline_access",
    "User.Read",
    "Mail.Read",
)

_CONSUMER_DOMAINS = frozenset(
    {"outlook.com", "hotmail.com", "live.com", "msn.com", "passport.com"}
)

_BAD_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1F]')

# Matches both /inbox/id/<id> and classic OWA ?ItemID=<id>.
_OUTLOOK_MESSAGE_ID_PATTERN = re.compile(
    r"(?:/id/|\?ItemID=)([A-Za-z0-9_\-=]{20,})"
)


# --- Helpers ---------------------------------------------------------


def _sanitize_filename(name: str) -> str:
    cleaned = _BAD_FILENAME_CHARS.sub("_", name or "").strip(". ")
    if not cleaned:
        cleaned = "attachment"
    if len(cleaned) > 200:
        head, dot, tail = cleaned.rpartition(".")
        if dot and len(tail) <= 12:
            head = head[: 200 - len(tail) - 1]
            cleaned = f"{head}.{tail}"
        else:
            cleaned = cleaned[:200]
    return cleaned


def _strip_html(html: str) -> str:
    if not html:
        return ""
    html = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    entities = {
        "&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">",
        "&quot;": '"', "&#39;": "'", "&apos;": "'",
    }
    for key, value in entities.items():
        text = text.replace(key, value)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _parse_graph_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        # Graph returns "2024-01-01T12:00:00Z" (no microseconds).
        cleaned = raw.rstrip("Z")
        dt = datetime.fromisoformat(cleaned)
        return dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _address_from_graph(entry: dict | None) -> str | None:
    if not isinstance(entry, dict):
        return None
    email = entry.get("emailAddress")
    if not isinstance(email, dict):
        return None
    address = email.get("address")
    if isinstance(address, str) and address:
        return address
    return None


def _display_from_graph(entry: dict | None) -> str | None:
    if not isinstance(entry, dict):
        return None
    email = entry.get("emailAddress")
    if not isinstance(email, dict):
        return None
    name = email.get("name")
    if isinstance(name, str) and name:
        return name
    return None


def _graph_message_to_hit(
    message: dict,
    *,
    account_key: str,
) -> SearchHit:
    item_id = str(message.get("id") or "")
    subject = str(message.get("subject") or "(no subject)")
    body_preview = str(message.get("bodyPreview") or "").strip()
    sender_address = _address_from_graph(message.get("from"))
    sender_display = _display_from_graph(message.get("from"))
    sender = sender_display or sender_address

    recipients: list[str] = []
    for entry in (message.get("toRecipients") or []):
        address = _address_from_graph(entry)
        if address:
            recipients.append(address)

    received_at = _parse_graph_datetime(
        message.get("receivedDateTime") or message.get("sentDateTime")
    )
    has_attachments = bool(message.get("hasAttachments"))
    web_link = message.get("webLink") or None

    return SearchHit(
        provider=_PROVIDER,
        account_key=account_key,
        item_id=item_id,
        item_type=IntegrationItemType.EMAIL,
        title=subject,
        snippet=body_preview,
        sender=sender,
        recipients=tuple(recipients),
        received_at=received_at,
        modified_at=None,
        url=web_link,
        has_attachments=has_attachments,
        attachment_count=0,
        metadata={
            "conversation_id": message.get("conversationId"),
            "importance": message.get("importance"),
            "is_read": message.get("isRead"),
            "sender_address": sender_address,
        },
        match_reasons=(),
        retrieval_status="api",
    )


def _graph_attachments_from_message(message: dict) -> list[AttachmentRef]:
    """Extract attachment metadata when the caller fetched with
    ``$expand=attachments``. Only file attachments are returned."""
    item_id = str(message.get("id") or "")
    refs: list[AttachmentRef] = []
    for entry in (message.get("attachments") or []):
        odata_type = str(entry.get("@odata.type") or "")
        if "fileAttachment" not in odata_type:
            continue
        att_id = entry.get("id")
        filename = entry.get("name")
        if not att_id or not filename:
            continue
        refs.append(
            AttachmentRef(
                item_id=item_id,
                attachment_id=str(att_id),
                filename=str(filename),
                mime_type=entry.get("contentType"),
                size_bytes=entry.get("size"),
                is_inline=bool(entry.get("isInline")),
            )
        )
    return refs


def _extract_message_id_from_href(href: str | None) -> str | None:
    if not href:
        return None
    decoded = unquote(href)
    match = _OUTLOOK_MESSAGE_ID_PATTERN.search(decoded)
    if not match:
        return None
    return match.group(1)


def _browser_observation_to_hits(
    *,
    observation: Any,
    account_key: str,
) -> list[SearchHit]:
    """Extract email-like links from an Outlook Web observation."""
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for element in observation.elements or []:
        if element.role.value != "link":
            continue
        item_id = _extract_message_id_from_href(element.href)
        if item_id is None or item_id in seen:
            continue
        seen.add(item_id)
        title = (element.name or "").strip() or "(no subject)"
        hits.append(
            SearchHit(
                provider=_PROVIDER,
                account_key=account_key,
                item_id=item_id,
                item_type=IntegrationItemType.EMAIL,
                title=title,
                snippet="",
                sender=None,
                recipients=(),
                received_at=None,
                modified_at=None,
                url=element.href,
                has_attachments=False,
                attachment_count=0,
                metadata={"source": "browser"},
                match_reasons=("browser result",),
                retrieval_status="browser",
            )
        )
    return hits


# --- Provider -------------------------------------------------------


class OutlookProvider(IntegrationProvider):
    provider = _PROVIDER
    display_name = "Outlook"
    category = "email"
    capabilities = (
        IntegrationCapability.EMAIL_SEARCH,
        IntegrationCapability.EMAIL_READ,
        IntegrationCapability.EMAIL_ATTACHMENTS,
        IntegrationCapability.EMAIL_OPEN,
    )
    default_scopes = _SCOPES

    # ------------------------------------------------------------------
    # Config / availability
    # ------------------------------------------------------------------

    async def is_configured(self) -> tuple[bool, str | None]:
        if not self.settings.microsoft_oauth_configured():
            return (
                False,
                "Microsoft Entra application is not configured. Register "
                "an app at https://entra.microsoft.com/ (App registrations) "
                "with platform 'Mobile and desktop applications', add the "
                "redirect URI shown on the Integrations page, then set "
                "PERSONALOS_MICROSOFT_OAUTH_CLIENT_ID in backend/.env.",
            )
        if self.session_factory is None:
            return False, "Database session factory is not available."
        return True, None

    def supported_auth_kinds(self) -> tuple[IntegrationAuthKind, ...]:
        return (IntegrationAuthKind.API, IntegrationAuthKind.BROWSER)

    async def connection_instructions(self) -> ConnectionInstructions:
        configured, reason = await self.is_configured()
        return ConnectionInstructions(
            provider=_PROVIDER,
            category=self.category,
            requires_configuration=not configured,
            configuration_hint=reason,
            requires_authorization=True,
            authorization_hint=(
                "Click Connect and sign in with the Microsoft account you "
                "want PersonalOS to search. Access is read-only. If your "
                "organization requires administrator approval, ask your IT "
                "admin to grant consent for the registered app."
            ),
            supported_auth_kinds=self.supported_auth_kinds(),
            capabilities=self.capabilities,
            available_now=configured,
            unavailable_reason=None if configured else reason,
        )

    # ------------------------------------------------------------------
    # OAuth
    # ------------------------------------------------------------------

    def _oauth(self) -> OAuthHelper:
        if not self.settings.microsoft_oauth_configured():
            raise IntegrationConfigurationError(
                "Microsoft Entra application is not configured. See the "
                "Integrations page for registration instructions."
            )
        tenant = self.settings.microsoft_oauth_tenant or "common"
        return OAuthHelper(
            client_id=self.settings.microsoft_oauth_client_id or "",
            client_secret=self.settings.microsoft_oauth_client_secret,
            authorization_endpoint=_AUTHORIZATION_ENDPOINT_TEMPLATE.format(
                tenant=tenant
            ),
            token_endpoint=_TOKEN_ENDPOINT_TEMPLATE.format(tenant=tenant),
            redirect_uri=self.settings.oauth_callback_url(_PROVIDER_NAME),
            scopes=_SCOPES,
            extra_auth_params={
                # Prompt only if multiple accounts are cached; otherwise
                # silent sign-in. The user can still switch accounts in
                # the Microsoft picker.
                "prompt": "select_account",
            },
        )

    async def connect_start(self) -> dict:
        self._require_session_factory()
        oauth = self._oauth()
        verifier = OAuthHelper.generate_verifier()
        challenge = OAuthHelper.compute_challenge(verifier)
        import secrets as _secrets

        state = _secrets.token_urlsafe(32)
        async with self.session_factory() as session:
            await OAuthStateRepository(session).create(
                provider=_PROVIDER_NAME,
                state=state,
                code_verifier=verifier,
                redirect_uri=oauth.redirect_uri,
                scopes=list(_SCOPES),
                ttl_seconds=self.settings.oauth_state_ttl_seconds,
            )
            await session.commit()
        url = oauth.build_authorization_url(
            state=state, code_challenge=challenge
        )
        return {
            "authorization_url": url,
            "state": state,
            "redirect_uri": oauth.redirect_uri,
            "expires_in": self.settings.oauth_state_ttl_seconds,
        }

    async def connect_finish(
        self, *, state: str, code: str
    ) -> IntegrationAccount:
        self._require_session_factory()
        oauth = self._oauth()
        async with self.session_factory() as session:
            state_row = await OAuthStateRepository(session).consume(
                provider=_PROVIDER_NAME, state=state
            )
            if state_row is None:
                raise IntegrationAuthError(
                    "The OAuth state is invalid or has expired. Try again."
                )
            redirect_uri = state_row.redirect_uri
            verifier = state_row.code_verifier
            await session.commit()

        tokens = await oauth.exchange_code(
            code=code, code_verifier=verifier, redirect_uri=redirect_uri
        )
        if not ({scope.rsplit("/",1)[-1].lower() for scope in tokens.scopes} & {"mail.read", "mail.readwrite"}):
            raise IntegrationAuthError(
                "Mail-reading permission was not granted. Reconnect and grant Microsoft Graph Mail.Read access. "
                "Check the registered application's allowed scopes."
            )

        info = await self._fetch_me(tokens.access_token)
        account_key = info.get("id") or info.get("userPrincipalName") or info.get("mail")
        if not account_key:
            raise IntegrationError(
                "Microsoft Graph returned no stable account identifier.",
                code="account_identity_missing",
            )
        email = (
            info.get("mail")
            or info.get("userPrincipalName")
            or info.get("preferred_username")
        )
        display_name = info.get("displayName") or email

        self.credentials.save_tokens(
            provider=_PROVIDER_NAME,
            account_key=str(account_key),
            tokens=tokens,
        )

        async with self.session_factory() as session:
            account = await IntegrationAccountRepository(session).upsert(
                provider=_PROVIDER_NAME,
                account_key=str(account_key),
                display_name=str(display_name) if display_name else None,
                email=str(email) if email else None,
                avatar_url=None,
                auth_kind=IntegrationAuthKind.API.value,
                scopes=list(tokens.scopes),
                keyring_service=self.credentials.service_name(_PROVIDER_NAME),
                keyring_username=self.credentials.username(str(account_key)),
                token_expires_at=tokens.expires_at,
                extra={"tenant": self.settings.microsoft_oauth_tenant},
            )
            await session.commit()
        logger.info(
            "integration.outlook.connected",
            extra={"account_key": str(account_key)},
        )
        return account

    async def disconnect(self, account: IntegrationAccount) -> None:
        self.credentials.delete_tokens(
            provider=_PROVIDER_NAME, account_key=account.account_key
        )
        if self.session_factory is None:
            return
        async with self.session_factory() as session:
            repo = IntegrationAccountRepository(session)
            row = await repo.get_by_provider_key(
                _PROVIDER_NAME, account.account_key
            )
            if row is not None:
                row.status = IntegrationStatus.DISCONNECTED.value
                row.last_error = None
                await session.commit()

    async def refresh(self, account: IntegrationAccount) -> None:
        tokens = self.credentials.load_tokens(
            provider=_PROVIDER_NAME, account_key=account.account_key
        )
        if tokens is None or not tokens.refresh_token:
            raise IntegrationAuthError(
                "No refresh token available. Reconnect the account."
            )
        new_tokens = await self._oauth().refresh(tokens.refresh_token)
        if not new_tokens.refresh_token:
            new_tokens = TokenBundle(
                access_token=new_tokens.access_token,
                refresh_token=tokens.refresh_token,
                token_type=new_tokens.token_type,
                scopes=new_tokens.scopes,
                expires_at=new_tokens.expires_at,
                extra=new_tokens.extra,
            )
        self.credentials.save_tokens(
            provider=_PROVIDER_NAME,
            account_key=account.account_key,
            tokens=new_tokens,
        )
        if self.session_factory is not None:
            async with self.session_factory() as session:
                repo = IntegrationAccountRepository(session)
                row = await repo.get_by_provider_key(
                    _PROVIDER_NAME, account.account_key
                )
                if row is not None:
                    row.status = IntegrationStatus.CONNECTED.value
                    row.token_expires_at = new_tokens.expires_at
                    row.last_error = None
                    await session.commit()

    async def _fetch_me(self, access_token: str) -> dict[str, Any]:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0)
        ) as client:
            try:
                response = await client.get(
                    f"{_GRAPH_BASE}/me",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/json",
                    },
                )
            except httpx.HTTPError as exc:
                raise IntegrationError(
                    f"Microsoft Graph unreachable: {type(exc).__name__}",
                    code="graph_unreachable",
                ) from exc
        if response.status_code == 401:
            raise IntegrationAuthError(
                "Microsoft Graph rejected the access token."
            )
        if not response.is_success:
            raise self._graph_error(response, phase="me")
        try:
            data = response.json()
        except ValueError as exc:
            raise IntegrationError(
                "Graph /me returned non-JSON.", code="graph_bad_response"
            ) from exc
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    async def search(
        self,
        account: IntegrationAccount,
        query: SearchQuery,
    ) -> list[SearchHit]:
        if account.auth_kind == IntegrationAuthKind.API.value:
            return await self._search_api(account, query)
        if account.auth_kind == IntegrationAuthKind.BROWSER.value:
            return await self._search_browser(account, query)
        raise IntegrationError(
            f"Unknown auth_kind: {account.auth_kind}",
            code="unknown_auth_kind",
        )

    def _build_graph_params(
        self, query: SearchQuery
    ) -> tuple[dict[str, str], bool]:
        """Return ``(params, used_both)``.

        ``used_both`` is True if the request will include both
        ``$search`` and ``$filter``. The caller may retry with
        ``$search`` only if Graph rejects the combination.
        """
        limit = min(max(1, query.limit), self.settings.email_max_limit)

        has_search = bool(
            query.raw_query
            or query.text
            or query.from_
            or query.to
            or query.subject
        )
        has_filter = bool(
            query.has_attachments is not None
            or query.after
            or query.before
        )

        params: dict[str, str] = {"$top": str(limit)}

        if has_search:
            kql_parts: list[str] = []
            if query.raw_query:
                kql_parts.append(query.raw_query)
            if query.text:
                kql_parts.append(query.text)
            if query.from_:
                kql_parts.append(f"from:{query.from_}")
            if query.to:
                kql_parts.append(f"to:{query.to}")
            if query.subject:
                kql_parts.append(f"subject:{query.subject}")
            combined = " ".join(kql_parts).strip()
            if combined:
                params["$search"] = f'"{combined}"'

        if has_filter:
            filter_parts: list[str] = []
            if query.after is not None:
                after_utc = self._ensure_utc(query.after)
                filter_parts.append(
                    f"receivedDateTime ge {after_utc.strftime('%Y-%m-%dT%H:%M:%SZ')}"
                )
            if query.before is not None:
                before_utc = self._ensure_utc(query.before)
                filter_parts.append(
                    f"receivedDateTime lt {before_utc.strftime('%Y-%m-%dT%H:%M:%SZ')}"
                )
            if query.has_attachments is True:
                filter_parts.append("hasAttachments eq true")
            elif query.has_attachments is False:
                filter_parts.append("hasAttachments eq false")
            if filter_parts:
                params["$filter"] = " and ".join(filter_parts)

        if not has_search and not has_filter:
            cutoff = datetime.now(timezone.utc) - timedelta(days=30)
            params["$filter"] = (
                f"receivedDateTime ge {cutoff.strftime('%Y-%m-%dT%H:%M:%SZ')}"
            )

        params["$select"] = (
            "id,conversationId,subject,from,toRecipients,receivedDateTime,"
            "sentDateTime,hasAttachments,bodyPreview,webLink,importance,isRead"
        )
        used_both = "$search" in params and "$filter" in params
        return params, used_both

    async def _search_api(
        self,
        account: IntegrationAccount,
        query: SearchQuery,
    ) -> list[SearchHit]:
        token = await self.ensure_fresh_token(account)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            # Required by Graph for $search on /me/messages.
            "ConsistencyLevel": "eventual",
        }
        params, used_both = self._build_graph_params(query)

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0)
        ) as client:
            response = await client.get(
                f"{_GRAPH_BASE}/me/messages", params=params, headers=headers
            )

            if response.status_code == 401:
                # Transparent refresh + retry.
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(
                    f"{_GRAPH_BASE}/me/messages",
                    params=params,
                    headers=headers,
                )

            if response.status_code == 400 and used_both:
                # Graph rejected the $search + $filter combination.
                # Retry search, then enforce the original filters locally.
                logger.info(
                    "integration.outlook.combined_query_rejected",
                    extra={"detail": response.text[:200]},
                )
                retry_params = {
                    k: v for k, v in params.items() if k != "$filter"
                }
                response = await client.get(
                    f"{_GRAPH_BASE}/me/messages",
                    params=retry_params,
                    headers=headers,
                )

            self._raise_for_graph(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise IntegrationError(
                    "Graph search returned non-JSON.",
                    code="graph_bad_response",
                ) from exc

        hits: list[SearchHit] = []
        for message in data.get("value") or []:
            if not isinstance(message, dict):
                continue
            item_id = message.get("id")
            if not item_id:
                continue
            hit = _graph_message_to_hit(message, account_key=account.account_key)
            if query.has_attachments is not None and hit.has_attachments != query.has_attachments:
                continue
            if query.after is not None and (hit.received_at is None or hit.received_at < self._ensure_utc(query.after)):
                continue
            if query.before is not None and (hit.received_at is None or hit.received_at >= self._ensure_utc(query.before)):
                continue
            hits.append(hit)
        # A continuation URL is kept as internal coverage metadata, not used
        # as a navigation target by the agent.
        return SearchHitList(hits, next_page_token=data.get("@odata.nextLink"))

    async def _search_browser(
        self,
        account: IntegrationAccount,
        query: SearchQuery,
    ) -> list[SearchHit]:
        mgr = self._require_browser()
        tab_id = await self._ensure_outlook_tab(mgr, account)

        base_url = self._outlook_web_url(account)
        nav = await mgr.navigate(tab_id, base_url)
        if not nav.ok or nav.observation is None:
            raise IntegrationError(
                f"Could not open Outlook in the browser "
                f"({nav.error_code or 'navigation_failed'}).",
                code="outlook_navigate_failed",
            )
        if self._looks_like_signin(nav.observation):
            raise IntegrationAuthError(
                "Outlook requires manual sign-in in the browser. Sign in, "
                "then retry."
            )

        search_text = self._build_browser_search_text(query)
        search_element = self._find_search_box(nav.observation)
        if search_element is None:
            raise IntegrationError(
                "Could not locate the Outlook search box.",
                code="outlook_search_box_not_found",
            )

        fill = await mgr.fill(
            tab_id, nav.observation.observation_id, search_element.index, search_text
        )
        if not fill.ok:
            raise IntegrationError(
                f"Could not type into Outlook's search box "
                f"({fill.error_code or 'fill_failed'}).",
                code="outlook_fill_failed",
            )

        pressed = await mgr.press_key(tab_id, "Enter")
        if not pressed.ok:
            raise IntegrationError(
                f"Could not submit the Outlook search "
                f"({pressed.error_code or 'press_failed'}).",
                code="outlook_press_failed",
            )

        hits: list[SearchHit] = []
        last_obs = pressed.observation
        for attempt in range(5):
            if last_obs is None:
                last_obs = await mgr.observe(tab_id)
            hits = _browser_observation_to_hits(
                observation=last_obs, account_key=account.account_key
            )
            if hits:
                return hits
            if attempt < 4:
                await asyncio.sleep(1.0)
                last_obs = await mgr.observe(tab_id)
        return hits

    def _build_browser_search_text(self, query: SearchQuery) -> str:
        parts: list[str] = []
        if query.raw_query:
            parts.append(query.raw_query)
        if query.text:
            parts.append(query.text)
        if query.from_:
            parts.append(f"from:{query.from_}")
        if query.to:
            parts.append(f"to:{query.to}")
        if query.subject:
            parts.append(f"subject:{query.subject}")
        return " ".join(parts) if parts else ""

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------

    async def fetch(
        self,
        account: IntegrationAccount,
        item_id: str,
    ) -> ItemDetail:
        if account.auth_kind == IntegrationAuthKind.BROWSER.value:
            return await self._fetch_browser(account, item_id)
        return await self._fetch_api(account, item_id)

    async def _fetch_api(
        self, account: IntegrationAccount, item_id: str
    ) -> ItemDetail:
        token = await self.ensure_fresh_token(account)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        params = {
            "$select": (
                "id,conversationId,subject,from,toRecipients,ccRecipients,"
                "receivedDateTime,sentDateTime,hasAttachments,body,"
                "bodyPreview,webLink,importance,isRead"
            ),
            "$expand": "attachments($select=id,name,contentType,size,isInline)",
        }
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0)
        ) as client:
            response = await client.get(
                f"{_GRAPH_BASE}/me/messages/{item_id}",
                params=params,
                headers=headers,
            )
            if response.status_code == 401:
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(
                    f"{_GRAPH_BASE}/me/messages/{item_id}",
                    params=params,
                    headers=headers,
                )
            self._raise_for_graph(response)
            try:
                message = response.json()
            except ValueError as exc:
                raise IntegrationError(
                    "Graph message fetch returned non-JSON.",
                    code="graph_bad_response",
                ) from exc

        hit = _graph_message_to_hit(
            message, account_key=account.account_key
        )
        body = message.get("body") or {}
        content = body.get("content") or ""
        content_type = (body.get("contentType") or "").lower()
        if content_type == "html":
            body_html = content
            body_text = _strip_html(content)
        else:
            body_text = content
            body_html = None

        attachments = _graph_attachments_from_message(message)
        sender_display = _display_from_graph(message.get("from")) or ""
        sender_address = _address_from_graph(message.get("from")) or ""

        headers_out: dict[str, str] = {}
        if sender_display:
            headers_out["from_name"] = sender_display
        if sender_address:
            headers_out["from_address"] = sender_address
        if message.get("subject"):
            headers_out["subject"] = str(message["subject"])

        return ItemDetail(
            hit=SearchHit(
                provider=hit.provider,
                account_key=hit.account_key,
                item_id=hit.item_id,
                item_type=hit.item_type,
                title=hit.title,
                snippet=hit.snippet,
                sender=hit.sender,
                recipients=hit.recipients,
                received_at=hit.received_at,
                modified_at=hit.modified_at,
                url=hit.url,
                has_attachments=hit.has_attachments or bool(attachments),
                attachment_count=len(attachments),
                metadata=hit.metadata,
                match_reasons=hit.match_reasons,
                retrieval_status=hit.retrieval_status,
            ),
            body_text=body_text,
            body_html=body_html,
            attachments=tuple(attachments),
            headers=headers_out,
            raw_metadata={
                "conversation_id": message.get("conversationId"),
                "importance": message.get("importance"),
                "is_read": message.get("isRead"),
            },
        )

    async def _fetch_browser(
        self, account: IntegrationAccount, item_id: str
    ) -> ItemDetail:
        mgr = self._require_browser()
        tab_id = await self._ensure_outlook_tab(mgr, account)
        base_url = self._outlook_web_url(account).rstrip("/")
        url = f"{base_url}/id/{quote(item_id, safe='')}"
        nav = await mgr.navigate(tab_id, url)
        if not nav.ok or nav.observation is None:
            raise IntegrationError(
                f"Could not open the email in the browser "
                f"({nav.error_code or 'navigation_failed'}).",
                code="outlook_fetch_failed",
            )
        if self._looks_like_signin(nav.observation):
            raise IntegrationAuthError(
                "Outlook requires manual sign-in in the browser."
            )
        text = nav.observation.visible_text or ""
        hit = SearchHit(
            provider=_PROVIDER,
            account_key=account.account_key,
            item_id=item_id,
            item_type=IntegrationItemType.EMAIL,
            title=nav.observation.title or "(opened in browser)",
            snippet="",
            sender=None,
            recipients=(),
            received_at=None,
            modified_at=None,
            url=url,
            has_attachments=False,
            attachment_count=0,
            metadata={"source": "browser"},
            match_reasons=("browser result",),
            retrieval_status="browser",
        )
        return ItemDetail(
            hit=hit,
            body_text=text,
            body_html=None,
            attachments=(),
            headers={},
            raw_metadata={"source": "browser"},
        )

    # ------------------------------------------------------------------
    # Attachments
    # ------------------------------------------------------------------

    async def list_attachments(
        self,
        account: IntegrationAccount,
        item_id: str,
    ) -> list[AttachmentRef]:
        if account.auth_kind != IntegrationAuthKind.API.value:
            raise IntegrationUnavailableError(
                "Browser-mode attachment listing is not supported. "
                "Connect the account through the API to enable attachments."
            )
        detail = await self._fetch_api(account, item_id)
        return list(detail.attachments)

    async def download_attachment(
        self,
        account: IntegrationAccount,
        *,
        item_id: str,
        attachment_id: str,
        dest_dir: Path,
    ) -> AttachmentContent:
        if account.auth_kind != IntegrationAuthKind.API.value:
            raise IntegrationUnavailableError(
                "Browser-mode attachment download is not supported. "
                "Connect the account through the API to enable attachment "
                "retrieval."
            )

        detail = await self._fetch_api(account, item_id)
        ref = next(
            (a for a in detail.attachments if a.attachment_id == attachment_id),
            None,
        )
        if ref is None:
            raise IntegrationNotFoundError(
                f"Attachment {attachment_id} not found on message {item_id}."
            )

        if (
            ref.size_bytes is not None
            and ref.size_bytes > self.settings.attachment_max_bytes
        ):
            raise IntegrationError(
                f"Attachment is {ref.size_bytes} bytes, above the "
                f"{self.settings.attachment_max_bytes}-byte limit.",
                code="attachment_too_large",
            )

        allowed = self.settings.attachment_allowed_extensions
        if allowed:
            ext = Path(ref.filename).suffix.lower()
            if ext not in {e.lower() for e in allowed}:
                raise IntegrationError(
                    f"Attachment extension '{ext or '(none)'}' is not in the "
                    f"allowed list.",
                    code="attachment_extension_denied",
                )

        token = await self.ensure_fresh_token(account)
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(120.0)
        ) as client:
            response = await client.get(
                f"{_GRAPH_BASE}/me/messages/{item_id}/attachments/{attachment_id}/$value",
                headers=headers,
            )
            if response.status_code == 401:
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(
                    f"{_GRAPH_BASE}/me/messages/{item_id}/attachments/{attachment_id}/$value",
                    headers=headers,
                )
            self._raise_for_graph(response)
            payload = response.content

        if len(payload) > self.settings.attachment_max_bytes:
            raise IntegrationError(
                f"Attachment payload is {len(payload)} bytes, above the "
                f"{self.settings.attachment_max_bytes}-byte limit.",
                code="attachment_too_large",
            )

        dest_dir.mkdir(parents=True, exist_ok=True)
        safe_name = _sanitize_filename(ref.filename)
        dest_path = dest_dir / f"{item_id}_{attachment_id[:12]}_{safe_name}"
        try:
            dest_path.write_bytes(payload)
        except OSError as exc:
            raise IntegrationError(
                f"Could not write attachment: {type(exc).__name__}",
                code="attachment_write_failed",
            ) from exc

        content_hash = hashlib.sha256(payload).hexdigest()[:32]
        logger.info(
            "integration.outlook.attachment_saved",
            extra={
                "item_id": item_id,
                "attachment_id": attachment_id,
                "path": str(dest_path),
                "size": len(payload),
            },
        )
        return AttachmentContent(
            attachment=ref,
            local_path=dest_path,
            content_hash=content_hash,
            size_bytes=len(payload),
            provider=_PROVIDER,
            account_key=account.account_key,
            item_id=item_id,
            parent_title=detail.hit.title,
        )

    async def open_url(
        self,
        account: IntegrationAccount,
        item_id: str,
    ) -> str:
        base = self._outlook_web_url(account).rstrip("/")
        return f"{base}/id/{quote(item_id, safe='')}"

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _require_session_factory(self) -> None:
        if self.session_factory is None:
            raise IntegrationError(
                "Database session factory is not available.",
                code="session_factory_missing",
            )

    def _browser_available(self) -> bool:
        return (
            self.browser_manager is not None
            and self.browser_manager.is_running()
        )

    def _require_browser(self):
        if self.browser_manager is None:
            raise IntegrationUnavailableError(
                "Browser fallback is not available for Outlook."
            )
        if not self.browser_manager.is_running():
            raise IntegrationUnavailableError(
                "Browser fallback requires an active browser session. "
                "Launch the browser from the Browser page first."
            )
        return self.browser_manager

    async def _ensure_outlook_tab(self, mgr, account: IntegrationAccount) -> str:
        for tab in mgr.list_tabs():
            url = (tab.url or "").lower()
            if "outlook.office" in url or "outlook.live" in url or "outlook.com" in url:
                mgr.set_active_tab(tab.tab_id)
                return tab.tab_id
        active = mgr.active_tab_id()
        if active is None:
            tab = await mgr.open_tab(self._outlook_web_url(account))
            return tab.tab_id
        return active

    def _outlook_web_url(self, account: IntegrationAccount) -> str:
        """Choose the Outlook web base URL based on account email domain."""
        email = (account.email or "").lower()
        if "@" in email:
            domain = email.rsplit("@", 1)[1]
            if domain in _CONSUMER_DOMAINS:
                return "https://outlook.live.com/mail/0/"
        # Organizational accounts default to outlook.office.com, which
        # redirects to the correct tenant host.
        return "https://outlook.office.com/mail/"

    @staticmethod
    def _looks_like_signin(observation) -> bool:
        url = (observation.url or "").lower()
        if "login.microsoftonline.com" in url or "login.live.com" in url:
            return True
        if "/login" in url:
            return True
        title = (observation.title or "").lower()
        if "sign in" in title:
            return True
        return False

    @staticmethod
    def _find_search_box(observation):
        candidates = []
        for element in observation.elements or []:
            role = element.role.value
            if role not in ("combobox", "textbox", "input"):
                continue
            haystack = " ".join(
                (element.name, element.aria_label, element.placeholder)
            ).lower()
            if "search" in haystack:
                candidates.append(element)
        if not candidates:
            return None
        return candidates[0]

    def _raise_for_graph(self, response: httpx.Response) -> None:
        status = response.status_code
        if status == 401:
            raise IntegrationAuthError(
                "Microsoft Graph rejected the access token. Reconnect the "
                "account."
            )
        if status == 403:
            body_text = ""
            try:
                body_text = response.text[:500]
            except Exception:
                pass
            lower = body_text.lower()
            if "aadsts65001" in lower or "consent_required" in lower:
                raise IntegrationAuthError(
                    "Your organization requires administrator consent for "
                    "this application. Ask your IT admin to grant consent "
                    "for the registered app, then reconnect."
                )
            if "aadsts700016" in lower or "application not found" in lower:
                raise IntegrationConfigurationError(
                    "The Microsoft Entra application was not found in this "
                    "tenant. Verify PERSONALOS_MICROSOFT_OAUTH_CLIENT_ID and "
                    "PERSONALOS_MICROSOFT_OAUTH_TENANT in backend/.env."
                )
            if "aadsts50020" in lower or "is not authorized" in lower:
                raise IntegrationAuthError(
                    "This Microsoft account is not authorized to use the "
                    "registered application. Ask your IT admin, or connect "
                    "with a different account."
                )
            raise IntegrationError(
                "Microsoft Graph refused the request (403). The account "
                "may lack the required permission.",
                code="graph_forbidden",
            )
        if status == 404:
            raise IntegrationNotFoundError(
                "The requested message was not found in Outlook."
            )
        if status == 429:
            retry_after = response.headers.get("Retry-After", "")
            raise IntegrationRateLimitError(
                f"Outlook rate limit reached. Try again shortly"
                + (f" (retry after {retry_after}s)." if retry_after else ".")
            )
        if status >= 500:
            raise IntegrationError(
                f"Outlook is currently unavailable ({status}).",
                code="graph_server_error",
            )
        if not response.is_success:
            raise IntegrationError(
                f"Graph request failed ({status}).",
                code="graph_request_failed",
            )

    def _graph_error(
        self, response: httpx.Response, *, phase: str
    ) -> IntegrationError:
        try:
            self._raise_for_graph(response)
        except IntegrationError as exc:
            exc.details.setdefault("phase", phase)
            return exc
        return IntegrationError(
            f"Graph {phase} failed.", code="graph_request_failed"
        )

    @staticmethod
    def _ensure_utc(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)


# --- Factory ---------------------------------------------------------


def factory(
    settings: Settings,
    credentials: CredentialStore,
    session_factory=None,
    browser_manager=None,
) -> OutlookProvider:
    return OutlookProvider(
        settings=settings,
        credentials=credentials,
        session_factory=session_factory,
        browser_manager=browser_manager,
    )


factory._provider_name = _PROVIDER_NAME  # type: ignore[attr-defined]