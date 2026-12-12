"""Repository for :class:`~app.database.models.indexed_file.IndexedFile`."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select

from .base import BaseRepository
from ..enums import IndexStatus
from ..models import FileChunk, IndexedFile


class IndexedFileRepository(BaseRepository[IndexedFile]):
    model = IndexedFile

    async def get_by_path(self, path: str) -> IndexedFile | None:
        stmt = select(IndexedFile).where(IndexedFile.path == path)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_root(self, root_id: int) -> list[IndexedFile]:
        stmt = (
            select(IndexedFile)
            .where(IndexedFile.search_root_id == root_id)
            .order_by(IndexedFile.path.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def upsert_file(
        self,
        *,
        path: str,
        filename: str,
        extension: str,
        size_bytes: int,
        modified_at: datetime | None,
        file_kind: str,
        document_kind: str,
        search_root_id: int | None,
    ) -> IndexedFile:
        existing = await self.get_by_path(path)
        if existing is None:
            row = IndexedFile(
                path=path,
                filename=filename,
                extension=extension,
                size_bytes=size_bytes,
                modified_at=modified_at,
                file_kind=file_kind,
                document_kind=document_kind,
                search_root_id=search_root_id,
                status=IndexStatus.PENDING.value,
            )
            self.session.add(row)
            await self.session.flush()
            return row
        existing.filename = filename
        existing.extension = extension
        existing.size_bytes = size_bytes
        existing.modified_at = modified_at
        existing.file_kind = file_kind
        existing.document_kind = document_kind
        if search_root_id is not None:
            existing.search_root_id = search_root_id
        await self.session.flush()
        return existing

    async def update_extraction(
        self,
        file_row: IndexedFile,
        *,
        status: IndexStatus,
        extraction_status: str | None = None,
        file_fingerprint: str | None = None,
        extracted_text_hash: str | None = None,
        last_error: str | None = None,
        language: str | None = None,
        page_count: int | None = None,
        sheet_count: int | None = None,
        slide_count: int | None = None,
        chunk_count: int | None = None,
        word_count: int | None = None,
        char_count: int | None = None,
        truncated: bool | None = None,
    ) -> IndexedFile:
        file_row.status = status.value
        if extraction_status is not None:
            file_row.extraction_status = extraction_status
        if file_fingerprint is not None:
            file_row.file_fingerprint = file_fingerprint
        if extracted_text_hash is not None:
            file_row.extracted_text_hash = extracted_text_hash
        if last_error is not None:
            file_row.last_error = last_error
        else:
            file_row.last_error = None
        if language is not None:
            file_row.language = language
        if page_count is not None:
            file_row.page_count = page_count
        if sheet_count is not None:
            file_row.sheet_count = sheet_count
        if slide_count is not None:
            file_row.slide_count = slide_count
        if chunk_count is not None:
            file_row.chunk_count = chunk_count
        if word_count is not None:
            file_row.word_count = word_count
        if char_count is not None:
            file_row.char_count = char_count
        if truncated is not None:
            file_row.truncated = truncated
        file_row.last_indexed_at = datetime.now(timezone.utc)
        await self.session.flush()
        return file_row

    async def delete_chunks(self, file_id: int) -> int:
        result = await self.session.execute(
            delete(FileChunk).where(FileChunk.file_id == file_id)
        )
        await self.session.flush()
        return int(result.rowcount or 0)

    async def mark_deleted(self, file_row: IndexedFile) -> None:
        file_row.status = IndexStatus.DELETED.value
        file_row.last_error = None
        await self.session.flush()

    async def summary(self) -> dict[str, Any]:
        total = await self.session.scalar(
            select(func.count(IndexedFile.id))
        )
        by_status_rows = await self.session.execute(
            select(IndexedFile.status, func.count(IndexedFile.id))
            .group_by(IndexedFile.status)
        )
        by_status = {status: int(count) for status, count in by_status_rows.all()}
        chunk_total = await self.session.scalar(
            select(func.count(FileChunk.id))
        )
        bytes_total = await self.session.scalar(
            select(func.coalesce(func.sum(IndexedFile.size_bytes), 0))
        )
        return {
            "total_files": int(total or 0),
            "by_status": by_status,
            "total_chunks": int(chunk_total or 0),
            "total_bytes": int(bytes_total or 0),
        }

    async def list_recent(
        self, limit: int = 50, *, only_indexed: bool = True
    ) -> list[IndexedFile]:
        stmt = select(IndexedFile)
        if only_indexed:
            stmt = stmt.where(IndexedFile.status == IndexStatus.INDEXED.value)
        stmt = stmt.order_by(
            IndexedFile.modified_at.desc().nullslast(),
            IndexedFile.id.desc(),
        ).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())