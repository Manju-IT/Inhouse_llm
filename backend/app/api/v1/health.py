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
    runner = getattr(request.app.state, "task_runner", None)
    runner_task = getattr(runner, "_loop_task", None)
    desktop = getattr(request.app.state, "desktop_manager", None)
    # Optional OCR detection must never take down backend health.
    try:
        ocr_available, ocr_reason = desktop.visual_availability() if desktop and hasattr(desktop, "visual_availability") else (False, "Desktop manager is not initialized.")
    except Exception:
        ocr_available, ocr_reason = False, "OCR dependency detection failed; run the diagnostic."
    try:
        visual_ready, visual_reason = desktop.visual_action_availability() if desktop and hasattr(desktop, "visual_action_availability") else (False, "Desktop manager is not initialized.")
    except Exception:
        visual_ready, visual_reason = False, "Visual action dependency detection failed."
    try:
        helpers_ready, helpers_reason = desktop.local_helpers.availability() if desktop and desktop.feature_enabled() else (False, "Desktop automation is disabled or not initialized.")
    except Exception:
        helpers_ready, helpers_reason = False, "Native desktop helper detection failed."
    return {
        "desktop_helpers_available": helpers_ready,
        "desktop_helpers_reason": helpers_reason,
        "desktop_scripts_required": False,
        "desktop_visual_actions_enabled": settings.desktop_visual_actions_enabled,
        "desktop_visual_actions_available": visual_ready,
        "desktop_visual_actions_reason": visual_reason,
        "status": "ok",
        "task_runner_active": runner_task is not None and not runner_task.done(),
        "name": settings.app_name,
        "version": settings.app_version,
        "agent_build": "phase12-composed-mail-20261218",
        "desktop_focus_wait_seconds": settings.desktop_focus_wait_seconds,
        "desktop_ocr_enabled": settings.desktop_ocr_enabled,
        "desktop_ocr_auto_fallback": settings.desktop_ocr_auto_fallback,
        "desktop_ocr_available": ocr_available,
        "desktop_ocr_reason": ocr_reason,
        "desktop_ocr_language": settings.desktop_ocr_language,
        "desktop_enabled": settings.enable_desktop_automation,
        "desktop_manager_initialized": getattr(request.app.state, "desktop_manager", None) is not None,
        "environment": settings.environment,
        "started_at": datetime.fromtimestamp(started_at, tz=timezone.utc).isoformat(),
        "uptime_seconds": round(now.timestamp() - started_at, 3),
        "now": now.isoformat(),
    }