"""Repository for :class:`~app.database.models.chunk_embedding.ChunkEmbedding`."""

from __future__ import annotations

import struct
from typing import Iterator

from sqlalchemy import delete, func, select

from .base import BaseRepository
from ..models import ChunkEmbedding


def pack_vector(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def unpack_vector(data: bytes) -> list[float]:
    n = len(data) // 4
    return list(struct.unpack(f"<{n}f", data))


class ChunkEmbeddingRepository(BaseRepository[ChunkEmbedding]):
    model = ChunkEmbedding

    async def count_for_model(self, model: str) -> int:
        stmt = select(func.count(ChunkEmbedding.id)).where(
            ChunkEmbedding.model == model
        )
        result = await self.session.scalar(stmt)
        return int(result or 0)

    async def list_for_model(
        self, model: str, *, limit: int = 1_000_000, offset: int = 0
    ) -> list[ChunkEmbedding]:
        stmt = (
            select(ChunkEmbedding)
            .where(ChunkEmbedding.model == model)
            .order_by(ChunkEmbedding.id.asc())
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def iter_for_model(
        self, model: str, *, batch_size: int = 500
    ) -> Iterator[list[ChunkEmbedding]]:
        """Yield batches of rows. Not a true async iterator; callers must
        await between batches. Kept as a method for symmetry with the rest
        of the repository pattern."""
        offset = 0
        while True:
            batch = await self.list_for_model(
                model, limit=batch_size, offset=offset
            )
            if not batch:
                return
            yield batch
            offset += len(batch)

    async def upsert(
        self, *, chunk_id: int, model: str, vector: list[float]
    ) -> ChunkEmbedding:
        stmt = select(ChunkEmbedding).where(ChunkEmbedding.chunk_id == chunk_id)
        result = await self.session.execute(stmt)
        row = result.scalar_one_or_none()
        packed = pack_vector(vector)
        if row is None:
            row = ChunkEmbedding(
                chunk_id=chunk_id,
                model=model,
                dimension=len(vector),
                vector=packed,
            )
            self.session.add(row)
        else:
            row.model = model
            row.dimension = len(vector)
            row.vector = packed
        await self.session.flush()
        return row

    async def delete_for_chunk(self, chunk_id: int) -> int:
        result = await self.session.execute(
            delete(ChunkEmbedding).where(ChunkEmbedding.chunk_id == chunk_id)
        )
        await self.session.flush()
        return int(result.rowcount or 0)

    async def delete_for_model(self, model: str) -> int:
        result = await self.session.execute(
            delete(ChunkEmbedding).where(ChunkEmbedding.model == model)
        )
        await self.session.flush()
        return int(result.rowcount or 0)