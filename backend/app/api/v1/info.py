"""Application information endpoint.

Exposes the identity, environment, and file-system locations of the running
backend so the frontend can display accurate state. No secrets are returned.
"""

from __future__ import annotations

from fastapi import APIRouter, Request


router = APIRouter()


@router.get("/info", summary="Application metadata")
async def info(request: Request) -> dict:
    settings = request.app.state.settings
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
        "data_dir": str(settings.data_dir),
        "database_path": str(settings.database_path),
        "storage_dir": str(settings.storage_dir),
        "logs_dir": str(settings.logs_dir),
        "approved_roots": [str(p) for p in settings.approved_roots],
        "host": settings.host,
        "port": settings.port,
        "allowed_origins": list(settings.allowed_origins),
    }