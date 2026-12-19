"""Local desktop handoff and fixed diagnostic endpoints.

No arbitrary process execution, keyboard, pointer, or remote control API.
Every endpoint requires the current session token and loopback connection.
"""
from __future__ import annotations

import ipaddress
from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ..deps import require_session_token
from ...desktop.errors import DesktopActionError

router = APIRouter(prefix="/desktop", dependencies=[Depends(require_session_token)])


def _require_local(request: Request):
    try:
        local = request.client is not None and ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        local = False
    if not local:
        raise HTTPException(status_code=403, detail="Desktop helpers are local-only.")


def _manager(request):
    _require_local(request)
    manager = getattr(request.app.state, "desktop_manager", None)
    if not manager or not manager.feature_enabled():
        raise HTTPException(status_code=503, detail="Desktop automation is disabled or not initialized.")
    return manager


@router.get("/focus")
async def focus_status(request: Request, response: Response) -> dict:
    _require_local(request)
    response.headers["Cache-Control"] = "no-store"
    manager = getattr(request.app.state, "desktop_manager", None)
    available = bool(manager and manager.feature_enabled() and manager.focus.seconds > 0)
    return {
        "protocol": 1,
        "available": available,
        "emergency_stop": bool(manager and manager.safety.is_active()),
        "request": manager.focus.snapshot() if available else None,
    }


@router.post("/diagnostics/probe")
async def open_probe(request: Request) -> dict:
    manager = _manager(request)
    try:
        window, launched = await manager.ensure_visual_probe()
    except DesktopActionError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc
    return {"title": window.title, "launched": launched, "handle": window.handle,
            "message": "The verified visual test window is available. Use Agent mode to request a visual click."}


@router.post("/diagnostics/companion")
async def open_companion(request: Request) -> dict:
    manager = _manager(request)
    # ASGI server address, not the user-controllable Host header.
    server = request.scope.get("server")
    port = server[1] if server and isinstance(server[1], int) and server[1] > 0 else manager.settings.port
    try:
        window, launched = await manager.open_optional_companion(port)
    except DesktopActionError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc
    return {"title": window.title, "launched": launched, "handle": window.handle,
            "message": "The optional companion is ready. Select it on the taskbar if needed; click its activation button only for the pending handoff."}


@router.post("/diagnostics/ocr")
async def ocr_diagnostic(request: Request) -> dict:
    manager = _manager(request)
    return await manager.run_ocr_diagnostic()
