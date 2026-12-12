"""Session endpoint.

Returns the per-run token that state-changing requests must echo in the
``X-PersonalOS-Token`` header. The token is a plain random identifier
regenerated on every backend start.

This endpoint is only readable from origins on the configured allow-list
(enforced by CORS on the browser side, and by the origin-guard middleware
for state-changing requests). It does not expose any credential or user
identity.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Request


router = APIRouter()


@router.get("/session", summary="Per-run session token")
async def session(request: Request) -> dict:
    settings = request.app.state.settings
    return {
        "token": request.app.state.run_token,
        "issued_at": datetime.fromtimestamp(
            request.app.state.started_at, tz=timezone.utc
        ).isoformat(),
        "environment": settings.environment,
    }