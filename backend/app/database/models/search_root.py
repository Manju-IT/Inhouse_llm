"""Search root model.

A :class:`SearchRoot` is a directory the user has explicitly added to
the index. It is a *subset* of :attr:`app.config.Settings.approved_roots`,
which remains the absolute filesystem security boundary. If no
SearchRoot rows exist, the indexer auto-populates from
``approved_roots`` on first run.

Removing a SearchRoot cascades to the files and chunks that were indexed
under it (``indexed_files.search_root_id`` FK with ``ON DELETE CASCADE``).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class SearchRoot(Base, TimestampMixin):
    __tablename__ = "search_roots"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    path: Mapped[str] = mapped_column(
        String(2000), nullable=False, unique=True, index=True
    )
    label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, index=True
    )
    recursive: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    follow_symlinks: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    include_hidden: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    include_extensions: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True
    )
    exclude_directories: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True
    )
    exclude_extensions: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True
    )
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)