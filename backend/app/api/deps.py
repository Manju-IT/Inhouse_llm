"""FastAPI dependencies shared across routers."""

from __future__ import annotations

from typing import AsyncIterator

from fastapi import Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..agent.events import EventBus
from ..browser.manager import BrowserSessionManager
from ..config import Settings
from ..indexing.service import IndexService
from ..integrations.attachments import AttachmentService
from ..integrations.registry import IntegrationRegistry
from ..llm.manager import LLMManager
from ..search.providers.registry import ProviderRegistry
from ..search.service import SearchService
from ..services.document_service import DocumentService


def get_settings_dep(request: Request) -> Settings:
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Application state not initialized.",
        )
    return settings


def get_run_token(request: Request) -> str:
    token = getattr(request.app.state, "run_token", None)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Session token not initialized.",
        )
    return token


async def require_session_token(
    request: Request,
    x_personalos_token: str | None = Header(
        default=None, alias="X-PersonalOS-Token"
    ),
) -> None:
    expected = get_run_token(request)
    if not x_personalos_token or x_personalos_token != expected:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing session token.",
        )


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database is not initialized.",
        )
    session: AsyncSession = factory()
    try:
        yield session
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


def get_llm_manager(request: Request) -> LLMManager:
    manager = getattr(request.app.state, "llm_manager", None)
    if manager is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Model manager is not initialized.",
        )
    return manager


def get_event_bus(request: Request) -> EventBus:
    bus = getattr(request.app.state, "event_bus", None)
    if bus is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Event bus is not initialized.",
        )
    return bus


def get_index_service(request: Request) -> IndexService:
    service = getattr(request.app.state, "index_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Index service is not initialized.",
        )
    return service


def get_search_service(request: Request) -> SearchService:
    service = getattr(request.app.state, "search_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Search service is not initialized.",
        )
    return service


def get_document_service(request: Request) -> DocumentService:
    service = getattr(request.app.state, "document_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document service is not initialized.",
        )
    return service


def get_provider_registry(request: Request) -> ProviderRegistry:
    registry = getattr(request.app.state, "provider_registry", None)
    if registry is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Provider registry is not initialized.",
        )
    return registry


def get_browser_manager(request: Request) -> BrowserSessionManager:
    manager = getattr(request.app.state, "browser_manager", None)
    if manager is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Browser manager is not initialized.",
        )
    return manager


def get_integration_registry(request: Request) -> IntegrationRegistry:
    registry = getattr(request.app.state, "integration_registry", None)
    if registry is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Integration registry is not initialized.",
        )
    return registry


def get_attachment_service(request: Request) -> AttachmentService:
    service = getattr(request.app.state, "attachment_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Attachment service is not initialized.",
        )
    return service