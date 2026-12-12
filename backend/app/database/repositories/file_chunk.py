"""Repository for :class:`~app.database.models.file_chunk.FileChunk`."""

from __future__ import annotations

from typing import Iterable

from sqlalchemy import delete, select

from .base import BaseRepository
from ..models import FileChunk


class FileChunkRepository(BaseRepository[FileChunk]):
    model = FileChunk

    async def list_for_file(self, file_id: int) -> list[FileChunk]:
        stmt = (
            select(FileChunk)
            .where(FileChunk.file_id == file_id)
            .order_by(FileChunk.chunk_index.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def bulk_insert(self, file_id: int, chunks: Iterable[dict]) -> int:
        count = 0
        for entry in chunks:
            self.session.add(
                FileChunk(
                    file_id=file_id,
                    chunk_index=entry["chunk_index"],
                    text=entry["text"],
                    location_label=entry.get("location_label"),
                    char_start=entry.get("char_start", 0),
                    char_end=entry.get("char_end", 0),
                    token_estimate=entry.get("token_estimate", 0),
                )
            )
            count += 1
        await self.session.flush()
        return count

    async def delete_for_file(self, file_id: int) -> int:
        result = await self.session.execute(
            delete(FileChunk).where(FileChunk.file_id == file_id)
        )
        await self.session.flush()
        return int(result.rowcount or 0)