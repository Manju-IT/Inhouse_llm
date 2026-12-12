"""Chunk of extracted text belonging to an :class:`IndexedFile`.

Chunks are the unit of full-text and semantic retrieval. Every chunk has
a human-usable ``location_label`` (page, sheet range, slide, line range)
so results can be shown with provenance even when the whole file is not
returned.

The FTS5 virtual table (``file_chunks_fts``) is created in the Phase 4
migration as an external-content table with three triggers that keep it
in sync with inserts/deletes/updates on ``file_chunks``. Chunk rows are
the single source of truth; no application code writes to the FTS5
table directly.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, utcnow


class FileChunk(Base):
    __tablename__ = "file_chunks"
    __table_args__ = (
        UniqueConstraint("file_id", "chunk_index", name="uq_file_chunks_file_chunk"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    file_id: Mapped[int] = mapped_column(
        ForeignKey("indexed_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    location_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    token_estimate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        default=utcnow, nullable=False, index=True
    )