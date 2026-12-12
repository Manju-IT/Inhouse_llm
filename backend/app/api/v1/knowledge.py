"""Knowledge / index management API.

Read endpoints require no token; state-changing endpoints (start/cancel)
require it. The index never runs more than one pass at a time; starting
a second pass while one is running returns the running pass.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db, get_index_service, get_settings_dep, require_session_token
from ...config import Settings
from ...database.repositories import IndexRunRepository
from ...indexing.service import IndexService
from ...schemas.knowledge import (
    IndexCancelResponse,
    IndexRunList,
    IndexRunRead,
    IndexStartRequest,
    IndexSummary,
    SupportedFormats,
)


router = APIRouter(prefix="/knowledge")


def _run_to_read(run) -> IndexRunRead:
    return IndexRunRead.model_validate(run)


@router.get(
    "/summary",
    response_model=IndexSummary,
    summary="Index summary",
)
async def get_summary(
    service: IndexService = Depends(get_index_service),
    settings: Settings = Depends(get_settings_dep),
) -> IndexSummary:
    summary = await service.summary()
    return IndexSummary(
        total_files=summary.total_files,
        by_status=summary.by_status,
        total_chunks=summary.total_chunks,
        total_bytes=summary.total_bytes,
        search_root_count=summary.search_root_count,
        indexing_enabled=settings.indexing_enabled,
        watch_enabled=settings.watch_enabled,
    )


@router.get(
    "/status",
    summary="Current index status",
)
async def get_status(
    service: IndexService = Depends(get_index_service),
) -> dict:
    current = await service.current_run()
    latest = await service.latest_run()
    return {
        "running": current is not None,
        "current_run": _run_to_read(current) if current is not None else None,
        "latest_run": _run_to_read(latest) if latest is not None else None,
        "is_active": service.is_running(),
    }


@router.get(
    "/runs",
    response_model=IndexRunList,
    summary="List recent index runs",
)
async def list_runs(
    limit: int = Query(default=20, ge=1, le=200),
    service: IndexService = Depends(get_index_service),
) -> IndexRunList:
    runs = await service.list_recent_runs(limit=limit)
    return IndexRunList(
        items=[_run_to_read(r) for r in runs],
        total=len(runs),
    )


@router.post(
    "/index",
    response_model=IndexRunRead,
    summary="Start an indexing pass",
    dependencies=[Depends(require_session_token)],
)
async def start_index(
    payload: IndexStartRequest,
    service: IndexService = Depends(get_index_service),
) -> IndexRunRead:
    started = service.start_background(
        search_root_ids=payload.search_root_ids, rebuild=payload.rebuild
    )
    if not started:
        current = await service.current_run()
        if current is not None:
            return _run_to_read(current)
    # Give the background task one tick to create the run row.
    import asyncio as _asyncio

    await _asyncio.sleep(0.05)
    current = await service.current_run()
    if current is None:
        latest = await service.latest_run()
        if latest is None:
            raise RuntimeError("Indexer did not create a run record.")
        return _run_to_read(latest)
    return _run_to_read(current)


@router.post(
    "/index/cancel",
    response_model=IndexCancelResponse,
    summary="Cancel the currently running indexing pass",
    dependencies=[Depends(require_session_token)],
)
async def cancel_index(
    service: IndexService = Depends(get_index_service),
    session: AsyncSession = Depends(get_db),
) -> IndexCancelResponse:
    current = await service.current_run()
    if current is None:
        return IndexCancelResponse(cancelled=False, run_id=None)
    cancelled = await service.request_cancel_run(current.id)
    return IndexCancelResponse(cancelled=cancelled, run_id=current.id)


@router.get(
    "/formats",
    response_model=SupportedFormats,
    summary="Supported document and file formats",
)
async def get_formats(
    service: IndexService = Depends(get_index_service),
) -> SupportedFormats:
    report = service.supported_formats()
    return SupportedFormats(
        document_kinds=report["document_kinds"],
        file_kinds=report["file_kinds"],
    )