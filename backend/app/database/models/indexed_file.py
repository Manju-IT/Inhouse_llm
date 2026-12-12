"""Indexed file model.

One row per file under an indexed search root. ``path`` is the fully
resolved absolute path (symlinks and junctions already followed).
Uniqueness on ``path`` guarantees no duplicate processing across roots
that overlap on disk.

The row records both:
- file-system metadata used for change detection (``file_fingerprint``)
- extraction metadata used for content-level reconciliation
  (``extracted_text_hash``)
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin, utcnow


class IndexedFile(Base, TimestampMixin):
    __tablename__ = "indexed_files"
    __table_args__ = (
        UniqueConstraint("path", name="uq_indexed_files_path"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    search_root_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_roots.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    path: Mapped[str] = mapped_column(String(2000), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    extension: Mapped[str] = mapped_column(String(32), nullable=False, default="", index=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    modified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    file_kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    document_kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)

    file_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    extracted_text_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )

    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", index=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )

    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sheet_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    slide_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    truncated: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default="0"
    )

    last_indexed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )