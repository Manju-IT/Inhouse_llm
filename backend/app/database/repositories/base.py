"""Common repository base class."""

from __future__ import annotations

from typing import Generic, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession

from ..base import Base


T = TypeVar("T", bound=Base)


class BaseRepository(Generic[T]):
    """Minimal CRUD base for a single ORM model bound to one AsyncSession."""

    model: type[T]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, pk: int) -> T | None:
        return await self.session.get(self.model, pk)

    async def add(self, obj: T) -> T:
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def delete(self, obj: T) -> None:
        await self.session.delete(obj)
        await self.session.flush()