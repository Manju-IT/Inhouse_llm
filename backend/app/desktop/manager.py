"""DesktopManager — async facade around all desktop primitives.

Every public method is an ``async def`` and runs the underlying sync
operation in a worker thread with COM initialized. This is required
because pywinauto's UIA backend uses COM, and COM must be initialized
per thread. pywin32 and psutil do not need COM but running them in the
worker keeps the event loop free during slow calls (registry refresh,
UIA traversal).

Emergency stop semantics:

- Actions (launch, activate, click, type, mouse, clipboard write)
  call :meth:`_run_action` which raises :class:`DesktopStoppedError`
  before touching any OS API.
- Queries (list, observe, read, screenshot, clipboard read) call
  :meth:`_run_sync` and continue to work while stopped.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import sys
from typing import Any, Callable

from ..config import Settings
from ..database.enums import DesktopControlRole, DesktopInteractionKind
from ._win32 import (
    co_initialize,
    co_uninitialize,
    get_foreground_window,
    is_available as win32_available,
)
from .adapters import find_adapter
from .clipboard import ClipboardService
from .contracts import (
    ControlInfo,
    DesktopActionResult,
    InstalledApplication,
    RunningProcess,
    WindowInfo,
    WindowObservation,
)
from .discovery import DiscoveryService
from .focus import FocusCoordinator, check_identity
from .errors import (
    DesktopActionError,
    DesktopForegroundError,
    DesktopNotAvailableError,
    DesktopProtectedWindowError,
    DesktopStoppedError,
    DesktopWindowNotFoundError,
)
from .fallback import (
    is_fallback_available,
    mouse_click_sync,
    mouse_move_sync,
    type_text_sync,
)
from .interaction import (
    click_control_sync,
    collapse_control_sync,
    expand_control_sync,
    invoke_control_sync,
    read_text_sync,
    scroll_control_sync,
    select_item_sync,
    send_keys_sync,
    set_text_sync,
)
from .launcher import Launcher
from .safety import EmergencyStop, assert_not_protected
from .screenshot import CapturedImage, ScreenshotService
from .ocr import OCRService
from .visual_action import VisualActionService
from .local_helpers import LocalHelperRuntime
from .safety import assert_action_live
from .perception import PerceptionService, VisualObservation
from .uia import (
    ObservationRegistry,
    find_controls_sync,
    is_uia_available,
    observe_window_sync,
)
from .windows import WindowService


logger = logging.getLogger(__name__)


class DesktopManager:
    """Async facade for the desktop subsystem."""

    def __init__(
        self,
        *,
        settings: Settings,
        discovery: DiscoveryService | None = None,
        windows: WindowService | None = None,
        launcher: Launcher | None = None,
        screenshot: ScreenshotService | None = None,
        clipboard: ClipboardService | None = None,
        safety: EmergencyStop | None = None,
        registry: ObservationRegistry | None = None,
    ) -> None:
        self.settings = settings
        self.discovery = discovery or DiscoveryService(settings=settings)
        self.windows = windows or WindowService(settings=settings)
        self.launcher = launcher or Launcher(
            settings=settings, discovery=self.discovery
        )
        self.screenshot_service = screenshot or ScreenshotService(settings=settings)
        self.perception = PerceptionService(self.screenshot_service, OCRService(settings))
        self.visual_actions = VisualActionService(settings, self.screenshot_service, self.perception.ocr)
        self.clipboard = clipboard or ClipboardService()
        self.safety = safety or EmergencyStop()
        self.registry = registry or ObservationRegistry()
        self.focus = FocusCoordinator(self.safety, settings.desktop_focus_wait_seconds)
        self.local_helpers = LocalHelperRuntime()
        self._pending_action: asyncio.Task | None = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Called once at application startup.

        Currently a no-op: discovery is refreshed on demand (an explicit
        refresh via the endpoint or lazily on first list). This avoids a
        multi-second startup pause on systems with many installed apps.
        """
        logger.info(
            "desktop.manager.started",
            extra={
                "feature_flag": self.settings.enable_desktop_automation,
                "win32_available": win32_available(),
                "uia_available": is_uia_available()[0],
                "fallback_available": is_fallback_available()[0],
            },
        )

    async def stop(self) -> None:
        """Called once at application shutdown. No persistent state to release."""
        await asyncio.to_thread(self.local_helpers.close)
        self.registry.clear()
        self.safety.clear()
        logger.info("desktop.manager.stopped")

    # ------------------------------------------------------------------
    # Availability / state
    # ------------------------------------------------------------------

    def feature_enabled(self) -> bool:
        return self.settings.enable_desktop_automation

    async def availability(self) -> dict[str, Any]:
        """Return a truthful snapshot of what is and is not available."""
        win32_ok = win32_available()
        uia_ok, uia_reason = is_uia_available()
        fallback_ok, fallback_reason = is_fallback_available()
        shot_ok, shot_reason = self.screenshot_service.is_available()
        clip_ok, clip_reason = self.clipboard.is_available()
        ocr_ok, ocr_reason = self.visual_availability()

        enabled = self.feature_enabled()
        available = enabled and win32_ok
        reason: str | None = None
        if not enabled:
            reason = (
                "Desktop automation is disabled. Set "
                "PERSONALOS_ENABLE_DESKTOP_AUTOMATION=true in backend/.env."
            )
        elif not win32_ok:
            reason = "pywin32 is not available (Windows only)."

        stopped, remaining, _ = self.safety.status()

        return {
            "available": available,
            "reason": reason,
            "platform": sys.platform,
            "pywinauto_available": uia_ok,
            "pyautogui_available": fallback_ok,
            "foreground_required": self.settings.desktop_foreground_required,
            "emergency_stop_active": stopped,
            "protected_window_count": len(
                self.settings.desktop_protected_window_titles
            ),
            "details": {
                "uia_reason": uia_reason,
                "fallback_reason": fallback_reason,
                "screenshot_available": shot_ok,
                "screenshot_reason": shot_reason,
                "ocr_available": ocr_ok,
                "ocr_reason": ocr_reason,
                "clipboard_available": clip_ok,
                "clipboard_reason": clip_reason,
                "emergency_stop_remaining_seconds": remaining,
                "foreground_handle": get_foreground_window(),
            },
        }

    # ------------------------------------------------------------------
    # Emergency stop
    # ------------------------------------------------------------------

    async def emergency_stop_activate(
        self, duration_seconds: float | None = None
    ) -> tuple[bool, float, Any]:
        duration = (
            duration_seconds
            if duration_seconds is not None
            else self.settings.desktop_emergency_stop_duration_seconds
        )
        stops_at = self.safety.activate(duration)
        stopped, remaining, deadline = self.safety.status()
        return stopped, remaining, deadline

    def emergency_stop_status(self) -> tuple[bool, float, Any]:
        return self.safety.status()

    # ------------------------------------------------------------------
    # Worker dispatch
    # ------------------------------------------------------------------

    async def _run_sync(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Run a sync function in a worker thread with COM initialized."""

        def _call() -> Any:
            token = co_initialize()
            try:
                return fn(*args, **kwargs)
            finally:
                co_uninitialize(token)

        return await asyncio.to_thread(_call)

    async def _run_action(
        self, fn: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> Any:
        """Run a state-changing action. Blocked during emergency stop."""
        if not self.feature_enabled():
            raise DesktopNotAvailableError()
        self.safety.assert_not_stopped()
        if self.focus.pending is not None:
            raise DesktopActionError("A foreground handoff is in progress; other desktop actions are blocked.", code="desktop_action_busy")
        if self._pending_action is not None and not self._pending_action.done():
            raise DesktopActionError("A previous desktop action is still running. Wait, inspect the target, and do not retry yet.", code="desktop_action_busy")
        # Keep the worker reference until it really finishes. Cancelling an
        # asyncio waiter cannot terminate an in-flight native Windows call.
        import threading
        cancelled = threading.Event()
        def guarded():
            from .safety import _action_guard
            def check():
                if cancelled.is_set():
                    raise DesktopActionError("Desktop action cancelled before input.", code="desktop_cancelled")
                self.safety.assert_not_stopped()
            token = _action_guard.set(check)
            try:
                check()
                return fn(*args, **kwargs)
            finally:
                _action_guard.reset(token)
        pending = asyncio.create_task(self._run_sync(guarded))
        self._pending_action = pending
        def done(task):
            if not task.cancelled():
                task.exception()  # retrieve exceptions even if the waiter timed out
        pending.add_done_callback(done)
        try:
            return await asyncio.shield(pending)
        except asyncio.CancelledError:
            cancelled.set()
            logger.warning("desktop.action.cancelled_waiter; native worker may still be finishing")
            raise

    def _assert_available(self) -> None:
        if not self.feature_enabled():
            raise DesktopNotAvailableError()

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    async def refresh_discovery(self) -> int:
        self._assert_available()
        return await self._run_action(self.discovery.refresh)

    async def list_installed_apps(
        self, query: str | None = None
    ) -> list[InstalledApplication]:
        self._assert_available()
        if query:
            return await self._run_sync(self.discovery.search, query)
        return await self._run_sync(self.discovery.list)

    async def list_running_processes(self) -> list[RunningProcess]:
        self._assert_available()
        return await self._run_sync(self.discovery.list_running_processes)

    async def list_running_applications(self) -> list[RunningProcess]:
        self._assert_available()
        return await self._run_sync(
            self.discovery.list_running_applications
        )

    # ------------------------------------------------------------------
    # Launcher
    # ------------------------------------------------------------------

    async def ensure_visual_probe(self):
        """Open the exact built-in diagnostic on request, never on startup."""
        return await self._run_action(self.local_helpers.open, "probe", self.windows.list_windows, assert_action_live)

    async def open_optional_companion(self, port: int):
        # This explicit UI request must work while focus.wait is pending.
        # It opens a helper window; native focus input still requires the
        # user's button click and the original foreground identity checks.
        self._assert_available()
        self.safety.assert_not_stopped()
        return await self._run_sync(self.local_helpers.open, "companion", self.windows.list_windows,
                                    self.safety.assert_not_stopped, port=port)

    async def run_ocr_diagnostic(self):
        from .ocr_probe import run_probe
        return await self._run_sync(run_probe, self.settings, self.perception.ocr)

    async def launch_builtin(self, name: str) -> tuple[int, str]:
        return await self._run_action(self.launcher.launch_builtin, name)

    async def launch_installed(self, app_id: str) -> tuple[int, str]:
        self._assert_available()
        return await self._run_action(self.launcher.launch_installed, app_id)

    async def launch_executable(
        self,
        executable_path: str,
        *,
        arguments: str | None = None,
        working_directory: str | None = None,
    ) -> tuple[int, str]:
        self._assert_available()
        return await self._run_action(
            self.launcher.launch_executable,
            executable_path,
            arguments=arguments,
            working_directory=working_directory,
        )

    async def open_path(self, path: str) -> str:
        self._assert_available()
        return await self._run_action(self.launcher.open_path, path)

    # ------------------------------------------------------------------
    # Windows
    # ------------------------------------------------------------------

    async def list_windows(self) -> list[WindowInfo]:
        self._assert_available()
        return await self._run_sync(self.windows.list_windows)

    async def get_window(self, hwnd: int) -> WindowInfo | None:
        self._assert_available()
        return await self._run_sync(self.windows.get_window, hwnd)

    async def get_active_window(self) -> WindowInfo | None:
        self._assert_available()
        return await self._run_sync(self.windows.get_active_window)

    async def activate_window(self, hwnd: int) -> None:
        self._assert_available()
        self.safety.assert_not_stopped()
        target = await self.get_window(hwnd)
        if target is None:
            raise DesktopWindowNotFoundError()
        check_identity(target, target)
        try:
            await self._run_action(self.windows.activate, hwnd, expected_pid=target.process_id, expected_title=target.title)
        except DesktopActionError as exc:
            if exc.code != "activate_failed":
                raise
            await self.focus.wait(target, self.get_window, self.get_active_window)
        # Never trust an API return code or companion acknowledgment alone.
        self.safety.assert_not_stopped()
        active = await self.get_active_window()
        if not active or (active.handle, active.process_id) != (target.handle, target.process_id):
            raise DesktopActionError("Foreground verification failed; no further input sent.", code="activate_failed")
        check_identity(target, active)

    async def minimize_window(self, hwnd: int) -> None:
        self._assert_available()
        await self._run_action(self.windows.minimize, hwnd)

    async def maximize_window(self, hwnd: int) -> None:
        self._assert_available()
        await self._run_action(self.windows.maximize, hwnd)

    async def restore_window(self, hwnd: int) -> None:
        self._assert_available()
        await self._run_action(self.windows.restore, hwnd)

    async def close_window(self, hwnd: int) -> None:
        self._assert_available()
        await self._run_action(self.windows.close, hwnd)

    # ------------------------------------------------------------------
    # Observation
    # ------------------------------------------------------------------

    async def observe_window(
        self, hwnd: int, *, max_depth: int | None = None
    ) -> WindowObservation:
        """Observe the control tree of ``hwnd``.

        Protected windows are rejected. Adapters are consulted first;
        if none match, the generic DFS traversal is used.
        """
        self._assert_available()
        return await self._run_sync(self._observe_window_sync, hwnd, max_depth)

    def _observe_window_sync(
        self, hwnd: int, max_depth: int | None
    ) -> WindowObservation:
        assert_not_protected(self.settings, hwnd)
        window_info: WindowInfo | None = None
        try:
            window_info = self.windows.get_window(hwnd)
        except Exception:
            window_info = None
        adapter = find_adapter(window_info) if window_info else None
        adapter_hook = adapter.observe if adapter else None

        observation = observe_window_sync(
            hwnd,
            settings=self.settings,
            registry=self.registry,
            max_depth=max_depth,
            adapter_hook=adapter_hook,
        )
        if (
            window_info is not None
            and window_info.process_name
            and not observation.process_name
        ):
            observation = dataclasses.replace(
                observation, process_name=window_info.process_name
            )
        return observation

    async def find_controls(
        self,
        hwnd: int,
        *,
        role: DesktopControlRole | None = None,
        name_contains: str | None = None,
        automation_id: str | None = None,
        enabled_only: bool | None = None,
        limit: int = 100,
    ) -> tuple[str, list[ControlInfo]]:
        self._assert_available()
        return await self._run_sync(
            self._find_controls_sync,
            hwnd,
            role,
            name_contains,
            automation_id,
            enabled_only,
            limit,
        )

    def _find_controls_sync(
        self,
        hwnd: int,
        role: DesktopControlRole | None,
        name_contains: str | None,
        automation_id: str | None,
        enabled_only: bool | None,
        limit: int,
    ) -> tuple[str, list[ControlInfo]]:
        assert_not_protected(self.settings, hwnd)
        return find_controls_sync(
            hwnd,
            settings=self.settings,
            registry=self.registry,
            role=role,
            name_contains=name_contains,
            automation_id=automation_id,
            enabled_only=enabled_only,
            limit=limit,
        )

    # ------------------------------------------------------------------
    # UIA interaction
    # ------------------------------------------------------------------

    async def inspect_semantic_controls(self, window):
        self._assert_available()
        from .action_selection import inspect_controls_sync
        return await self._run_sync(inspect_controls_sync, self.settings, window)

    def visual_action_availability(self):
        if not self.feature_enabled():
            return False, "Desktop automation is disabled."
        return self.visual_actions.availability()

    async def prepare_visual_action(self, window, request):
        self._assert_available()
        return await self._run_sync(self.visual_actions.prepare, window, request)

    async def execute_visual_action(self, proposal):
        self._assert_available()
        self.safety.assert_not_stopped()
        self.visual_actions.check_expiry(proposal)
        self.visual_actions._require_available()
        current = await self.get_window(proposal.window_handle)
        if not current or current.is_protected or (current.process_id,current.title)!=(proposal.process_id,proposal.window_title):
            raise DesktopActionError("The approved visual target window changed. No click sent.",code="visual_target_changed")
        active = await self.get_active_window()
        if not active or (active.handle,active.process_id,active.title)!=(proposal.window_handle,proposal.process_id,proposal.window_title):
            await self.activate_window(proposal.window_handle)
        return await self._run_action(self.visual_actions.execute, proposal)

    async def prepare_semantic_action(self, window, request):
        self._assert_available()
        from .action_selection import prepare_action_sync
        return await self._run_sync(prepare_action_sync, self.settings, window, request)

    async def execute_semantic_action(self, proposal):
        self._assert_available()
        self.safety.assert_not_stopped()
        from .action_selection import execute_action_sync
        from datetime import datetime, timezone
        if proposal.created_at.tzinfo is None or not 0 <= (datetime.now(timezone.utc)-proposal.created_at).total_seconds() <= 300:
            raise DesktopActionError("The action preview expired. Prepare a fresh action.", code="action_preview_expired")
        current = await self.get_window(proposal.window_handle)
        if not current or current.is_protected or (current.process_id,current.title) != (proposal.process_id,proposal.window_title):
            raise DesktopActionError("The approved window changed. No input sent.", code="action_target_changed")
        active = await self.get_active_window()
        if not active or (active.handle,active.process_id,active.title) != (proposal.window_handle,proposal.process_id,proposal.window_title):
            # The approval UI may have taken focus. Use existing verified handoff.
            await self.activate_window(proposal.window_handle)
        return await self._run_action(execute_action_sync, self.settings, proposal)

    async def click_control(
        self, hwnd: int, observation_id: str, control_index: int
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            click_control_sync,
            hwnd,
            observation_id=observation_id,
            index=control_index,
            settings=self.settings,
            registry=self.registry,
        )

    async def invoke_control(
        self, hwnd: int, observation_id: str, control_index: int
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            invoke_control_sync,
            hwnd,
            observation_id=observation_id,
            index=control_index,
            settings=self.settings,
            registry=self.registry,
        )

    async def set_text(
        self, hwnd: int, observation_id: str, control_index: int, text: str
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            set_text_sync,
            hwnd,
            observation_id=observation_id,
            index=control_index,
            text=text,
            settings=self.settings,
            registry=self.registry,
        )

    async def fill_blank_notepad_editor(self, hwnd: int, observation_id: str, control_index: int, text: str) -> bool:
        from .interaction import fill_blank_notepad_editor_sync
        return await self._run_action(fill_blank_notepad_editor_sync, hwnd,
            observation_id=observation_id, index=control_index, text=text,
            settings=self.settings, registry=self.registry)

    def visual_availability(self) -> tuple[bool, str | None]:
        if not self.feature_enabled():
            return False, "Desktop automation is disabled."
        return self.perception.availability()

    async def read_visual_window_text(self, window: WindowInfo, max_chars: int, *, region: str = "auto") -> VisualObservation:
        self._assert_available()
        crop = None
        if region != "window":
            from .content_region import content_region_sync
            try:
                crop = await asyncio.wait_for(self._run_sync(content_region_sync, self.settings, window), timeout=4.0)
            except (DesktopProtectedWindowError, DesktopForegroundError):
                raise
            except Exception:
                # UIA is optional for visual reading. Capture still independently
                # revalidates foreground, window identity and every overlay.
                crop = None
        if region == "content" and crop is None:
            raise DesktopActionError("No unique visible document/editor region was identified. Try scanning the window instead.", code="content_region_unavailable")
        # A transient overlay/window movement may settle. Retry only this read,
        # never an input. Identity is independently validated each time.
        try:
            return await self._run_sync(self.perception.read, window, max_chars, crop)
        except DesktopActionError as exc:
            if exc.code != "visual_target_changed":
                raise
            await asyncio.sleep(.25)
            if region != "window":
                try:
                    crop = await asyncio.wait_for(self._run_sync(content_region_sync, self.settings, window), timeout=4.0)
                except (DesktopProtectedWindowError, DesktopForegroundError):
                    raise
                except Exception:
                    crop = None
                if region == "content" and crop is None:
                    raise DesktopActionError("Document region changed. Retry when the target is stable.", code="content_region_unavailable")
            return await self._run_sync(self.perception.read, window, max_chars, crop)

    async def read_visible_window_text(self, hwnd: int, max_chars: int):
        self._assert_available()
        from .visible_text import read_visible_window_text_sync
        return await self._run_sync(read_visible_window_text_sync, self.settings, hwnd, max_chars)

    async def read_text(
        self, hwnd: int, observation_id: str, control_index: int, *, max_chars: int = 20_000
    ) -> tuple[str, bool]:
        self._assert_available()
        return await self._run_sync(
            read_text_sync,
            hwnd,
            observation_id=observation_id,
            index=control_index,
            settings=self.settings,
            registry=self.registry,
            max_chars=max_chars,
        )

    async def select_item(
        self,
        hwnd: int,
        observation_id: str,
        control_index: int,
        item: str,
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            select_item_sync,
            hwnd,
            observation_id=observation_id,
            index=control_index,
            item=item,
            settings=self.settings,
            registry=self.registry,
        )

    async def expand_control(
        self, hwnd: int, observation_id: str, control_index: int
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            expand_control_sync,
            hwnd,
            observation_id=observation_id,
            index=control_index,
            settings=self.settings,
            registry=self.registry,
        )

    async def collapse_control(
        self, hwnd: int, observation_id: str, control_index: int
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            collapse_control_sync,
            hwnd,
            observation_id=observation_id,
            index=control_index,
            settings=self.settings,
            registry=self.registry,
        )

    async def scroll_control(
        self,
        hwnd: int,
        observation_id: str,
        control_index: int,
        *,
        direction: str = "down",
        amount: int = 1,
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            scroll_control_sync,
            hwnd,
            observation_id=observation_id,
            index=control_index,
            direction=direction,
            amount=amount,
            settings=self.settings,
            registry=self.registry,
        )

    async def send_keys(
        self, hwnd: int, keys: str
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            send_keys_sync,
            hwnd,
            keys=keys,
            settings=self.settings,
            registry=self.registry,
        )

    # ------------------------------------------------------------------
    # Fallback
    # ------------------------------------------------------------------

    async def mouse_move(
        self,
        hwnd: int,
        *,
        x: int,
        y: int,
        duration_seconds: float = 0.1,
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            mouse_move_sync,
            window_handle=hwnd,
            x=x,
            y=y,
            duration_seconds=duration_seconds,
            settings=self.settings,
        )

    async def mouse_click(
        self,
        hwnd: int,
        *,
        x: int,
        y: int,
        double: bool = False,
        button: str = "left",
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            mouse_click_sync,
            window_handle=hwnd,
            x=x,
            y=y,
            double=double,
            button=button,
            settings=self.settings,
        )

    async def type_text(
        self,
        hwnd: int,
        *,
        text: str,
        interval_seconds: float = 0.02,
    ) -> DesktopActionResult:
        self._assert_available()
        return await self._run_action(
            type_text_sync,
            window_handle=hwnd,
            text=text,
            interval_seconds=interval_seconds,
            settings=self.settings,
        )

    # ------------------------------------------------------------------
    # Screenshot
    # ------------------------------------------------------------------

    async def capture_screen(self) -> CapturedImage:
        self._assert_available()
        return await self._run_sync(self.screenshot_service.capture_screen)

    async def capture_window(self, hwnd: int) -> CapturedImage:
        self._assert_available()
        return await self._run_sync(
            self.screenshot_service.capture_window, hwnd
        )

    # ------------------------------------------------------------------
    # Clipboard
    # ------------------------------------------------------------------

    async def clipboard_read(
        self, *, max_chars: int = 10_000
    ) -> tuple[str, bool]:
        self._assert_available()
        return await self._run_sync(
            self.clipboard.read, max_chars=max_chars
        )

    async def clipboard_write(self, text: str) -> None:
        self._assert_available()
        await self._run_action(self.clipboard.write, text)

    async def clipboard_save(self) -> str | None:
        self._assert_available()
        return await self._run_sync(self.clipboard.save)

    async def clipboard_restore(self, previous: str | None) -> None:
        self._assert_available()
        await self._run_action(self.clipboard.restore, previous)


__all__ = ["DesktopManager"]