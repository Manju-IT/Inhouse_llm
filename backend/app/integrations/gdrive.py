"""Google Drive integration provider (Drive v3 API).

Authorized Drive access using read-only scopes. Supports:

- File search by name (``name contains``) and by content (``fullText contains``)
  — the latter is Google-specific and works for Google-native docs and text
  files.
- Filtering by mime type, file extension, and modified date range.
- Pagination via ``nextPageToken``.
- Metadata retrieval and web link construction.
- Content download and (for Google-native docs) export with a fixed mime
  mapping.

Google-native documents are exported to Office formats so that the
existing document extractors (Phase 4) can parse them:

- Google Docs        → ``.docx``
- Google Sheets      → ``.xlsx``
- Google Slides      → ``.pptx``
- Google Drawings    → ``.png``

Other Google-native mime types (Forms, Sites, Apps Script, Shortcuts) are
not exportable by this provider and return ``IntegrationUnavailableError``
with an explanatory message.

This provider is API-only. There is no browser fallback.
"""

from __future__ import annotations

import hashlib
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


_PROVIDER = ProviderEnum.GDRIVE
_PROVIDER_NAME = _PROVIDER.value

_AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
_USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
_DRIVE_BASE = "https://www.googleapis.com/drive/v3"

_SCOPES = (
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/drive.readonly",
)

_FIELDS = (
    "id,name,mimeType,modifiedTime,createdTime,size,webViewLink,iconLink,"
    "thumbnailLink,owners(emailAddress,displayName),description,parents,"
    "trashed,shortcutDetails(targetId,targetMimeType)"
)

_GOOGLE_NATIVE_EXPORTS: dict[str, tuple[str, str]] = {
    "application/vnd.google-apps.document": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".docx",
    ),
    "application/vnd.google-apps.spreadsheet": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsx",
    ),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".pptx",
    ),
    "application/vnd.google-apps.drawing": (
        "image/png",
        ".png",
    ),
}

_BAD_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1F]')


# --- Helpers ---------------------------------------------------------


def _sanitize_filename(name: str) -> str:
    cleaned = _BAD_FILENAME_CHARS.sub("_", name or "").strip(". ")
    if not cleaned:
        cleaned = "drive_file"
    if len(cleaned) > 200:
        head, dot, tail = cleaned.rpartition(".")
        if dot and len(tail) <= 12:
            head = head[: 200 - len(tail) - 1]
            cleaned = f"{head}.{tail}"
        else:
            cleaned = cleaned[:200]
    return cleaned


def _escape_drive_literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _format_drive_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_google_datetime(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        iso = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _drive_file_to_hit(file: dict, *, account_key: str) -> SearchHit:
    mime = str(file.get("mimeType") or "")
    size_raw = file.get("size")
    try:
        size = int(size_raw) if size_raw is not None else None
    except (TypeError, ValueError):
        size = None
    modified_at = _parse_google_datetime(file.get("modifiedTime"))
    owners = [
        str(owner.get("emailAddress"))
        for owner in (file.get("owners") or [])
        if isinstance(owner, dict) and owner.get("emailAddress")
    ]
    return SearchHit(
        provider=_PROVIDER,
        account_key=account_key,
        item_id=str(file.get("id") or ""),
        item_type=IntegrationItemType.FILE,
        title=str(file.get("name") or "(unnamed)"),
        snippet=str(file.get("description") or ""),
        sender=owners[0] if owners else None,
        recipients=tuple(),
        received_at=None,
        modified_at=modified_at,
        url=file.get("webViewLink") or None,
        has_attachments=False,
        attachment_count=0,
        metadata={
            "mime_type": mime,
            "size_bytes": size,
            "created_time": file.get("createdTime"),
            "owners": owners,
            "parents": list(file.get("parents") or []),
            "is_google_native": mime in _GOOGLE_NATIVE_EXPORTS,
            "icon_link": file.get("iconLink"),
            "thumbnail_link": file.get("thumbnailLink"),
            "trashed": bool(file.get("trashed")),
        },
        match_reasons=tuple(),
        retrieval_status="api",
    )


# --- Provider --------------------------------------------------------


class GDriveProvider(IntegrationProvider):
    provider = _PROVIDER
    display_name = "Google Drive"
    category = "drive"
    capabilities = (
        IntegrationCapability.DRIVE_SEARCH,
        IntegrationCapability.DRIVE_READ,
        IntegrationCapability.DRIVE_DOWNLOAD,
    )
    default_scopes = _SCOPES

    # ------------------------------------------------------------------
    # Config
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
                "Click Connect and sign in to the Google account whose Drive "
                "you want PersonalOS to search. Access is read-only."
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
            "integration.gdrive.connected",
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

    def _build_q(self, query: SearchQuery) -> str:
        clauses: list[str] = [
            "mimeType != 'application/vnd.google-apps.folder'",
            "trashed = false",
        ]
        if query.text:
            text = _escape_drive_literal(query.text)
            clauses.append(
                f"(name contains '{text}' or fullText contains '{text}')"
            )
        if query.file_extensions:
            ext_clauses = []
            for ext in query.file_extensions:
                normalised = ext if ext.startswith(".") else f".{ext}"
                ext_clauses.append(
                    f"name contains '{_escape_drive_literal(normalised)}'"
                )
            if ext_clauses:
                clauses.append("(" + " or ".join(ext_clauses) + ")")
        if query.mime_types:
            mime_clauses = [
                f"mimeType = '{_escape_drive_literal(m)}'"
                for m in query.mime_types
            ]
            if mime_clauses:
                clauses.append("(" + " or ".join(mime_clauses) + ")")
        if query.modified_after is not None:
            clauses.append(
                f"modifiedTime >= '{_format_drive_iso(query.modified_after)}'"
            )
        if query.modified_before is not None:
            clauses.append(
                f"modifiedTime <= '{_format_drive_iso(query.modified_before)}'"
            )
        return " and ".join(clauses)

    async def search(
        self,
        account: IntegrationAccount,
        query: SearchQuery,
    ) -> SearchHitList:
        if account.auth_kind != IntegrationAuthKind.API.value:
            raise IntegrationUnavailableError(
                "Browser mode is not supported for Google Drive."
            )
        token = await self.ensure_fresh_token(account)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        limit = min(max(1, query.limit), self.settings.drive_max_limit)
        params: dict[str, str] = {
            "q": self._build_q(query),
            "pageSize": str(limit),
            "orderBy": "modifiedTime desc",
            "fields": f"nextPageToken,files({_FIELDS})",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        if query.page_token:
            params["pageToken"] = query.page_token

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0)
        ) as client:
            response = await client.get(
                f"{_DRIVE_BASE}/files", params=params, headers=headers
            )
            if response.status_code == 401:
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(
                    f"{_DRIVE_BASE}/files", params=params, headers=headers
                )
            self._raise_for_drive(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise IntegrationError(
                    "Drive search returned non-JSON.",
                    code="drive_bad_response",
                ) from exc

        hits = [
            _drive_file_to_hit(f, account_key=account.account_key)
            for f in (data.get("files") or [])
            if isinstance(f, dict)
        ]
        return SearchHitList(
            hits, next_page_token=data.get("nextPageToken")
        )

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
                "Browser mode is not supported for Google Drive."
            )
        meta = await self._files_get(account, item_id)
        hit = _drive_file_to_hit(meta, account_key=account.account_key)
        return ItemDetail(
            hit=hit,
            body_text=None,
            body_html=None,
            attachments=tuple(),
            headers={},
            raw_metadata={
                "mime_type": meta.get("mimeType"),
                "size_bytes": meta.get("size"),
                "created_time": meta.get("createdTime"),
                "modified_time": meta.get("modifiedTime"),
                "parents": meta.get("parents") or [],
                "web_view_link": meta.get("webViewLink"),
                "icon_link": meta.get("iconLink"),
                "is_google_native": str(meta.get("mimeType") or "") in _GOOGLE_NATIVE_EXPORTS,
            },
        )

    async def _files_get(
        self, account: IntegrationAccount, file_id: str
    ) -> dict[str, Any]:
        token = await self.ensure_fresh_token(account)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        params = {"fields": _FIELDS, "supportsAllDrives": "true"}
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0)
        ) as client:
            response = await client.get(
                f"{_DRIVE_BASE}/files/{file_id}",
                params=params,
                headers=headers,
            )
            if response.status_code == 401:
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(
                    f"{_DRIVE_BASE}/files/{file_id}",
                    params=params,
                    headers=headers,
                )
            self._raise_for_drive(response)
            try:
                return response.json() or {}
            except ValueError as exc:
                raise IntegrationError(
                    "Drive metadata returned non-JSON.",
                    code="drive_bad_response",
                ) from exc

    # ------------------------------------------------------------------
    # Attachments (Drive files are themselves the item; empty list)
    # ------------------------------------------------------------------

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
        if account.auth_kind != IntegrationAuthKind.API.value:
            raise IntegrationUnavailableError(
                "Browser mode is not supported for Google Drive."
            )
        # Drive treats the file as its own attachment.
        if attachment_id not in (item_id, "content"):
            raise IntegrationNotFoundError(
                f"Drive attachment id does not match item id: "
                f"{attachment_id} vs {item_id}."
            )

        meta = await self._files_get(account, item_id)
        mime = str(meta.get("mimeType") or "")
        name = str(meta.get("name") or "drive_file")
        is_native = mime in _GOOGLE_NATIVE_EXPORTS

        target_mime: str | None = None
        extension = Path(name).suffix or ""
        if is_native:
            target_mime, forced_ext = _GOOGLE_NATIVE_EXPORTS[mime]
            if not name.lower().endswith(forced_ext):
                name = name + forced_ext
            extension = forced_ext
        else:
            unsupported_native = mime.startswith("application/vnd.google-apps.")
            if unsupported_native:
                raise IntegrationUnavailableError(
                    f"Google Drive file type '{mime}' is not exportable by "
                    f"PersonalOS. Supported exports: Docs, Sheets, Slides, "
                    f"Drawings."
                )

        max_bytes = min(
            self.settings.attachment_max_bytes,
            self.settings.drive_export_max_bytes,
        )
        allowed = self.settings.attachment_allowed_extensions
        if allowed and extension:
            if extension.lower() not in {e.lower() for e in allowed}:
                raise IntegrationError(
                    f"Extension '{extension}' is not in the allowed list.",
                    code="attachment_extension_denied",
                )

        token = await self.ensure_fresh_token(account)
        headers = {"Authorization": f"Bearer {token}"}
        if is_native:
            url = f"{_DRIVE_BASE}/files/{item_id}/export"
            params = {"mimeType": target_mime}
        else:
            url = f"{_DRIVE_BASE}/files/{item_id}"
            params = {"alt": "media", "supportsAllDrives": "true"}

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(120.0)
        ) as client:
            response = await client.get(url, params=params, headers=headers)
            if response.status_code == 401:
                await self.refresh(account)
                token = await self.ensure_fresh_token(account)
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(url, params=params, headers=headers)
            self._raise_for_drive(response)
            payload = response.content

        if len(payload) > max_bytes:
            raise IntegrationError(
                f"Drive payload is {len(payload)} bytes, above the "
                f"{max_bytes}-byte limit.",
                code="attachment_too_large",
            )

        dest_dir.mkdir(parents=True, exist_ok=True)
        safe_name = _sanitize_filename(name)
        dest_path = dest_dir / f"{item_id}_{safe_name}"
        try:
            dest_path.write_bytes(payload)
        except OSError as exc:
            raise IntegrationError(
                f"Could not write Drive file: {type(exc).__name__}",
                code="attachment_write_failed",
            ) from exc

        content_hash = hashlib.sha256(payload).hexdigest()[:32]
        ref = AttachmentRef(
            item_id=item_id,
            attachment_id=item_id,
            filename=safe_name,
            mime_type=target_mime or mime,
            size_bytes=len(payload),
            is_inline=False,
        )
        logger.info(
            "integration.gdrive.downloaded",
            extra={
                "item_id": item_id,
                "mime_type": target_mime or mime,
                "size": len(payload),
                "exported": is_native,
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
            parent_title=str(meta.get("name") or ""),
        )

    # ------------------------------------------------------------------
    # Open URL
    # ------------------------------------------------------------------

    async def open_url(
        self,
        account: IntegrationAccount,
        item_id: str,
    ) -> str:
        meta = await self._files_get(account, item_id)
        link = meta.get("webViewLink")
        if not isinstance(link, str) or not link:
            raise IntegrationError(
                "Drive did not return a webViewLink for this file.",
                code="missing_web_view_link",
            )
        return link

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _require_session_factory(self) -> None:
        if self.session_factory is None:
            raise IntegrationError(
                "Database session factory is not available.",
                code="session_factory_missing",
            )

    def _raise_for_drive(self, response: httpx.Response) -> None:
        status = response.status_code
        if status == 401:
            raise IntegrationAuthError(
                "Google Drive rejected the access token. Reconnect the "
                "account."
            )
        if status == 403:
            body_lower = ""
            try:
                body_lower = response.text[:500].lower()
            except Exception:
                pass
            if "ratelimitexceeded" in body_lower or "userratelimitexceeded" in body_lower:
                raise IntegrationRateLimitError(
                    "Google Drive rate limit reached. Try again later."
                )
            raise IntegrationError(
                "Google Drive refused the request (403). The account may "
                "lack the read scope for this file.",
                code="drive_forbidden",
            )
        if status == 404:
            raise IntegrationNotFoundError("Drive file not found.")
        if status == 429:
            raise IntegrationRateLimitError(
                "Google Drive rate limit reached. Try again later."
            )
        if status >= 500:
            raise IntegrationError(
                f"Google Drive is currently unavailable ({status}).",
                code="drive_server_error",
            )
        if not response.is_success:
            raise IntegrationError(
                f"Drive request failed ({status}).",
                code="drive_request_failed",
            )


# --- Factory ---------------------------------------------------------


def factory(
    settings: Settings,
    credentials: CredentialStore,
    session_factory=None,
    browser_manager=None,
) -> GDriveProvider:
    return GDriveProvider(
        settings=settings,
        credentials=credentials,
        session_factory=session_factory,
        browser_manager=browser_manager,
    )


factory._provider_name = _PROVIDER_NAME  # type: ignore[attr-defined]