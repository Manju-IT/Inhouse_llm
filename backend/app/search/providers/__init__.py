"""Filename search providers.

Each provider implements :class:`SearchProvider` and returns an async
iterator of :class:`SearchHit`. Providers are optional: the registry
reports availability truthfully and the service falls back gracefully.
"""

from __future__ import annotations

from .base import SearchCancelToken, SearchHit, SearchProvider
from .everything import EverythingProvider
from .python_native import PythonNativeProvider
from .registry import ProviderRegistry


__all__ = [
    "EverythingProvider",
    "ProviderRegistry",
    "PythonNativeProvider",
    "SearchCancelToken",
    "SearchHit",
    "SearchProvider",
]