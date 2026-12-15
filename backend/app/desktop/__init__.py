"""Windows desktop automation subsystem (Phase 7).

Design:

- **UI Automation first.** All structured interaction goes through
  pywinauto's ``uia`` backend, which wraps Windows UI Automation. Element
  references are observation-scoped, mirroring the Phase 5 browser
  pattern: ``(window_handle, observation_id, control_index)`` addresses
  a control. A new observation invalidates previous ones.

- **Foreground verification is required by default.** Before any input
  is sent (UIA click, ``send_keys``, PyAutoGUI), the target window is
  checked to be the current foreground window. This prevents input from
  leaking to whatever window happens to have focus. Can be disabled
  with ``PERSONALOS_DESKTOP_FOREGROUND_REQUIRED=false`` for scripted
  automation, but the default is safe.

- **PyAutoGUI is a last resort.** It is only used when the UIA
  interaction pattern the target requires is not exposed (rare). Every
  PyAutoGUI operation is preceded by a foreground check and, where
  applicable, by verifying that the target control is still under the
  coordinate we are about to click.

- **Emergency stop.** A single switch sets a process-wide flag for
  ``desktop_emergency_stop_duration_seconds`` (default 30s). During that
  window, every desktop tool and endpoint returns
  ``DesktopActionOutcome.STOPPED`` before doing any work. The flag is
  in-memory and survives task cancellation.

- **Protected windows.** ``User Account Control``, ``Windows Security``,
  etc. are always rejected. Users can add more via
  ``PERSONALOS_DESKTOP_PROTECTED_WINDOW_TITLES``. Protected windows
  cannot be observed, activated, or interacted with — UAC dialogs must
  be handled by the user.

- **Optional adapters.** ``app.desktop.adapters`` provides a small base
  class and specific adapters for File Explorer, Notepad, VS Code, and
  Office. The core subsystem does **not** require any of them — they
  only enrich the observation when the active window matches.

Submodules (delivered across Parts 1–6):

- :mod:`.errors`      — exception hierarchy.
- :mod:`.contracts`   — typed dataclasses.
- :mod:`.discovery`   — installed apps and running processes.
- :mod:`.launcher`    — launching applications and opening paths.
- :mod:`.windows`     — window enumeration and manipulation.
- :mod:`.uia`         — UI Automation observer + registry.
- :mod:`.interaction` — UIA-driven actions.
- :mod:`.fallback`    — PyAutoGUI fallback.
- :mod:`.clipboard`   — narrow clipboard operations.
- :mod:`.screenshot`  — window screenshots.
- :mod:`.safety`      — protected windows, foreground check, stop flag.
- :mod:`.manager`     — ``DesktopManager`` composed of the above.
- :mod:`.adapters`    — optional app-specific adapters.
"""

from __future__ import annotations

from .contracts import (
    ControlInfo,
    DesktopActionResult,
    InstalledApplication,
    RunningProcess,
    WindowInfo,
    WindowObservation,
)
from .errors import (
    DesktopActionError,
    DesktopConfigurationError,
    DesktopForegroundError,
    DesktopNotAvailableError,
    DesktopProtectedWindowError,
    DesktopStaleControlError,
    DesktopStoppedError,
    DesktopWindowNotFoundError,
)


__all__ = [
    "ControlInfo",
    "DesktopActionError",
    "DesktopActionResult",
    "DesktopConfigurationError",
    "DesktopForegroundError",
    "DesktopNotAvailableError",
    "DesktopProtectedWindowError",
    "DesktopStaleControlError",
    "DesktopStoppedError",
    "DesktopWindowNotFoundError",
    "InstalledApplication",
    "RunningProcess",
    "WindowInfo",
    "WindowObservation",
]