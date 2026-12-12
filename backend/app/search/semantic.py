"""Optional semantic search over chunk embeddings.

Two operations:

- :func:`embed_chunks` — fill ``chunk_embeddings`` for indexed chunks
  that do not yet have an embedding for the current model.
- :func:`search_semantic` — embed a query and rank chunks by cosine.

Both require a resolvable embedding model. If none is configured or the
provider is unreachable, both return gracefully (empty / no-op) with a
clear reason. Semantic search is opt-in via ``enable_semantic_search``.

Storage: vectors are packed float32. We do not require numpy; when it is
available, cosine over a batch is vectorized and much faster. Without
numpy, pure Python works but is slower on large indexes. This is
documented; users who care should install numpy (it is a common
transitive dependency of other ML packages but we do not require it).
"""

from __future__ import annotations

import logging
import math
import struct
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..database.models import ChunkEmbedding, FileChunk, IndexedFile
from ..database.repositories import ChunkEmbeddingRepository, ModelRepository
from ..llm.contracts import EmbeddingRequest
from ..llm.errors import ProviderError
from ..llm.manager import LLMManager
from .providers.base import SearchCancelToken, SearchFilters


logger = logging.getLogger(__name__)


try:  # pragma: no cover - optional
    import numpy as _np  # type: ignore
    _HAS_NUMPY = True
except ImportError:  # pragma: no cover - default path
    _np = None
    _HAS_NUMPY = False


@dataclass
class SemanticHit:
    file_id: int
    chunk_id: int
    path: str
    filename: str
    extension: str
    size_bytes: int
    modified_at: datetime | None
    file_kind: str
    document_kind: str
    location_label: str | None
    cosine: float
    snippet: str


# --- Model resolution --------------------------------------------------


async def resolve_embedding_model(
    *, manager: LLMManager, session: AsyncSession, settings: Settings
) -> str | None:
    """Return a usable embedding model name, or ``None``.

    Order: settings.embedding_model → ModelPreference.embedding_model →
    first installed model whose capabilities.embeddings == True.
    """
    if settings.embedding_model:
        return settings.embedding_model
    prefs = await ModelRepository(session).get_preferences("ollama")
    if prefs and prefs.embedding_model:
        return prefs.embedding_model
    try:
        models = await manager.list_models(refresh=False)
    except ProviderError:
        return None
    for model in models:
        if model.capabilities.embeddings is True:
            return model.name
    return None


# --- Embedding pass ----------------------------------------------------


async def embed_chunks(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    manager: LLMManager,
    model: str,
    batch_size: int,
    max_chars_per_chunk: int,
    cancel: SearchCancelToken | None = None,
    max_chunks: int | None = None,
) -> dict:
    """Embed chunks that do not yet have an embedding for ``model``.

    Returns a small stats dict.
    """
    stats = {"processed": 0, "written": 0, "failed": 0, "skipped": 0}
    offset = 0
    while True:
        if cancel is not None and cancel.is_cancelled():
            return stats
        async with session_factory() as session:
            # Select chunks that do not yet have an embedding for this model.
            subq = (
                select(ChunkEmbedding.chunk_id).where(
                    ChunkEmbedding.model == model
                )
            )
            stmt = (
                select(FileChunk)
                .where(FileChunk.id.notin_(subq))
                .order_by(FileChunk.id.asc())
                .offset(offset)
                .limit(batch_size)
            )
            result = await session.execute(stmt)
            chunks = list(result.scalars().all())
            if not chunks:
                return stats

            # Prepare inputs; truncate to max_chars_per_chunk.
            inputs = [
                (c.text or "")[:max_chars_per_chunk]
                for c in chunks
            ]
            if not any(inputs):
                offset += len(chunks)
                stats["skipped"] += len(chunks)
                continue

            try:
                response = await manager.embed(
                    EmbeddingRequest(model=model, inputs=inputs)
                )
            except ProviderError as exc:
                logger.warning(
                    "semantic.embed_failed",
                    extra={"error": exc.code, "message": exc.message},
                )
                stats["failed"] += len(chunks)
                return stats

            repo = ChunkEmbeddingRepository(session)
            for chunk, vector in zip(chunks, response.vectors):
                if len(vector) == 0:
                    stats["failed"] += 1
                    continue
                await repo.upsert(
                    chunk_id=chunk.id, model=model, vector=vector
                )
                stats["written"] += 1
            await session.commit()
            stats["processed"] += len(chunks)
            if max_chunks is not None and stats["processed"] >= max_chunks:
                return stats

            offset += len(chunks)


# --- Search ------------------------------------------------------------


async def search_semantic(
    *,
    session: AsyncSession,
    manager: LLMManager,
    model: str,
    query: str,
    filters: SearchFilters,
    top_k: int,
    cancel: SearchCancelToken | None = None,
) -> list[SemanticHit]:
    if cancel is not None and cancel.is_cancelled():
        return []

    # Embed the query.
    try:
        response = await manager.embed(
            EmbeddingRequest(model=model, inputs=[query])
        )
    except ProviderError as exc:
        logger.info(
            "semantic.query_embed_failed",
            extra={"error": exc.code},
        )
        return []
    if not response.vectors or not response.vectors[0]:
        return []
    query_vec = response.vectors[0]

    # Load candidate embeddings. We bound by the total count; for a
    # typical personal index (<100K chunks) this fits comfortably.
    stmt = select(ChunkEmbedding).where(
        ChunkEmbedding.model == model,
        ChunkEmbedding.dimension == len(query_vec),
    )
    result = await session.execute(stmt)
    embeddings = list(result.scalars().all())
    if not embeddings:
        return []

    chunk_ids = [e.chunk_id for e in embeddings]
    # Load chunk metadata + file metadata for filtering.
    stmt2 = (
        select(FileChunk, IndexedFile)
        .join(IndexedFile, IndexedFile.id == FileChunk.file_id)
        .where(FileChunk.id.in_(chunk_ids))
        .where(IndexedFile.status == "indexed")
    )
    if filters.file_kinds is not None:
        stmt2 = stmt2.where(IndexedFile.file_kind.in_(filters.file_kinds))
    if filters.document_kinds is not None:
        stmt2 = stmt2.where(
            IndexedFile.document_kind.in_(filters.document_kinds)
        )
    if filters.extensions is not None:
        stmt2 = stmt2.where(
            IndexedFile.extension.in_(
                tuple(e.lower() for e in filters.extensions)
            )
        )
    if filters.search_root_ids is not None:
        stmt2 = stmt2.where(
            IndexedFile.search_root_id.in_(filters.search_root_ids)
        )
    if filters.modified_after is not None:
        stmt2 = stmt2.where(IndexedFile.modified_at >= filters.modified_after)
    if filters.modified_before is not None:
        stmt2 = stmt2.where(IndexedFile.modified_at <= filters.modified_before)
    if filters.min_size_bytes is not None:
        stmt2 = stmt2.where(IndexedFile.size_bytes >= filters.min_size_bytes)
    if filters.max_size_bytes is not None:
        stmt2 = stmt2.where(IndexedFile.size_bytes <= filters.max_size_bytes)

    rows = (await session.execute(stmt2)).all()
    if not rows:
        return []
    meta_by_chunk = {chunk.id: (chunk, f) for chunk, f in rows}
    allowed_chunk_ids = set(meta_by_chunk.keys())

    # Compute cosine for allowed chunks only.
    if _HAS_NUMPY:  # pragma: no cover - vectorized path
        q = _np.array(query_vec, dtype="float32")
        q_norm = float(_np.linalg.norm(q))
        if q_norm == 0.0:
            return []
        scored: list[tuple[float, ChunkEmbedding]] = []
        for emb in embeddings:
            if cancel is not None and cancel.is_cancelled():
                break
            if emb.chunk_id not in allowed_chunk_ids:
                continue
            arr = _np.frombuffer(emb.vector, dtype="<f4")
            if arr.shape[0] != q.shape[0]:
                continue
            n = float(_np.linalg.norm(arr))
            if n == 0.0:
                continue
            cos = float(_np.dot(q, arr) / (q_norm * n))
            scored.append((cos, emb))
    else:  # pragma: no cover - pure-Python path
        q_norm = math.sqrt(sum(v * v for v in query_vec))
        if q_norm == 0.0:
            return []
        scored = []
        for emb in embeddings:
            if cancel is not None and cancel.is_cancelled():
                break
            if emb.chunk_id not in allowed_chunk_ids:
                continue
            vec = struct.unpack(
                f"<{emb.dimension}f", emb.vector
            )
            n = math.sqrt(sum(v * v for v in vec))
            if n == 0.0:
                continue
            dot = sum(a * b for a, b in zip(query_vec, vec))
            scored.append((dot / (q_norm * n), emb))

    scored.sort(key=lambda pair: -pair[0])
    top = scored[:top_k]

    hits: list[SemanticHit] = []
    for cos, emb in top:
        chunk, file_row = meta_by_chunk[emb.chunk_id]
        hits.append(
            SemanticHit(
                file_id=file_row.id,
                chunk_id=chunk.id,
                path=file_row.path,
                filename=file_row.filename,
                extension=file_row.extension,
                size_bytes=file_row.size_bytes,
                modified_at=file_row.modified_at,
                file_kind=file_row.file_kind,
                document_kind=file_row.document_kind,
                location_label=chunk.location_label,
                cosine=cos,
                snippet=_snippet_for(chunk.text or "", query),
            )
        )
    return hits


def _snippet_for(text: str, query: str, *, chars: int = 200) -> str:
    """Naive snippet: prefer a window around the first query token."""
    text = text or ""
    if not text:
        return ""
    q_lower = query.lower().strip()
    if q_lower:
        first = q_lower.split()[0]
        idx = text.lower().find(first)
        if idx >= 0:
            start = max(0, idx - chars // 2)
            end = min(len(text), start + chars)
            snippet = text[start:end].strip()
            return ("…" if start > 0 else "") + snippet + (
                "…" if end < len(text) else ""
            )
    return text[:chars].strip()