"""Health endpoint.

Returns the current process liveness plus a monotonic timestamp indicating
when the backend started. Safe to poll from the frontend status indicator.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Request


router = APIRouter()


@router.get("/health", summary="Backend liveness")
async def health(request: Request) -> dict:
    settings = request.app.state.settings
    started_at = request.app.state.started_at
    now = datetime.now(timezone.utc)
    return {
        "status": "ok",
        "name": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
        "started_at": datetime.fromtimestamp(started_at, tz=timezone.utc).isoformat(),
        "uptime_seconds": round(now.timestamp() - started_at, 3),
        "now": now.isoformat(),
    }