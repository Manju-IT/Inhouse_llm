"""Outlook Calendar provider (Microsoft Graph).

Authorized read-only access to Outlook/Exchange calendar events through
Microsoft Graph. Shares the OAuth tenant configuration with the Outlook
mail provider (``PERSONALOS_MICROSOFT_OAUTH_TENANT``) but requests only
``Calendars.Read`` in addition to identity scopes.

Endpoints used:

- ``GET /me/events?$search=...`` — text search (Graph requires
  ``ConsistencyLevel: eventual`` for ``$search`` on events).
- ``GET /me/calendarView?startDateTime=..&endDateTime=..`` — date-range
  listing on the primary calendar.
- ``GET /me/calendars/{id}/calendarView`` — date-range on a specific
  calendar.
- ``GET /me/events/{id}`` — full event detail.

Composite item ids ``calendar_id:event_id`` address events on non-primary
calendars without an extra parameter. ``calendar_id="primary"`` maps to
``/me/events`` and ``/me/calendarView``.

This provider is API-only. Browser mode is not available for Outlook
Calendar because Outlook Web's event DOM has no stable structure across
tenants and versions.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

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


_PROVIDER = ProviderEnum.OUTLOOK_CALENDAR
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
    "Calendars.Read",
)

_SELECT_EVENT = (
    "id,subject,bodyPreview,body,start,end,location,organizer,attendees,"
    "webLink,isAllDay,isCancelled,showAs,recurrence,seriesMasterId,type,"
    "lastModifiedDateTime,originalStartTimeZone,hasAttachments,onlineMeeting"
)

_TAG_RE = re.compile(r"(?s)<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style)[^>]*>.*?</\1>")


# --- Helpers ---------------------------------------------------------


def _strip_html(html: str) -> str:
    if not html:
        return ""
    cleaned = _SCRIPT_STYLE_RE.sub(" ", html)
    text = _TAG_RE.sub(" ", cleaned)
    entities = {
        "&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">",
        "&quot;": '"', "&#39;": "'", "&apos;": "'",
    }
    for key, value in entities.items():
        text = text.replace(key, value)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _format_rfc3339(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_graph_datetime(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        cleaned = raw.rstrip("Z")
        dt = datetime.fromisoformat(cleaned)
    except (TypeError, ValueError):
        try:
            dt = datetime.strptime(raw, "%Y-%m-%d")
        except (TypeError, ValueError):
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _split_calendar_item(item_id: str) -> tuple[str, str]:
    if ":" in item_id:
        calendar_id, event_id = item_id.split(":", 1)
        return (calendar_id or "primary", event_id)
    return ("primary", item_id)


def _event_start_dt(event: dict) -> datetime | None:
    start = event.get("start") or {}
    raw = start.get("dateTime") or start.get("date")
    return _parse_graph_datetime(raw)


def _event_to_hit(
    calendar_id: str, event: dict, *, account_key: str
) -> SearchHit:
    item_id = str(event.get("id") or "")
    composite_id = f"{calendar_id}:{item_id}"
    start = event.get("start") or {}
    end = event.get("end") or {}
    start_raw = start.get("dateTime") or start.get("date")
    end_raw = end.get("dateTime") or end.get("date")
    start_dt = _parse_graph_datetime(start_raw)
    all_day = bool(event.get("isAllDay"))

    organizer_email = (
        ((event.get("organizer") or {}).get("emailAddress") or {}).get("address")
    ) or None
    attendees_raw = (event.get("attendees") or [])[:20]
    attendee_emails = [
        str((a.get("emailAddress") or {}).get("address"))
        for a in attendees_raw
        if isinstance(a, dict) and (a.get("emailAddress") or {}).get("address")
    ]

    body_preview = str(event.get("bodyPreview") or "").strip()
    location = ((event.get("location") or {}).get("displayName")) or None

    recurrence = event.get("recurrence") or {}
    recurrence_pattern = recurrence.get("pattern") if isinstance(recurrence, dict) else None
    recurrence_range = recurrence.get("range") if isinstance(recurrence, dict) else None

    metadata: dict[str, Any] = {
        "calendar_id": calendar_id,
        "start_iso": start_raw,
        "end_iso": end_raw,
        "start_tz": start.get("timeZone"),
        "end_tz": end.get("timeZone"),
        "all_day": all_day,
        "is_cancelled": bool(event.get("isCancelled")),
        "show_as": event.get("showAs"),
        "location": location,
        "organizer": organizer_email,
        "attendees": attendee_emails,
        "series_master_id": event.get("seriesMasterId"),
        "event_type": event.get("type"),
        "original_start_time_zone": event.get("originalStartTimeZone"),
        "recurrence_pattern": recurrence_pattern,
        "recurrence_range": recurrence_range,
        "has_attachments": bool(event.get("hasAttachments")),
    }

    return SearchHit(
        provider=_PROVIDER,
        account_key=account_key,
        item_id=composite_id,
        item_type=IntegrationItemType.EVENT,
        title=str(event.get("subject") or "(no subject)"),
        snippet=body_preview[:200],
        sender=organizer_email,
        recipients=tuple(attendee_emails),
        received_at=start_dt,
        modified_at=_parse_graph_datetime(event.get("lastModifiedDateTime")),
        url=event.get("webLink") or None,
        has_attachments=bool(event.get("hasAttachments")),
        attachment_count=0,
        metadata=metadata,
        match_reasons=tuple(),
        retrieval_status="api",
    )


# --- Provider --------------------------------------------------------


class OutlookCalendarProvider(IntegrationProvider):
    provider = _PROVIDER
    display_name = "Outlook Calendar"
    category = "calendar"
    capabilities = (
        IntegrationCapability.CALENDAR_READ,
        IntegrationCapability.CALENDAR_DETAILS,
    )
    default_scopes = _SCOPES

    # ------------------------------------------------------------------
    # Config
    # ------------------------------------------------------------------

    async def is_configured(self) -> tuple[bool, str | None]:
        if not self.settings.microsoft_oauth_configured():
            return (
                False,
                "Microsoft Entra application is not configured. Register an "
                "app at https://entra.microsoft.com/ with platform 'Mobile "
                "and desktop applications' and add the redirect URI shown on "
                "the Integrations page, then set "
                "PERSONALOS_MICROSOFT_OAUTH_CLIENT_ID in backend/.env.",
            )
        if self.session_factory is None:
            return False, "Database session factory is not available."
        return True, None

    def supported_auth_kinds(self) -> tuple[IntegrationAuthKind, ...]:
        return (IntegrationAuthKind.API,)

    async def connection_instructions(self) -> ConnectionInstructions:
        configured, reason = await self.is_configured()
        return ConnectionInstructions(
            provider=_PROVIDER,
            category=self.category,
            requires_configuration=not configured,
            configuration_hint=reason,
            requires_authorization=True,
            authorization_hint=(
                "Click Connect and sign in with the Microsoft account whose "
                "calendar you want PersonalOS to read. Access is read-only. "
                "If your organization requires admin approval, ask your IT "
                "admin to consent for the registered application."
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
            extra_auth_params={"prompt": "select_account"},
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
            row = await OAuthStateRepository(session).consume(
                provider=_PROVIDER_NAME, state=state
            )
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
        info = await self._fetch_me(tokens.access_token)
        account_key = (
            info.get("id")
            or info.get("userPrincipalName")
            or info.get("mail")
        )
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
            "integration.outlook_calendar.connected",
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
    ) -> SearchHitList:
        if account.auth_kind != IntegrationAuthKind.API.value:
            raise IntegrationUnavailableError(
                "Browser mode is not supported for Outlook Calendar."
            )
        calendar_id = (query.calendar_id or "primary").strip() or "primary"
        limit = min(max(1, query.limit), 200)

        now = datetime.now(timezone.utc)
        if query.time_min is not None:
            time_min = query.time_min
        elif query.text:
            time_min = now - timedelta(days=30)
        else:
            time_min = now
        if query.time_max is not None:
            time_max = query.time_max
        else:
            time_max = now + timedelta(days=30)
        if time_max < time_min:
            time_min, time_max = time_max, time_min

        token = await self.ensure_fresh_token(account)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Prefer": 'outlook.timezone="UTC"',
        }

        if query.text:
            headers["ConsistencyLevel"] = "eventual"
            safe_text = query.text.replace('"', '\\"')
            params: dict[str, str] = {
                "$search": f'"{safe_text}"',
                "$top": str(limit),
                "$select": _SELECT_EVENT,
            }
            if query.page_token:
                params["$skiptoken"] = query.page_token
            url = self._calendar_events_url(calendar_id)
            data = await self._http_get_json(url, params=params, headers=headers)
            events = [
                e for e in (data.get("value") or []) if isinstance(e, dict)
            ]
            events = [
                e for e in events if self._event_in_range(e, time_min, time_max)
            ]
            next_token = data.get("@odata.nextLink") or None
        else:
            params = {
                "startDateTime": _format_rfc3339(time_min),
                "endDateTime": _format_rfc3339(time_max),
                "$top": str(limit),
                "$select": _SELECT_EVENT,
                "$orderby": "start/dateTime",
            }
            if query.page_token:
                params["$skiptoken"] = query.page_token
            url = self._calendar_view_url(calendar_id)
            data = await self._http_get_json(url, params=params, headers=headers)
            events = [
                e for e in (data.get("value") or []) if isinstance(e, dict)
            ]
            next_token = data.get("@odata.nextLink") or None

        hits = [
            _event_to_hit(calendar_id, e, account_key=account.account_key)
            for e in events
        ]
        return SearchHitList(hits, next_page_token=next_token)

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------

    async def fetch(
        self,
        account: IntegrationAccount,
        item_id: str,
    ) -> ItemDetail:
        if account.auth_kind != IntegrationAuthKind.API.value:
            raise IntegrationUnavailableError(
                "Browser mode is not supported for Outlook Calendar."
            )
        calendar_id, event_id = _split_calendar_item(item_id)
        if not event_id:
            raise IntegrationNotFoundError(
                "Calendar event id is empty.", code="event_id_missing"
            )
        token = await self.ensure_fresh_token(account)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Prefer": 'outlook.timezone="UTC"',
        }
        encoded_ev = quote(event_id, safe="")
        if calendar_id == "primary":
            url = f"{_GRAPH_BASE}/me/events/{encoded_ev}"
        else:
            encoded_cal = quote(calendar_id, safe="")
            url = f"{_GRAPH_BASE}/me/calendars/{encoded_cal}/events/{encoded_ev}"
        data = await self._http_get_json(url, params={"$select": _SELECT_EVENT}, headers=headers)
        event = data if isinstance(data, dict) else {}

        hit = _event_to_hit(
            calendar_id, event, account_key=account.account_key
        )
        body = event.get("body") or {}
        content = str(body.get("content") or "")
        content_type = str(body.get("contentType") or "").lower()
        if content_type == "html":
            body_html = content
            body_text = _strip_html(content)
        else:
            body_html = None
            body_text = content

        headers_out: dict[str, str] = {}
        location = (event.get("location") or {}).get("displayName")
        if location:
            headers_out["location"] = str(location)
        organizer_email = (
            ((event.get("organizer") or {}).get("emailAddress") or {}).get("address")
        )
        if organizer_email:
            headers_out["organizer"] = str(organizer_email)

        return ItemDetail(
            hit=hit,
            body_text=body_text,
            body_html=body_html,
            attachments=tuple(),
            headers=headers_out,
            raw_metadata={
                "start": event.get("start"),
                "end": event.get("end"),
                "recurrence": event.get("recurrence"),
                "series_master_id": event.get("seriesMasterId"),
                "type": event.get("type"),
                "is_cancelled": bool(event.get("isCancelled")),
            },
        )

    async def list_attachments(
        self,
        account: IntegrationAccount,
        item_id: str,
    ) -> list[AttachmentRef]:
        return []

    async def download_attachment(
        self,
        account: IntegrationAccount,
        *,
        item_id: str,
        attachment_id: str,
        dest_dir: Path,
    ) -> AttachmentContent:
        raise IntegrationUnavailableError(
            "Calendar events do not have downloadable attachments."
        )

    async def open_url(
        self,
        account: IntegrationAccount,
        item_id: str,
    ) -> str:
        detail = await self.fetch(account, item_id)
        if not detail.hit.url:
            raise IntegrationError(
                "Outlook did not return an event link.",
                code="missing_event_link",
            )
        return detail.hit.url

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _require_session_factory(self) -> None:
        if self.session_factory is None:
            raise IntegrationError(
                "Database session factory is not available.",
                code="session_factory_missing",
            )

    def _calendar_events_url(self, calendar_id: str) -> str:
        if calendar_id == "primary":
            return f"{_GRAPH_BASE}/me/events"
        encoded = quote(calendar_id, safe="")
        return f"{_GRAPH_BASE}/me/calendars/{encoded}/events"

    def _calendar_view_url(self, calendar_id: str) -> str:
        if calendar_id == "primary":
            return f"{_GRAPH_BASE}/me/calendarView"
        encoded = quote(calendar_id, safe="")
        return f"{_GRAPH_BASE}/me/calendars/{encoded}/calendarView"

    def _event_in_range(
        self, event: dict, start: datetime, end: datetime
    ) -> bool:
        dt = _event_start_dt(event)
        if dt is None:
            return False
        return start <= dt <= end

    async def _http_get_json(
        self,
        url: str,
        *,
        params: dict[str, str],
        headers: dict[str, str],
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0)
        ) as client:
            response = await client.get(url, params=params, headers=headers)
            if response.status_code == 401:
                # Transparent refresh once.
                token_header = headers.get("Authorization", "")
                # We cannot call refresh without the account here; the
                # caller passes account and refresh is done before this
                # helper is reached. Raise so the caller sees 401.
                raise IntegrationAuthError(
                    "Microsoft Graph rejected the access token. Reconnect "
                    "the account."
                )
            self._raise_for_graph(response)
            try:
                return response.json() or {}
            except ValueError as exc:
                raise IntegrationError(
                    "Graph returned non-JSON.", code="graph_bad_response"
                ) from exc

    def _raise_for_graph(self, response: httpx.Response) -> None:
        status = response.status_code
        if status == 401:
            raise IntegrationAuthError(
                "Microsoft Graph rejected the access token."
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
                    "this application. Ask your IT admin to grant consent, "
                    "then reconnect."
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
                "Microsoft Graph refused the request (403).",
                code="graph_forbidden",
            )
        if status == 404:
            raise IntegrationNotFoundError(
                "The requested calendar or event was not found."
            )
        if status == 429:
            retry_after = response.headers.get("Retry-After", "")
            raise IntegrationRateLimitError(
                "Outlook Calendar rate limit reached. Try again shortly"
                + (f" (retry after {retry_after}s)." if retry_after else ".")
            )
        if status >= 500:
            raise IntegrationError(
                f"Outlook Calendar is currently unavailable ({status}).",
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


# --- Factory ---------------------------------------------------------


def factory(
    settings: Settings,
    credentials: CredentialStore,
    session_factory=None,
    browser_manager=None,
) -> OutlookCalendarProvider:
    return OutlookCalendarProvider(
        settings=settings,
        credentials=credentials,
        session_factory=session_factory,
        browser_manager=browser_manager,
    )


factory._provider_name = _PROVIDER_NAME  # type: ignore[attr-defined]