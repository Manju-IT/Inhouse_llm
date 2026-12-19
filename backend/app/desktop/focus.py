"""A bounded, verified foreground handoff for any unprotected desktop window.

This is a pause within the same authorized operation, not a retry/replan.
No OS input or privilege change is performed by this coordinator.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass
from time import monotonic
from typing import Awaitable, Callable
from uuid import uuid4

from .contracts import WindowInfo
from .errors import DesktopActionError, DesktopProtectedWindowError
from .safety import EmergencyStop

focus_progress: ContextVar[Callable[[str, str], Awaitable[None]] | None] = ContextVar(
    "desktop_focus_progress", default=None
)


@dataclass(frozen=True)
class FocusRequest:
    request_id: str
    handle: int
    process_id: int
    title: str
    deadline: float

    def snapshot(self) -> dict:
        return {
            "request_id": self.request_id,
            "handle": self.handle,
            "process_id": self.process_id,
            "title": self.title,
            "remaining_seconds": max(0.0, self.deadline - monotonic()),
        }


def check_identity(target: WindowInfo, current: WindowInfo | None) -> None:
    if current and current.is_protected:
        raise DesktopProtectedWindowError()
    if (not current or not current.is_visible or
            (current.handle, current.process_id, current.title) !=
            (target.handle, target.process_id, target.title)):
        raise DesktopActionError(
            "The requested window closed or changed identity/title. No further input was sent.",
            code="focus_target_changed",
        )


class FocusCoordinator:
    def __init__(self, safety: EmergencyStop, seconds: float):
        self.safety = safety
        self.seconds = seconds
        self.pending: FocusRequest | None = None

    def snapshot(self) -> dict | None:
        if (self.pending is None or self.safety.is_active() or
                monotonic() >= self.pending.deadline):
            return None
        return self.pending.snapshot()

    async def wait(self, target: WindowInfo, get_window, get_active_window) -> None:
        self.safety.assert_not_stopped()
        check_identity(target, target)
        if self.seconds <= 0:
            raise DesktopActionError("Windows refused focus; focus handoff is disabled.", code="activate_failed")
        if self.pending is not None:
            raise DesktopActionError("Another foreground handoff is in progress.", code="desktop_action_busy")
        request = FocusRequest(uuid4().hex, target.handle, target.process_id,
                               target.title, monotonic() + self.seconds)
        self.pending = request
        progress = focus_progress.get()
        try:
            if progress:
                await progress("desktop_focus_required",
                    f"Windows declined focus for {target.title[:160]}. Within {self.seconds:g}s, "
                    "click the target window on the taskbar or open the optional PersonalOS Desktop Companion from the application. No startup scripts are required. "
                    "The same operation will resume automatically after foreground verification.")
            while monotonic() < request.deadline:
                self.safety.assert_not_stopped()
                remaining = request.deadline - monotonic()
                try:
                    current = await asyncio.wait_for(get_window(target.handle), min(2.0, remaining))
                    check_identity(target, current)
                    remaining = request.deadline - monotonic()
                    if remaining <= 0:
                        break
                    active = await asyncio.wait_for(get_active_window(), min(2.0, remaining))
                except asyncio.TimeoutError:
                    # Never mistake an unavailable observation for success.
                    await asyncio.sleep(min(.2, max(0, request.deadline-monotonic())))
                    continue
                self.safety.assert_not_stopped()
                if active and (active.handle, active.process_id) == (target.handle, target.process_id):
                    check_identity(target, active)
                    if monotonic() >= request.deadline:
                        break
                    if progress:
                        await progress("desktop_focus_resumed", "Requested window verified in the foreground; continuing the existing operation.")
                    self.safety.assert_not_stopped()
                    return
                await asyncio.sleep(min(.25, max(0, request.deadline-monotonic())))
            raise DesktopActionError(
                "Foreground handoff expired. Windows did not confirm the requested window. "
                "Inspect the app before retrying; no further action was sent.",
                code="focus_timeout",
            )
        finally:
            if self.pending is request:
                self.pending = None
