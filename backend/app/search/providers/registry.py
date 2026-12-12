"""Provider registry.

Holds one instance of each provider. Chooses the active provider from
``Settings.search_provider`` (``auto``, ``python``, or ``everything``)
with availability checks. Reports status for the API.
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ...config import Settings
from ..providers.base import SearchProvider
from ..providers.everything import EverythingProvider
from ..providers.python_native import PythonNativeProvider


logger = logging.getLogger(__name__)


class ProviderRegistry:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self.settings = settings
        self.python = PythonNativeProvider(session_factory=session_factory)
        self.everything = EverythingProvider(settings=settings)
        self._providers: dict[str, SearchProvider] = {
            self.python.name: self.python,
            self.everything.name: self.everything,
        }

    def get(self, name: str) -> SearchProvider | None:
        return self._providers.get(name)

    def select(self) -> SearchProvider:
        preferred = self.settings.search_provider
        if preferred == "python":
            return self.python
        if preferred == "everything":
            available, reason = self.everything.is_available()
            if available:
                return self.everything
            logger.info("everything.unavailable", extra={"reason": reason})
            return self.python
        # auto
        if self.everything.is_available()[0]:
            return self.everything
        return self.python

    def availability_report(self) -> dict:
        providers = []
        for name, provider in self._providers.items():
            available, reason = provider.is_available()
            providers.append(
                {
                    "name": name,
                    "available": available,
                    "reason": reason,
                }
            )
        selected = self.select()
        return {
            "preferred": self.settings.search_provider,
            "selected": selected.name,
            "providers": providers,
        }