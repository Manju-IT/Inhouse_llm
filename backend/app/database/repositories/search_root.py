"""Repository for :class:`~app.database.models.search_root.SearchRoot`."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from .base import BaseRepository
from ..models import SearchRoot


class SearchRootRepository(BaseRepository[SearchRoot]):
    model = SearchRoot

    async def list_enabled(self) -> list[SearchRoot]:
        stmt = (
            select(SearchRoot)
            .where(SearchRoot.enabled.is_(True))
            .order_by(SearchRoot.priority.desc(), SearchRoot.path.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_all_sorted(self) -> list[SearchRoot]:
        stmt = select(SearchRoot).order_by(
            SearchRoot.priority.desc(), SearchRoot.path.asc()
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_path(self, path: Path | str) -> SearchRoot | None:
        normalized = str(path)
        stmt = select(SearchRoot).where(SearchRoot.path == normalized)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert_default(self, path: Path, *, label: str | None = None) -> SearchRoot:
        existing = await self.get_by_path(path)
        if existing is not None:
            return existing
        root = SearchRoot(
            path=str(path),
            label=label or Path(path).name or str(path),
            enabled=True,
            recursive=True,
            follow_symlinks=False,
            include_hidden=False,
            priority=0,
        )
        self.session.add(root)
        await self.session.flush()
        return root