"""Integration REST API.

Read-only endpoints (no session token):
- GET  /providers
- GET  /accounts
- GET  /credentials-backend
- POST /search
- POST /fetch
- POST /attachments/list
- POST /open-url

State-changing endpoints (session token required):
- POST /oauth/start/{provider}
- POST /oauth/finish/{provider}
- DELETE /accounts/{account_id}
- POST /accounts/{account_id}/refresh
- POST /attachments/download

The OAuth callback itself lives in :mod:`app.api.v1.oauth_callback`.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import (
    get_attachment_service,
    get_db,
    get_integration_registry,
    get_settings_dep,
    require_session_token,
)
from ...config import Settings
from ...database.enums import (
    IntegrationAuthKind,
    IntegrationCapability,
    IntegrationCategory,
    IntegrationItemType,
    IntegrationProvider as ProviderEnum,
    IntegrationStatus,
)
from ...database.models import IntegrationAccount
from ...database.repositories import IntegrationAccountRepository
from ...errors import NotFoundError, ValidationAppError
from ...integrations.attachments import AttachmentService
from ...integrations.contracts import SearchQuery
from ...integrations.errors import (
    IntegrationAuthError,
    IntegrationConfigurationError,
    IntegrationError,
    IntegrationNotFoundError,
    IntegrationRateLimitError,
    IntegrationUnavailableError,
)
from ...integrations.registry import IntegrationRegistry
from ...schemas.integrations import (
    AccountList,
    AccountRead,
    AttachmentListRead,
    AttachmentListRequest,
    AttachmentRefRead,
    ConnectionInstructionsRead,
    CredentialBackendRead,
    DownloadRequest,
    DownloadResultRead,
    IntegrationProviderList,
    IntegrationSearchRequest,
    IntegrationSearchResults,
    ItemDetailRead,
    ItemFetchRequest,
    OAuthFinishRequest,
    OAuthStartResponse,
    OpenUrlRequest,
    OpenUrlResponse,
    SearchHitRead,
)


logger = logging.getLogger(__name__)


router = APIRouter(prefix="/integrations")


# --- Guards -----------------------------------------------------------


def _require_feature(settings: Settings) -> None:
    if not settings.integrations_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Integrations are disabled. Set "
                "PERSONALOS_INTEGRATIONS_ENABLED=true in backend/.env."
            ),
        )


def _map_integration_error(exc: Exception) -> HTTPException:
    if isinstance(exc, IntegrationAuthError):
        return HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=exc.message
        )
    if isinstance(exc, IntegrationConfigurationError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=exc.message
        )
    if isinstance(exc, IntegrationNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=exc.message
        )
    if isinstance(exc, IntegrationRateLimitError):
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=exc.message
        )
    if isinstance(exc, IntegrationUnavailableError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=exc.message
        )
    if isinstance(exc, IntegrationError):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=exc.message
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"{type(exc).__name__}: {str(exc)[:500]}",
    )


def _to_account_read(row: IntegrationAccount) -> AccountRead:
    return AccountRead(
        id=row.id,
        provider=row.provider,  # type: ignore[arg-type]
        account_key=row.account_key,
        display_name=row.display_name,
        email=row.email,
        avatar_url=row.avatar_url,
        status=row.status,  # type: ignore[arg-type]
        auth_kind=row.auth_kind,  # type: ignore[arg-type]
        scopes=list(row.scopes or []),
        token_expires_at=row.token_expires_at,
        last_refresh_at=row.last_refresh_at,
        last_error=row.last_error,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_hit_read(hit) -> SearchHitRead:
    return SearchHitRead(
        provider=hit.provider,
        account_key=hit.account_key,
        item_id=hit.item_id,
        item_type=hit.item_type,
        title=hit.title,
        snippet=hit.snippet,
        sender=hit.sender,
        recipients=list(hit.recipients),
        received_at=hit.received_at,
        modified_at=hit.modified_at,
        url=hit.url,
        has_attachments=hit.has_attachments,
        attachment_count=hit.attachment_count,
        metadata=dict(hit.metadata),
        match_reasons=list(hit.match_reasons),
        retrieval_status=hit.retrieval_status,  # type: ignore[arg-type]
    )


def _to_attachment_read(ref) -> AttachmentRefRead:
    return AttachmentRefRead(
        item_id=ref.item_id,
        attachment_id=ref.attachment_id,
        filename=ref.filename,
        mime_type=ref.mime_type,
        size_bytes=ref.size_bytes,
        is_inline=ref.is_inline,
    )


# --- Providers & accounts --------------------------------------------


@router.get(
    "/providers",
    response_model=IntegrationProviderList,
    summary="List configured integration providers",
)
async def list_providers(
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> IntegrationProviderList:
    _require_feature(settings)
    items: list[ConnectionInstructionsRead] = []
    for provider in registry.list_all():
        try:
            instructions = await provider.connection_instructions()
        except IntegrationConfigurationError as exc:
            # Configuration errors are reported through instructions,
            # not raised. Guard against unexpected exceptions so one
            # provider cannot break the list.
            logger.warning(
                "integrations.instructions_failed",
                extra={"provider": provider.provider.value, "error": exc.code},
            )
            continue
        except Exception:
            logger.exception(
                "integrations.instructions_unexpected",
                extra={"provider": provider.provider.value},
            )
            continue
        items.append(
            ConnectionInstructionsRead(
                provider=instructions.provider,
                display_name=provider.display_name,
                category=instructions.category,  # type: ignore[arg-type]
                requires_configuration=instructions.requires_configuration,
                configuration_hint=instructions.configuration_hint,
                requires_authorization=instructions.requires_authorization,
                authorization_hint=instructions.authorization_hint,
                supported_auth_kinds=list(instructions.supported_auth_kinds),
                capabilities=list(instructions.capabilities),
                available_now=instructions.available_now,
                unavailable_reason=instructions.unavailable_reason,
            )
        )
    return IntegrationProviderList(items=items, total=len(items))


@router.get(
    "/accounts",
    response_model=AccountList,
    summary="List connected accounts",
)
async def list_accounts(
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> AccountList:
    _require_feature(settings)
    rows = await IntegrationAccountRepository(session).list_all()
    return AccountList(
        items=[_to_account_read(r) for r in rows],
        total=len(rows),
    )


@router.get(
    "/credentials-backend",
    response_model=CredentialBackendRead,
    summary="Credential storage backend status",
)
async def credentials_backend(
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> CredentialBackendRead:
    _require_feature(settings)
    available, reason = registry.credentials.is_available()
    return CredentialBackendRead(
        available=available,
        backend_name=registry.credentials.describe_backend(),
        reason=reason,
    )


# --- OAuth start / finish --------------------------------------------


@router.post(
    "/oauth/start/{provider}",
    response_model=OAuthStartResponse,
    summary="Begin an OAuth flow for the given provider",
    dependencies=[Depends(require_session_token)],
)
async def oauth_start(
    provider: str,
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> OAuthStartResponse:
    _require_feature(settings)
    prov = registry.get(provider)
    if prov is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown provider: {provider}",
        )
    try:
        info = await prov.connect_start()
    except IntegrationConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=exc.message
        ) from exc
    except IntegrationError as exc:
        raise _map_integration_error(exc) from exc
    return OAuthStartResponse(
        provider=prov.provider,
        authorization_url=info["authorization_url"],
        state=info["state"],
        redirect_uri=info["redirect_uri"],
        expires_in_seconds=int(info["expires_in"]),
    )


@router.post(
    "/oauth/finish/{provider}",
    response_model=AccountRead,
    summary="Complete an OAuth flow (for backend-driven flows; the browser callback uses GET)",
    dependencies=[Depends(require_session_token)],
)
async def oauth_finish(
    provider: str,
    payload: OAuthFinishRequest,
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> AccountRead:
    _require_feature(settings)
    prov = registry.get(provider)
    if prov is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown provider: {provider}",
        )
    try:
        account = await prov.connect_finish(state=payload.state, code=payload.code)
    except IntegrationAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=exc.message
        ) from exc
    except IntegrationError as exc:
        raise _map_integration_error(exc) from exc
    return _to_account_read(account)


# --- Account management ----------------------------------------------


@router.delete(
    "/accounts/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
    summary="Disconnect an account",
    dependencies=[Depends(require_session_token)],
)
async def disconnect_account(
    account_id: int,
    session: AsyncSession = Depends(get_db),
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    _require_feature(settings)

    row = await session.get(IntegrationAccount, account_id)

    if row is None:
        raise NotFoundError(f"Account not found: {account_id}")

    provider = registry.get(row.provider)

    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider not registered: {row.provider}",
        )

    try:
        await provider.disconnect(row)

    except IntegrationError as exc:
        raise _map_integration_error(exc) from exc

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/accounts/{account_id}/refresh",
    response_model=AccountRead,
    summary="Force a token refresh for an account",
    dependencies=[Depends(require_session_token)],
)
async def refresh_account(
    account_id: int,
    session: AsyncSession = Depends(get_db),
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> AccountRead:
    _require_feature(settings)
    row = await session.get(IntegrationAccount, account_id)
    if row is None:
        raise NotFoundError(f"Account not found: {account_id}")
    provider = registry.get(row.provider)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider not registered: {row.provider}",
        )
    try:
        await provider.refresh(row)
    except IntegrationAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=exc.message
        ) from exc
    except IntegrationError as exc:
        raise _map_integration_error(exc) from exc
    # Reload row to get updated token_expires_at / status.
    await session.refresh(row)
    return _to_account_read(row)


# --- Search / fetch / attachments ------------------------------------


async def _resolve_account(
    session: AsyncSession,
    *,
    provider: str,
    account_id: int | None,
) -> IntegrationAccount:
    repo = IntegrationAccountRepository(session)
    if account_id is not None:
        row = await repo.get(account_id)
        if row is None or row.provider != provider:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No {provider} account with id {account_id}.",
            )
        if row.status != IntegrationStatus.CONNECTED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"The {provider} account needs to be reconnected. Open "
                    f"the Integrations page and click Reconnect."
                ),
            )
        return row
    accounts = [
        r
        for r in await repo.list_by_provider(provider)
        if r.status == IntegrationStatus.CONNECTED.value
    ]
    if not accounts:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"No {provider} account is connected. Open the Integrations "
                f"page to connect one."
            ),
        )
    return accounts[0]


@router.post(
    "/search",
    response_model=IntegrationSearchResults,
    summary="Search an authorized provider",
)
async def search_integration(
    payload: IntegrationSearchRequest,
    session: AsyncSession = Depends(get_db),
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> IntegrationSearchResults:
    _require_feature(settings)
    provider = registry.get(payload.provider.value)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider not registered: {payload.provider.value}",
        )
    account = await _resolve_account(
        session, provider=payload.provider.value, account_id=payload.account_id
    )
    q = SearchQuery(
        text=payload.query,
        raw_query=payload.raw_query,
        from_=payload.from_,
        to=payload.to,
        subject=payload.subject,
        has_attachments=payload.has_attachments,
        after=payload.after,
        before=payload.before,
        mime_types=tuple(payload.mime_types) if payload.mime_types else None,
        file_extensions=(
            tuple(payload.file_extensions) if payload.file_extensions else None
        ),
        modified_after=payload.modified_after,
        modified_before=payload.modified_before,
        time_min=payload.time_min,
        time_max=payload.time_max,
        calendar_id=payload.calendar_id,
        limit=payload.limit,
        page_token=payload.page_token,
    )
    try:
        hits = await provider.search(account, q)
    except IntegrationError as exc:
        raise _map_integration_error(exc) from exc
    return IntegrationSearchResults(
        provider=payload.provider,
        account_key=account.account_key,
        query=payload.query or payload.raw_query,
        total=len(hits),
        next_page_token=getattr(hits, "next_page_token", None),
        hits=[_to_hit_read(h) for h in hits],
    )


@router.post(
    "/fetch",
    response_model=ItemDetailRead,
    summary="Fetch a full item (email, file, or event)",
)
async def fetch_item(
    payload: ItemFetchRequest,
    session: AsyncSession = Depends(get_db),
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> ItemDetailRead:
    _require_feature(settings)
    provider = registry.get(payload.provider.value)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider not registered: {payload.provider.value}",
        )
    account = await _resolve_account(
        session, provider=payload.provider.value, account_id=payload.account_id
    )
    try:
        detail = await provider.fetch(account, payload.item_id)
    except IntegrationError as exc:
        raise _map_integration_error(exc) from exc

    body = detail.body_text or ""
    truncated = len(body) > payload.max_body_chars
    if truncated:
        body = body[: payload.max_body_chars]

    return ItemDetailRead(
        hit=_to_hit_read(detail.hit),
        body_text=body,
        body_truncated=truncated,
        attachments=[_to_attachment_read(a) for a in detail.attachments],
        headers=dict(detail.headers),
        raw_metadata=dict(detail.raw_metadata),
    )


@router.post(
    "/attachments/list",
    response_model=AttachmentListRead,
    summary="List attachments on an item",
)
async def list_attachments(
    payload: AttachmentListRequest,
    session: AsyncSession = Depends(get_db),
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> AttachmentListRead:
    _require_feature(settings)
    provider = registry.get(payload.provider.value)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider not registered: {payload.provider.value}",
        )
    account = await _resolve_account(
        session, provider=payload.provider.value, account_id=payload.account_id
    )
    try:
        refs = await provider.list_attachments(account, payload.item_id)
    except IntegrationError as exc:
        raise _map_integration_error(exc) from exc
    return AttachmentListRead(
        provider=payload.provider,
        item_id=payload.item_id,
        items=[_to_attachment_read(a) for a in refs],
        total=len(refs),
    )


@router.post(
    "/attachments/download",
    response_model=DownloadResultRead,
    summary="Download an attachment and extract its text",
    dependencies=[Depends(require_session_token)],
)
async def download_attachment(
    payload: DownloadRequest,
    session: AsyncSession = Depends(get_db),
    registry: IntegrationRegistry = Depends(get_integration_registry),
    attachment_service: AttachmentService = Depends(get_attachment_service),
    settings: Settings = Depends(get_settings_dep),
) -> DownloadResultRead:
    _require_feature(settings)
    provider = registry.get(payload.provider.value)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider not registered: {payload.provider.value}",
        )
    account = await _resolve_account(
        session, provider=payload.provider.value, account_id=payload.account_id
    )
    try:
        enriched = await attachment_service.fetch_and_extract(
            account=account,
            item_id=payload.item_id,
            attachment_id=payload.attachment_id,
        )
    except IntegrationError as exc:
        raise _map_integration_error(exc) from exc

    return DownloadResultRead(
        provider=payload.provider,
        account_key=enriched.account_key,
        item_id=enriched.item_id,
        attachment_id=enriched.attachment_id,
        filename=enriched.filename,
        local_path=enriched.local_path,
        size_bytes=enriched.size_bytes,
        content_hash=enriched.content_hash,
        parent_title=enriched.parent_title,
        parent_url=enriched.parent_url,
        extraction_status=enriched.extraction_status.value,
        extracted_text=enriched.extracted_text,
        extracted_char_count=enriched.extracted_char_count,
        extracted_word_count=enriched.extracted_word_count,
        extracted_sections=enriched.extracted_sections,
        document_kind=enriched.document_kind,
        truncated=enriched.truncated,
        extraction_error=enriched.extraction_error,
        deduped=enriched.deduped,
    )


@router.post(
    "/open-url",
    response_model=OpenUrlResponse,
    summary="Get the original source URL for an item",
)
async def open_url(
    payload: OpenUrlRequest,
    session: AsyncSession = Depends(get_db),
    registry: IntegrationRegistry = Depends(get_integration_registry),
    settings: Settings = Depends(get_settings_dep),
) -> OpenUrlResponse:
    _require_feature(settings)
    provider = registry.get(payload.provider.value)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider not registered: {payload.provider.value}",
        )
    account = await _resolve_account(
        session, provider=payload.provider.value, account_id=payload.account_id
    )
    try:
        url = await provider.open_url(account, payload.item_id)
    except IntegrationError as exc:
        raise _map_integration_error(exc) from exc
    return OpenUrlResponse(
        provider=payload.provider,
        item_id=payload.item_id,
        url=url,
    )