"""Repository for runtime setting overrides.

Unlike the other repositories, this one does not extend ``BaseRepository``
because its primary key is a string and its API is about JSON values.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import SettingOverride


class SettingsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_value(self, key: str) -> Any:
        stmt = select(SettingOverride).where(SettingOverride.key == key)
        result = await self.session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None
        try:
            return json.loads(row.value_json)
        except (TypeError, ValueError):
            return None

    async def set_value(self, key: str, value: Any) -> SettingOverride:
        stmt = select(SettingOverride).where(SettingOverride.key == key)
        result = await self.session.execute(stmt)
        row = result.scalar_one_or_none()
        serialized = json.dumps(value, ensure_ascii=False)
        if row is None:
            row = SettingOverride(key=key, value_json=serialized)
            self.session.add(row)
        else:
            row.value_json = serialized
        await self.session.flush()
        return row

    async def list_values(self) -> dict[str, Any]:
        stmt = select(SettingOverride)
        result = await self.session.execute(stmt)
        output: dict[str, Any] = {}
        for row in result.scalars().all():
            try:
                output[row.key] = json.loads(row.value_json)
            except (TypeError, ValueError):
                output[row.key] = None
        return output

    async def delete_value(self, key: str) -> bool:
        stmt = select(SettingOverride).where(SettingOverride.key == key)
        result = await self.session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return False
        await self.session.delete(row)
        await self.session.flush()
        return True