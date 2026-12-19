"""Gmail integration provider.

Authorized Gmail access via the official Gmail API. OAuth uses Google's
v2 authorization + token endpoints with PKCE S256 and offline access
(``access_type=offline`` + ``prompt=consent`` so we always receive a
refresh token on connect).

Scopes requested:

- ``openid``, ``email``, ``profile`` — account identity.
- ``https://www.googleapis.com/auth/gmail.readonly`` — read-only mail.

Browser fallback (used when the account is not connected via API or
when the API call fails with ``IntegrationAuthError``) requires an
active :class:`BrowserSessionManager` session. It navigates to Gmail,
fills the search box, presses Enter, and extracts email-like links
from the resulting observation. No fixed HTML parsing — the observer's
generic element list is the only source.

Limitations of browser-mode fetch/attachments (documented in
``retrieval_status``):

- ``fetch`` in browser mode returns ``visible_text`` from the opened
  email, not a structured body.
- ``download_attachment`` in browser mode raises
  ``IntegrationUnavailableError``. Use API mode for attachments.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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

_PROVIDER = ProviderEnum.GMAIL
_PROVIDER_NAME = _PROVIDER.value

_AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
_USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
_GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1"
_GMAIL_WEB = "https://mail.google.com/mail/u/0"

_SCOPES = (
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/gmail.readonly",
)


# --- Filename sanitization ------------------------------------------

_BAD_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1F]')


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


# --- Body / attachment extraction ----------------------------------

def _decode_gmail_body_data(data: str) -> str:
    """Decode a Gmail API base64url-encoded body part."""
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except Exception:
        return ""
    return raw.decode("utf-8", errors="replace")


def _walk_parts(payload: dict) -> list[dict]:
    parts: list[dict] = []

    def visit(part: dict) -> None:
        parts.append(part)
        for sub in part.get("parts") or []:
            visit(sub)

    visit(payload)
    return parts


def _extract_body(payload: dict) -> tuple[str, str]:
    """Return ``(plain_text, html_text)`` extracted from a Gmail payload."""
    plain_parts: list[str] = []
    html_parts: list[str] = []
    for part in _walk_parts(payload):
        mime = (part.get("mimeType") or "").lower()
        data = ((part.get("body") or {}).get("data")) or ""
        if not data:
            continue
        text = _decode_gmail_body_data(data)
        if not text:
            continue
        if mime == "text/plain":
            plain_parts.append(text)
        elif mime == "text/html":
            html_parts.append(text)
    return "\n\n".join(plain_parts).strip(), "\n\n".join(html_parts).strip()


def _strip_html(html: str) -> str:
    """Best-effort HTML → text without external dependencies."""
    if not html:
        return ""
    # Remove script/style bodies first.
    html = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    # Drop all remaining tags.
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    # Unescape the common entities.
    entities = {
        "&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">",
        "&quot;": '"', "&#39;": "'", "&apos;": "'",
    }
    for key, value in entities.items():
        text = text.replace(key, value)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _collect_attachments(
    payload: dict, *, item_id: str
) -> list[AttachmentRef]:
    refs: list[AttachmentRef] = []
    seen: set[str] = set()
    for part in _walk_parts(payload):
        body = part.get("body") or {}
        attachment_id = body.get("attachmentId")
        filename = part.get("filename") or ""
        if not attachment_id or not filename:
            continue
        if attachment_id in seen:
            continue
        seen.add(attachment_id)
        headers = part.get("headers") or []
        is_inline = False
        for header in headers:
            if not isinstance(header, dict):
                continue
            if header.get("name", "").lower() == "content-disposition":
                if "inline" in str(header.get("value", "")).lower():
                    is_inline = True
                break
        refs.append(
            AttachmentRef(
                item_id=item_id,
                attachment_id=attachment_id,
                filename=filename,
                mime_type=part.get("mimeType"),
                size_bytes=body.get("size"),
                is_inline=is_inline,
            )
        )
    return refs


# --- Message → search hit conversion --------------------------------

def _header_map(payload: dict) -> dict[str, str]:
    headers: dict[str, str] = {}
    for header in (payload.get("headers") or []):
        if not isinstance(header, dict):
            continue
        name = header.get("name")
        value = header.get("value")
        if isinstance(name, str) and isinstance(value, str):
            headers[name.lower()] = value
    return headers


def _parse_rfc822_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        from email.utils import parsedate_to_datetime

        return parsedate_to_datetime(raw)
    except Exception:
        return None


def _message_to_hit(
    message: dict,
    *,
    account_key: str,
    item_id: str,
) -> SearchHit:
    payload = message.get("payload") or {}
    headers = _header_map(payload)
    subject = headers.get("subject") or "(no subject)"
    sender = headers.get("from") or ""
    to_header = headers.get("to") or ""
    recipients = tuple(s.strip() for s in to_header.split(",") if s.strip())
    date_header = headers.get("date")
    received_at = _parse_rfc822_date(date_header)

    snippet = (message.get("snippet") or "").strip()
    attachments = _collect_attachments(payload, item_id=item_id)
    has_attachments = bool(attachments)

    return SearchHit(
        provider=_PROVIDER,
        account_key=account_key,
        item_id=item_id,
        item_type=IntegrationItemType.EMAIL,
        title=subject,
        snippet=snippet,
        sender=sender or None,
        recipients=recipients,
        received_at=received_at,
        modified_at=None,
        url=f"{_GMAIL_WEB}/#all/{item_id}",
        has_attachments=has_attachments,
        attachment_count=len(attachments),
        metadata={
            "thread_id": message.get("threadId"),
            "labels": message.get("labelIds") or [],
            "size_estimate": message.get("sizeEstimate"),
        },
        match_reasons=(),
        retrieval_status="api",
    )


# --- Browser hit extraction ----------------------------------------

_MESSAGE_ID_FROM_URL = re.compile(r"#(?:[^/]+/)*([A-Za-z0-9_-]{8,})(?:$|[?#])")


def _message_id_from_href(href: str | None) -> str | None:
    if not href:
        return None
    match = _MESSAGE_ID_FROM_URL.search(href)
    return match.group(1) if match else None


def _browser_observation_to_hits(
    *,
    observation: Any,
    account_key: str,
) -> list[SearchHit]:
    """Extract email-like links from a page observation.

    Gmail's search results are anchor elements pointing at
    ``#inbox/<id>``, ``#all/<id>``, ``#search/<id>``, etc. We use their
    accessible names as titles.
    """
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for element in observation.elements or []:
        if element.role.value != "link":
            continue
        item_id = _message_id_from_href(element.href)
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

class GmailProvider(IntegrationProvider):
    provider = _PROVIDER
    display_name = "Gmail"
    category = "email"
    capabilities = (
        IntegrationCapability.EMAIL_SEARCH,
        IntegrationCapability.EMAIL_READ,
        IntegrationCapability.EMAIL_ATTACHMENTS,
        IntegrationCapability.EMAIL_OPEN,
    )
    default_scopes = _SCOPES

    def __init__(
        self,
        *,
        settings: Settings,
        credentials: CredentialStore,
        session_factory=None,
        browser_manager=None,
    ) -> None:
        super().__init__(
            settings=settings,
            credentials=credentials,
            session_factory=session_factory,
            browser_manager=browser_manager,
        )
        # The OAuth helper is constructed lazily in _oauth() so that a
        # missing client_id does not break provider import.

    # ------------------------------------------------------------------
    # Config / availability
    # ------------------------------------------------------------------

    async def is_configured(self) -> tuple[bool, str | None]:
        if not self.settings.google_oauth_configured():
            return (
                False,
                "Google OAuth client is not configured. Register a "
                "Desktop OAuth client at console.cloud.google.com and set "
                "PERSONALOS_GOOGLE_OAUTH_CLIENT_ID and "
                "PERSONALOS_GOOGLE_OAUTH_CLIENT_SECRET in backend/.env.",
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
                "Click Connect and sign in to the Google account you want "
                "PersonalOS to search. Access is read-only by default."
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
        if not self.settings.google_oauth_configured():
            raise IntegrationConfigurationError(
                "Google OAuth client is not configured. See the Integrations "
                "page for instructions."
            )
        return OAuthHelper(
            client_id=self.settings.google_oauth_client_id or "",
            client_secret=self.settings.google_oauth_client_secret,
            authorization_endpoint=_AUTHORIZATION_ENDPOINT,
            token_endpoint=_TOKEN_ENDPOINT,
            redirect_uri=self.settings.oauth_callback_url(_PROVIDER_NAME),
            scopes=_SCOPES,
            extra_auth_params={
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "true",
            },
        )

    async def connect_start(self) -> dict:
        self._require_session_factory()
        oauth = self._oauth()
        verifier = OAuthHelper.generate_verifier()
        challenge = OAuthHelper.compute_challenge(verifier)
        import secrets

        state = secrets.token_urlsafe(32)
        async with self.session_factory() as session:
            repo = OAuthStateRepository(session)
            await repo.create(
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
            state_repo = OAuthStateRepository(session)
            row = await state_repo.consume(provider=_PROVIDER_NAME, state=state)
            if row is None:
                raise IntegrationAuthError(
                    "The OAuth state is invalid or has expired. Try again."
                )
            redirect_uri = row.redirect_uri
            verifier = row.code_verifier
            await session.commit()

        tokens = await oauth.exchange_code(
            code=code, code_verifier=verifier, redirect_uri=redirect_uri
        )
        if not (set(tokens.scopes) & {"https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.modify", "https://mail.google.com/"}):
            raise IntegrationAuthError(
                "Mail-reading permission was not granted. Reconnect and grant Gmail readonly access. "
                "Check the registered application's allowed scopes."
            )

        info = await self._fetch_userinfo(tokens.access_token)
        account_key = info.get("sub") or info.get("email")
        if not account_key:
            raise IntegrationError(
                "The Google account did not return a stable identifier.",
                code="account_identity_missing",
            )

        self.credentials.save_tokens(
            provider=_PROVIDER_NAME, account_key=account_key, tokens=tokens
        )

        async with self.session_factory() as session:
            repo = IntegrationAccountRepository(session)
            account = await repo.upsert(
                provider=_PROVIDER_NAME,
                account_key=account_key,
                display_name=info.get("name"),
                email=info.get("email"),
                avatar_url=info.get("picture"),
                auth_kind=IntegrationAuthKind.API.value,
                scopes=list(tokens.scopes),
                keyring_service=self.credentials.service_name(_PROVIDER_NAME),
                keyring_username=self.credentials.username(account_key),
                token_expires_at=tokens.expires_at,
                extra={"sub": info.get("sub")},
            )
            await session.commit()
        logger.info(
            "integration.gmail.connected",
            extra={"account_key": account_key},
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

    async def _fetch_userinfo(self, access_token: str) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {access_token}"}
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0)
        ) as client:
            try:
                response = await client.get(_USERINFO_ENDPOINT, headers=headers)
            except httpx.HTTPError as exc:
                raise IntegrationError(
                    f"Userinfo endpoint unreachable: {type(exc).__name__}",
                    code="userinfo_unreachable",
                ) from exc
        if response.status_code == 401:
            raise IntegrationAuthError(
                "Google rejected the access token. Reconnect the account."
            )
        if not response.is_success:
            raise IntegrationError(
                f"Userinfo request failed ({response.status_code}).",
                code="userinfo_failed",
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise IntegrationError(
                "Userinfo returned non-JSON.", code="userinfo_bad_response"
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

    def _build_gmail_query(self, query: SearchQuery) -> str:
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
        if query.has_attachments is True:
            parts.append("has:attachment")
        elif query.has_attachments is False:
            parts.append("-has:attachment")
        if query.after:
            parts.append(f"after:{query.after.strftime('%Y/%m/%d')}")
        if query.before:
            parts.append(f"before:{query.before.strftime('%Y/%m/%d')}")
        return " ".join(parts) if parts else "in:anywhere"

    async def _search_api(
        self,
        account: IntegrationAccount,
        query: SearchQuery,
    ) -> list[SearchHit]:
        token = await self.ensure_fresh_token(account)
        gmail_q = self._build_gmail_query(query)
        limit = min(
            max(1, query.limit), self.settings.email_max_limit
        )
        params: dict[str, Any] = {"q": gmail_q, "maxResults": limit}
        if query.page_token:
            params["pageToken"] = query.page_token
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0)
        ) as client:
            response = await client.get(
                f"{_GMAIL_BASE}/users/me/messages",
                params=params,
                headers=headers,
            )
            if response.status_code == 401:
                # One transparent refresh + retry.
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(
                    f"{_GMAIL_BASE}/users/me/messages",
                    params=params,
                    headers=headers,
                )
            self._raise_for_gmail_error(response)

            try:
                data = response.json()
            except ValueError as exc:
                raise IntegrationError(
                    "Gmail search returned non-JSON.",
                    code="gmail_bad_response",
                ) from exc

            message_refs = data.get("messages") or []
            message_ids = [
                ref.get("id") for ref in message_refs if isinstance(ref, dict)
            ]
            message_ids = [mid for mid in message_ids if isinstance(mid, str)]
            hits: list[SearchHit] = []
            for mid in message_ids:
                try:
                    meta = await self._fetch_message_metadata(
                        client, headers, mid
                    )
                except IntegrationError:
                    raise
                if meta is None:
                    raise IntegrationError("Gmail did not return message metadata. Retry the search.", code="gmail_metadata_missing")
                hit = _message_to_hit(meta, account_key=account.account_key, item_id=mid)
                if query.has_attachments is True:
                    from dataclasses import replace
                    hit = replace(hit, has_attachments=True)
                hits.append(hit)
        return SearchHitList(hits, next_page_token=data.get("nextPageToken"))

    async def _fetch_message_metadata(
        self,
        client: httpx.AsyncClient,
        headers: dict[str, str],
        message_id: str,
    ) -> dict[str, Any] | None:
        params = {
            "format": "metadata",
            "metadataHeaders": ["From", "To", "Cc", "Subject", "Date"],
        }
        response = await client.get(
            f"{_GMAIL_BASE}/users/me/messages/{message_id}",
            params=params,
            headers=headers,
        )
        self._raise_for_gmail_error(response)
        try:
            return response.json()
        except ValueError:
            return None

    async def _search_browser(
        self,
        account: IntegrationAccount,
        query: SearchQuery,
    ) -> list[SearchHit]:
        mgr = self._require_browser()
        tab_id = await self._ensure_gmail_tab(mgr)
        gmail_q = self._build_gmail_query(query)

        # Navigate (or re-navigate) to Gmail.
        nav = await mgr.navigate(tab_id, "https://mail.google.com/")
        if not nav.ok or nav.observation is None:
            raise IntegrationError(
                f"Could not open Gmail in the browser "
                f"({nav.error_code or 'navigation_failed'}).",
                code="gmail_navigate_failed",
            )
        observation = nav.observation
        if self._looks_like_signin(observation):
            raise IntegrationAuthError(
                "Gmail requires manual sign-in in the browser. Sign in, "
                "then retry."
            )

        search_element = self._find_search_box(observation)
        if search_element is None:
            raise IntegrationError(
                "Could not locate the Gmail search box.",
                code="gmail_search_box_not_found",
            )

        fill = await mgr.fill(
            tab_id, observation.observation_id, search_element.index, gmail_q
        )
        if not fill.ok:
            raise IntegrationError(
                f"Could not type into Gmail's search box "
                f"({fill.error_code or 'fill_failed'}).",
                code="gmail_fill_failed",
            )

        pressed = await mgr.press_key(tab_id, "Enter")
        if not pressed.ok:
            raise IntegrationError(
                f"Could not submit the Gmail search "
                f"({pressed.error_code or 'press_failed'}).",
                code="gmail_press_failed",
            )

        # Bounded observation loop: results may render asynchronously.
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
                import asyncio as _asyncio

                await _asyncio.sleep(1.0)
                last_obs = await mgr.observe(tab_id)
        return hits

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
        params = {"format": "full"}
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0)
        ) as client:
            response = await client.get(
                f"{_GMAIL_BASE}/users/me/messages/{item_id}",
                params=params,
                headers=headers,
            )
            if response.status_code == 401:
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(
                    f"{_GMAIL_BASE}/users/me/messages/{item_id}",
                    params=params,
                    headers=headers,
                )
            self._raise_for_gmail_error(response)
            try:
                message = response.json()
            except ValueError as exc:
                raise IntegrationError(
                    "Gmail message fetch returned non-JSON.",
                    code="gmail_bad_response",
                ) from exc

        hit = _message_to_hit(
            message, account_key=account.account_key, item_id=item_id
        )
        plain, html = _extract_body(message.get("payload") or {})
        if not plain and html:
            plain = _strip_html(html)
        attachments = _collect_attachments(
            message.get("payload") or {}, item_id=item_id
        )
        headers_map = _header_map(message.get("payload") or {})
        return ItemDetail(
            hit=hit,
            body_text=plain,
            body_html=html,
            attachments=tuple(attachments),
            headers=headers_map,
            raw_metadata={
                "thread_id": message.get("threadId"),
                "label_ids": message.get("labelIds") or [],
            },
        )

    async def _fetch_browser(
        self, account: IntegrationAccount, item_id: str
    ) -> ItemDetail:
        mgr = self._require_browser()
        tab_id = await self._ensure_gmail_tab(mgr)
        url = f"{_GMAIL_WEB}/#all/{item_id}"
        nav = await mgr.navigate(tab_id, url)
        if not nav.ok or nav.observation is None:
            raise IntegrationError(
                f"Could not open the email in the browser "
                f"({nav.error_code or 'navigation_failed'}).",
                code="gmail_fetch_failed",
            )
        if self._looks_like_signin(nav.observation):
            raise IntegrationAuthError(
                "Gmail requires manual sign-in in the browser."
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
        detail = await self.fetch(account, item_id)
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
                "Browser-mode attachment downloads are not supported in "
                "this phase. Connect the account through the API to enable "
                "attachment retrieval."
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
            allowed_lower = {e.lower() for e in allowed}
            if ext not in allowed_lower:
                raise IntegrationError(
                    f"Attachment extension '{ext or '(none)'}' is not in the "
                    f"allowed list.",
                    code="attachment_extension_denied",
                )

        token = await self.ensure_fresh_token(account)
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(60.0)
        ) as client:
            response = await client.get(
                f"{_GMAIL_BASE}/users/me/messages/{item_id}/attachments/{attachment_id}",
                headers=headers,
            )
            if response.status_code == 401:
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(
                    f"{_GMAIL_BASE}/users/me/messages/{item_id}/attachments/{attachment_id}",
                    headers=headers,
                )
            self._raise_for_gmail_error(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise IntegrationError(
                    "Gmail attachment response was non-JSON.",
                    code="gmail_bad_response",
                ) from exc

        encoded = data.get("data")
        if not isinstance(encoded, str) or not encoded:
            raise IntegrationError(
                "Gmail attachment response is missing 'data'.",
                code="gmail_bad_response",
            )
        padded = encoded + "=" * (-len(encoded) % 4)
        try:
            payload = base64.urlsafe_b64decode(padded.encode("ascii"))
        except Exception as exc:
            raise IntegrationError(
                f"Could not decode attachment: {type(exc).__name__}",
                code="attachment_decode_failed",
            ) from exc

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
            "integration.gmail.attachment_saved",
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
        return f"{_GMAIL_WEB}/#all/{item_id}"

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _require_session_factory(self) -> None:
        if self.session_factory is None:
            raise IntegrationError(
                "Database session factory is not available for this "
                "provider instance.",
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
                "Browser fallback is not available for Gmail."
            )
        if not self.browser_manager.is_running():
            raise IntegrationUnavailableError(
                "Browser fallback requires an active browser session. "
                "Launch the browser from the Browser page first."
            )
        return self.browser_manager

    async def _ensure_gmail_tab(self, mgr) -> str:
        # Prefer an existing tab already on Gmail, else use active tab
        # (which the manager will navigate to mail.google.com).
        for tab in mgr.list_tabs():
            if "mail.google.com" in (tab.url or ""):
                mgr.set_active_tab(tab.tab_id)
                return tab.tab_id
        active = mgr.active_tab_id()
        if active is None:
            tab = await mgr.open_tab("https://mail.google.com/")
            return tab.tab_id
        return active

    @staticmethod
    def _looks_like_signin(observation) -> bool:
        url = (observation.url or "").lower()
        if "accounts.google.com" in url or "/signin" in url:
            return True
        title = (observation.title or "").lower()
        if "sign in" in title:
            return True
        return False

    @staticmethod
    def _find_search_box(observation):
        # Gmail search box: role "combobox" or "textbox" with aria-label
        # or placeholder containing "search".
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
        # Prefer the first one — Gmail only has one search box.
        return candidates[0]

    def _raise_for_gmail_error(self, response: httpx.Response) -> None:
        status = response.status_code
        if status == 401:
            raise IntegrationAuthError(
                "Gmail rejected the access token. Reconnect the account."
            )
        if status == 429:
            raise IntegrationRateLimitError(
                "Gmail rate limit reached. Try again shortly."
            )
        if status == 403:
            body_text = ""
            try:
                body_text = response.text.lower()
            except Exception:
                pass
            if "ratelimitexceeded" in body_text or "userratelimitexceeded" in body_text:
                raise IntegrationRateLimitError(
                    "Gmail per-user rate limit reached. Try again later."
                )
            raise IntegrationError(
                "Gmail refused the request (403). Verify the OAuth scopes "
                "granted to this account.",
                code="gmail_forbidden",
            )
        if status == 404:
            raise IntegrationNotFoundError(
                "Gmail message not found."
            )
        if status >= 500:
            raise IntegrationError(
                f"Gmail is currently unavailable ({status}).",
                code="gmail_server_error",
            )
        if not response.is_success:
            raise IntegrationError(
                f"Gmail request failed ({status}).",
                code="gmail_request_failed",
            )


# --- Factory ---------------------------------------------------------

def factory(
    settings: Settings,
    credentials: CredentialStore,
    session_factory=None,
    browser_manager=None,
) -> GmailProvider:
    return GmailProvider(
        settings=settings,
        credentials=credentials,
        session_factory=session_factory,
        browser_manager=browser_manager,
    )


factory._provider_name = _PROVIDER_NAME  # type: ignore[attr-defined]