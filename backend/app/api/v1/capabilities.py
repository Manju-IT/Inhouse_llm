"""Runtime capability endpoint.

Reports feature flags, integration availability, live provider status
(when known), and database initialization state. Every boolean that
depends on runtime observation is reported as ``null`` until the
observation has been made — never as a fabricated ``true``.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Request

from ...llm.manager import LLMManager


router = APIRouter()


async def _llm_snapshot(manager: LLMManager | None, base_url: str) -> dict:
    snapshot = {
        "provider": "ollama",
        "base_url": base_url,
        "reachable": None,
        "version": None,
        "default_model": None,
        "models_cached": 0,
        "last_checked_at": None,
        "active_inference": 0,
        "concurrency_limit": 1,
    }
    if manager is None:
        return snapshot

    status = manager.last_known_status("ollama")
    if status is None:
        try:
            status = await manager.check_status("ollama")
        except Exception:
            status = None
    if status is not None:
        snapshot["reachable"] = status.reachable
        snapshot["version"] = status.version
        snapshot["last_checked_at"] = datetime.now(timezone.utc).isoformat()

    models = manager.last_models("ollama") or []
    snapshot["models_cached"] = len(models)

    runtime = manager.runtime_info()
    snapshot["active_inference"] = runtime.get("active_inference", {}).get(
        "ollama", 0
    )
    snapshot["concurrency_limit"] = runtime.get("concurrency_limit", {}).get(
        "ollama", 1
    )

    if models:
        for model in models:
            if model.capabilities.text_generation is True:
                snapshot["default_model"] = model.name
                break
        if snapshot["default_model"] is None:
            snapshot["default_model"] = models[0].name

    return snapshot


@router.get("/capabilities", summary="Runtime capabilities")
async def capabilities(request: Request) -> dict:
    settings = request.app.state.settings
    engine = getattr(request.app.state, "db_engine", None)
    manager: LLMManager | None = getattr(request.app.state, "llm_manager", None)
    return {
        "features": {
            "browser_automation": settings.enable_browser_automation,
            "desktop_automation": settings.enable_desktop_automation,
            "voice": settings.enable_voice,
            "semantic_search": settings.enable_semantic_search,
        },
        "integrations": {
            "gmail": False,
            "outlook": False,
            "google_drive": False,
            "calendar": False,
        },
        "llm": await _llm_snapshot(manager, settings.ollama_base_url),
        "database": {
            "engine": "sqlite",
            "path": str(settings.database_path),
            "initialized": engine is not None,
        },
        "execution_bounds": {
            "max_concurrent_tasks": settings.max_concurrent_tasks,
            "max_tool_iterations": settings.max_tool_iterations,
            "max_execution_seconds": settings.max_execution_seconds,
            "tool_timeout_seconds": settings.tool_timeout_seconds,
        },
    }