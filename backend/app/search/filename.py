"""Filename search.

Wraps a :class:`SearchProvider` and its results. The provider does the
query; this module applies consistent post-processing:

- Fall back to the Python-native provider when the selected provider
  returns zero results and the mode is ``auto``.
- Deduplicate by path (Some providers can return the same path twice
  when it matches multiple filters).
"""

from __future__ import annotations

from typing import AsyncIterator

from .providers.base import (
    SearchCancelToken,
    SearchFilters,
    SearchHit,
    SearchProvider,
)
from .providers.registry import ProviderRegistry


async def search_filename(
    *,
    query: str,
    filters: SearchFilters,
    limit: int,
    registry: ProviderRegistry,
    cancel: SearchCancelToken | None = None,
) -> list[SearchHit]:
    provider = registry.select()
    hits = await _collect(provider, query, filters, limit, cancel)
    if hits or provider.name == registry.python.name:
        return _dedupe(hits)

    # Fallback: provider returned nothing but was not the Python baseline.
    # Only fall back when the caller asked for auto-selection.
    if registry.settings.search_provider == "auto":
        hits = await _collect(
            registry.python, query, filters, limit, cancel
        )
    return _dedupe(hits)


async def _collect(
    provider: SearchProvider,
    query: str,
    filters: SearchFilters,
    limit: int,
    cancel: SearchCancelToken | None,
) -> list[SearchHit]:
    results: list[SearchHit] = []
    async for hit in provider.search(
        query=query, filters=filters, limit=limit, cancel=cancel
    ):
        if cancel is not None and cancel.is_cancelled():
            break
        results.append(hit)
    return results


def _dedupe(hits: list[SearchHit]) -> list[SearchHit]:
    seen: set[str] = set()
    out: list[SearchHit] = []
    for hit in hits:
        if hit.path in seen:
            continue
        seen.add(hit.path)
        out.append(hit)
    return out