"""Google Calendar provider.

Authorized read-only access to Google Calendar events. Supports:

- Search across one calendar (default ``primary``) by text and date range.
- Explicit date-range listing (``time_min`` / ``time_max``).
- Full event details on ``fetch``.
- Composite item ids ``calendar_id:event_id`` so ``fetch`` and ``open_url``
  address events on non-primary calendars.

This provider is API-only. Browser fallback for Google Calendar has no
stable DOM contract across Google's frequent UI revisions, so the
provider reports it as unavailable rather than fabricating a mode.
"""

from __future__ import annotations

import logging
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


_PROVIDER = ProviderEnum.GOOGLE_CALENDAR
_PROVIDER_NAME = _PROVIDER.value

_AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
_USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
_GCAL_BASE = "https://www.googleapis.com/calendar/v3"

_SCOPES = (
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/calendar.readonly",
)


# --- Helpers ---------------------------------------------------------


def _format_rfc3339(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_google_datetime(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        # All-day dates come as ``YYYY-MM-DD``; fromisoformat handles them.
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


def _event_to_hit(calendar_id: str, event: dict, *, account_key: str) -> SearchHit:
    item_id = str(event.get("id") or "")
    composite_id = f"{calendar_id}:{item_id}"
    start = event.get("start") or {}
    end = event.get("end") or {}
    start_raw = start.get("dateTime") or start.get("date")
    end_raw = end.get("dateTime") or end.get("date")
    start_dt = _parse_google_datetime(start_raw)
    end_dt = _parse_google_datetime(end_raw)
    all_day = "date" in start and "dateTime" not in start

    organizer_email = ((event.get("organizer") or {}).get("email")) or None
    attendee_emails = [
        str(a.get("email"))
        for a in (event.get("attendees") or [])
        if isinstance(a, dict) and a.get("email")
    ][:20]

    description = str(event.get("description") or "")
    snippet = description[:200].strip()

    metadata: dict[str, Any] = {
        "calendar_id": calendar_id,
        "start_iso": start_raw,
        "end_iso": end_raw,
        "start_tz": start.get("timeZone"),
        "end_tz": end.get("timeZone"),
        "all_day": all_day,
        "status": event.get("status"),
        "location": event.get("location"),
        "recurrence": list(event.get("recurrence") or []),
        "recurring_event_id": event.get("recurringEventId"),
        "attendees": attendee_emails,
        "event_type": event.get("eventType"),
        "organizer": organizer_email,
    }

    return SearchHit(
        provider=_PROVIDER,
        account_key=account_key,
        item_id=composite_id,
        item_type=IntegrationItemType.EVENT,
        title=str(event.get("summary") or "(no title)"),
        snippet=snippet,
        sender=organizer_email,
        recipients=tuple(attendee_emails),
        received_at=start_dt,
        modified_at=_parse_google_datetime(event.get("updated")),
        url=event.get("htmlLink") or None,
        has_attachments=False,
        attachment_count=0,
        metadata=metadata,
        match_reasons=tuple(),
        retrieval_status="api",
    )


# --- Provider --------------------------------------------------------


class GoogleCalendarProvider(IntegrationProvider):
    provider = _PROVIDER
    display_name = "Google Calendar"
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
        if not self.settings.google_oauth_configured():
            return (
                False,
                "Google OAuth client is not configured. Register a Desktop "
                "OAuth client at console.cloud.google.com and set "
                "PERSONALOS_GOOGLE_OAUTH_CLIENT_ID and "
                "PERSONALOS_GOOGLE_OAUTH_CLIENT_SECRET in backend/.env.",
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
                "Click Connect and sign in to the Google account whose "
                "calendar you want PersonalOS to read. Access is read-only."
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
        info = await self._fetch_userinfo(tokens.access_token)
        account_key = info.get("sub") or info.get("email")
        if not account_key:
            raise IntegrationError(
                "The Google account did not return a stable identifier.",
                code="account_identity_missing",
            )
        self.credentials.save_tokens(
            provider=_PROVIDER_NAME,
            account_key=str(account_key),
            tokens=tokens,
        )

        async with self.session_factory() as session:
            account = await IntegrationAccountRepository(session).upsert(
                provider=_PROVIDER_NAME,
                account_key=str(account_key),
                display_name=info.get("name"),
                email=info.get("email"),
                avatar_url=info.get("picture"),
                auth_kind=IntegrationAuthKind.API.value,
                scopes=list(tokens.scopes),
                keyring_service=self.credentials.service_name(_PROVIDER_NAME),
                keyring_username=self.credentials.username(str(account_key)),
                token_expires_at=tokens.expires_at,
                extra={"sub": info.get("sub")},
            )
            await session.commit()
        logger.info(
            "integration.google_calendar.connected",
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

    async def _fetch_userinfo(self, access_token: str) -> dict[str, Any]:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0)
        ) as client:
            try:
                response = await client.get(
                    _USERINFO_ENDPOINT,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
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
    ) -> SearchHitList:
        if account.auth_kind != IntegrationAuthKind.API.value:
            raise IntegrationUnavailableError(
                "Browser mode is not supported for Google Calendar."
            )
        token = await self.ensure_fresh_token(account)
        calendar_id = (query.calendar_id or "primary").strip() or "primary"

        limit = min(max(1, query.limit), 500)
        now = datetime.now(timezone.utc)
        if query.time_min is not None:
            time_min = query.time_min
        elif query.text:
            time_min = now - timedelta(days=30)
        else:
            time_min = now
        if query.time_max is not None:
            time_max = query.time_max
        elif query.text:
            time_max = now + timedelta(days=30)
        else:
            time_max = now + timedelta(days=30)
        if time_max < time_min:
            time_min, time_max = time_max, time_min

        params: dict[str, str] = {
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": str(limit),
            "timeMin": _format_rfc3339(time_min),
            "timeMax": _format_rfc3339(time_max),
            "showDeleted": "false",
        }
        if query.text:
            params["q"] = query.text
        if query.page_token:
            params["pageToken"] = query.page_token

        encoded = quote(calendar_id, safe="")
        url = f"{_GCAL_BASE}/calendars/{encoded}/events"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0)
        ) as client:
            response = await client.get(url, params=params, headers=headers)
            if response.status_code == 401:
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(url, params=params, headers=headers)
            self._raise_for_gcal(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise IntegrationError(
                    "Google Calendar returned non-JSON.",
                    code="gcal_bad_response",
                ) from exc

        hits = [
            _event_to_hit(calendar_id, e, account_key=account.account_key)
            for e in (data.get("items") or [])
            if isinstance(e, dict)
        ]
        return SearchHitList(hits, next_page_token=data.get("nextPageToken"))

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
                "Browser mode is not supported for Google Calendar."
            )
        calendar_id, event_id = _split_calendar_item(item_id)
        if not event_id:
            raise IntegrationNotFoundError(
                "Calendar event id is empty.", code="event_id_missing"
            )
        token = await self.ensure_fresh_token(account)
        encoded_cal = quote(calendar_id, safe="")
        encoded_ev = quote(event_id, safe="")
        url = (
            f"{_GCAL_BASE}/calendars/{encoded_cal}/events/{encoded_ev}"
        )
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0)
        ) as client:
            response = await client.get(url, headers=headers)
            if response.status_code == 401:
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(url, headers=headers)
            self._raise_for_gcal(response)
            try:
                event = response.json() or {}
            except ValueError as exc:
                raise IntegrationError(
                    "Google Calendar event fetch returned non-JSON.",
                    code="gcal_bad_response",
                ) from exc

        hit = _event_to_hit(calendar_id, event, account_key=account.account_key)
        description = str(event.get("description") or "")
        headers_out: dict[str, str] = {}
        if event.get("location"):
            headers_out["location"] = str(event["location"])
        org = (event.get("organizer") or {}).get("email")
        if org:
            headers_out["organizer"] = str(org)
        return ItemDetail(
            hit=hit,
            body_text=description,
            body_html=None,
            attachments=tuple(),
            headers=headers_out,
            raw_metadata={
                "start": event.get("start"),
                "end": event.get("end"),
                "recurrence": list(event.get("recurrence") or []),
                "recurring_event_id": event.get("recurringEventId"),
                "status": event.get("status"),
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
                "Google Calendar did not return an event link.",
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

    def _raise_for_gcal(self, response: httpx.Response) -> None:
        status = response.status_code
        if status == 401:
            raise IntegrationAuthError(
                "Google Calendar rejected the access token."
            )
        if status == 403:
            body_lower = ""
            try:
                body_lower = response.text[:500].lower()
            except Exception:
                pass
            if "ratelimitexceeded" in body_lower or "userratelimitexceeded" in body_lower:
                raise IntegrationRateLimitError(
                    "Google Calendar rate limit reached. Try again later."
                )
            raise IntegrationError(
                "Google Calendar refused the request (403). The account "
                "may not have access to this calendar.",
                code="gcal_forbidden",
            )
        if status == 404:
            raise IntegrationNotFoundError(
                "Calendar or event not found."
            )
        if status == 429:
            raise IntegrationRateLimitError(
                "Google Calendar rate limit reached. Try again later."
            )
        if status >= 500:
            raise IntegrationError(
                f"Google Calendar is currently unavailable ({status}).",
                code="gcal_server_error",
            )
        if not response.is_success:
            raise IntegrationError(
                f"Google Calendar request failed ({status}).",
                code="gcal_request_failed",
            )


# --- Factory ---------------------------------------------------------


def factory(
    settings: Settings,
    credentials: CredentialStore,
    session_factory=None,
    browser_manager=None,
) -> GoogleCalendarProvider:
    return GoogleCalendarProvider(
        settings=settings,
        credentials=credentials,
        session_factory=session_factory,
        browser_manager=browser_manager,
    )


factory._provider_name = _PROVIDER_NAME  # type: ignore[attr-defined]