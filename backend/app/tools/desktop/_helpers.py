"""Shared helpers for desktop tools."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from ..base import ToolContext, ToolPermanentError, ToolRecoverableError
from ...desktop.errors import (
    DesktopActionError,
    DesktopForegroundError,
    DesktopNotAvailableError,
    DesktopProtectedWindowError,
    DesktopStaleControlError,
    DesktopStoppedError,
    DesktopWindowNotFoundError,
)


if TYPE_CHECKING:  # pragma: no cover
    from ...desktop.manager import DesktopManager


_DISABLED_REASON = (
    "Desktop automation is disabled. Set "
    "PERSONALOS_ENABLE_DESKTOP_AUTOMATION=true in backend/.env and restart."
)


def check_desktop_available(context: ToolContext) -> tuple[bool, str | None]:
    if not context.settings.enable_desktop_automation:
        return False, _DISABLED_REASON
    if context.services.desktop_manager is None:
        return False, "Desktop manager is not initialized."
    return True, None


def require_manager(context: ToolContext) -> "DesktopManager":
    if not context.settings.enable_desktop_automation:
        raise ToolPermanentError(_DISABLED_REASON, code="unavailable")
    mgr = context.services.desktop_manager
    if mgr is None:
        raise ToolPermanentError(
            "Desktop manager is not initialized.", code="unavailable"
        )
    return mgr


def check_uia_available(context: ToolContext) -> tuple[bool, str | None]:
    available, reason = check_desktop_available(context)
    if not available:
        return available, reason
    from ...desktop.uia import is_uia_available  # noqa: PLC0415

    uia_ok, uia_reason = is_uia_available()
    if not uia_ok:
        return False, uia_reason
    return True, None


def check_fallback_available(context: ToolContext) -> tuple[bool, str | None]:
    available, reason = check_desktop_available(context)
    if not available:
        return available, reason
    from ...desktop.fallback import is_fallback_available  # noqa: PLC0415

    ok, why = is_fallback_available()
    if not ok:
        return False, why
    return True, None


def raise_for_desktop_error(exc: Exception) -> None:
    """Map a desktop subsystem exception to a tool-level error.

    Permanent errors will not be retried; recoverable errors may be
    retried by the executor after a replan.
    """
    if isinstance(exc, DesktopStoppedError):
        raise ToolPermanentError(exc.message, code="emergency_stop") from exc
    if isinstance(exc, DesktopProtectedWindowError):
        raise ToolPermanentError(exc.message, code="protected_window") from exc
    if isinstance(exc, DesktopStaleControlError):
        raise ToolPermanentError(exc.message, code="stale_control") from exc
    if isinstance(exc, DesktopWindowNotFoundError):
        raise ToolPermanentError(exc.message, code="window_not_found") from exc
    if isinstance(exc, DesktopForegroundError):
        # Recoverable: the user can bring the window to the foreground and
        # the agent can retry.
        raise ToolRecoverableError(
            exc.message, code="not_foreground"
        ) from exc
    if isinstance(exc, DesktopNotAvailableError):
        raise ToolPermanentError(exc.message, code="unavailable") from exc
    if isinstance(exc, DesktopActionError):
        raise ToolPermanentError(exc.message, code=exc.code) from exc
    raise ToolPermanentError(
        f"{type(exc).__name__}: {str(exc)[:500]}", code="desktop_error"
    ) from exc


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def control_to_dict(ctrl) -> dict:
    return {
        "index": ctrl.index,
        "occurrence": ctrl.occurrence,
        "role": ctrl.role.value,
        "name": ctrl.name,
        "automation_id": ctrl.automation_id,
        "class_name": ctrl.class_name,
        "enabled": ctrl.enabled,
        "visible": ctrl.visible,
        "bounds": list(ctrl.bounds) if ctrl.bounds else None,
        "supported_patterns": list(ctrl.supported_patterns),
        "keyboard_shortcut": ctrl.keyboard_shortcut,
        "checked": ctrl.checked,
        "selected": ctrl.selected,
    }


def observation_to_dict(obs) -> dict:
    return {
        "observation_id": obs.observation_id,
        "window_handle": obs.window_handle,
        "window_title": obs.window_title,
        "process_name": obs.process_name,
        "captured_at": iso(obs.captured_at),
        "controls": [control_to_dict(c) for c in obs.controls],
        "truncated": obs.truncated,
        "tree_depth": obs.tree_depth,
        "adapter": obs.adapter,
    }


def action_result_to_dict(result) -> dict:
    return {
        "ok": result.ok,
        "kind": result.kind.value,
        "message": result.message,
        "window_handle": result.window_handle,
        "observation": (
            observation_to_dict(result.observation)
            if result.observation is not None
            else None
        ),
        "error_code": result.error_code,
    }