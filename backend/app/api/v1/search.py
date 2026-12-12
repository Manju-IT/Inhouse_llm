"""Search API."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ..deps import get_provider_registry, get_search_service
from ...schemas.search import (
    SearchProviderStatusList,
    SearchRequest,
    SearchResults,
)
from ...search.providers.registry import ProviderRegistry
from ...search.service import SearchService


router = APIRouter()


@router.post(
    "/search",
    response_model=SearchResults,
    summary="Search indexed files (filename, content, or mixed)",
)
async def search(
    payload: SearchRequest,
    service: SearchService = Depends(get_search_service),
) -> SearchResults:
    return await service.search(payload)


@router.get(
    "/search/providers",
    response_model=SearchProviderStatusList,
    summary="Search provider availability",
)
async def providers(
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> SearchProviderStatusList:
    report = registry.availability_report()
    return SearchProviderStatusList(
        preferred=report["preferred"],
        providers=report["providers"],
    )