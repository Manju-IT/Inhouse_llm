"""Recent files tool."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from ...database.enums import IndexStatus, RiskLevel
from ...database.models import IndexedFile
from ...tools.base import SideEffectKind, Tool, ToolContext
from ._helpers import iso


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    within_days: int = Field(default=7, ge=1, le=3650)
    limit: int = Field(default=20, ge=1, le=200)


class _Item(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    filename: str
    file_kind: str
    document_kind: str
    size_bytes: int
    modified_at: str | None


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    within_days: int
    results: list[_Item]
    total: int


class RecentFilesTool(Tool):
    id = "filesystem.recent_files"
    name = "List recent files"
    description = (
        "List the most recently modified indexed files. Useful for "
        'objectives like "open the last Excel document I modified".'
    )
    category = "filesystem"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 15.0
    input_schema = _Input  # type: ignore[assignment]
    output_schema = _Output  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _Input, context: ToolContext
    ) -> _Output:
        cutoff = datetime.now(timezone.utc).timestamp() - (
            arguments.within_days * 86400
        )
        cutoff_dt = datetime.fromtimestamp(cutoff, tz=timezone.utc)

        async with context.session_factory() as session:  # type: ignore[union-attr]
            stmt = (
                select(IndexedFile)
                .where(
                    IndexedFile.status == IndexStatus.INDEXED.value,
                    IndexedFile.modified_at.is_not(None),
                    IndexedFile.modified_at >= cutoff_dt,
                )
                .order_by(IndexedFile.modified_at.desc())
                .limit(arguments.limit)
            )
            rows = list((await session.execute(stmt)).scalars().all())

        return _Output(
            within_days=arguments.within_days,
            results=[
                _Item(
                    path=row.path,
                    filename=row.filename,
                    file_kind=row.file_kind,
                    document_kind=row.document_kind,
                    size_bytes=row.size_bytes,
                    modified_at=iso(row.modified_at),
                )
                for row in rows
            ],
            total=len(rows),
        )