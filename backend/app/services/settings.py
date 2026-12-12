"""User settings service.

Merges persisted overrides with compiled defaults. Defaults live here (not
in :mod:`app.config`) because they are user preferences, not environment
configuration.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..database.repositories import SettingsRepository


DEFAULTS: dict[str, Any] = {
    "theme": "system",
    "active_model": None,
    "temperature": 0.7,
    "context_length": 4096,
    "selected_search_scopes": [],
}


class SettingsService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = SettingsRepository(session)

    async def get_all(self) -> dict[str, Any]:
        stored = await self.repo.list_values()
        merged: dict[str, Any] = dict(DEFAULTS)
        for key, value in stored.items():
            if key in DEFAULTS:
                merged[key] = value
        return merged

    async def update(self, changes: dict[str, Any]) -> dict[str, Any]:
        for key, value in changes.items():
            if key in DEFAULTS:
                await self.repo.set_value(key, value)
        return await self.get_all()

    async def reset(self) -> dict[str, Any]:
        for key in list(DEFAULTS.keys()):
            await self.repo.delete_value(key)
        return await self.get_all()