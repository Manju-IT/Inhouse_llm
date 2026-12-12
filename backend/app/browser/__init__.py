"""Browser automation subsystem (Phase 5).

Design:

- One persistent browser context per application instance, using a
  dedicated profile directory under ``Settings.browser_profiles_dir``.
  Phase 5 supports a single ``"default"`` profile. The ORM carries a
  ``profile_name`` column so future versions can add named profiles.

- **Observation-scoped element references.** The observer enumerates
  interactive elements on the current page and assigns each a stable
  index ``n`` within a given observation. That ``(observation_id, n)``
  pair is the only way to address an element. A new observation on the
  same tab invalidates all previous ``observation_id``s — using a stale
  reference is a tool error that forces the agent to re-observe.

- **Semantic locator reconstruction.** Element descriptors carry enough
  semantic information (role, accessible name, occurrence ordinal) to
  rebuild a Playwright locator without a persistent handle. Locators
  are recomputed on every action.

- **Fixed-JS-only DOM access.** The only JavaScript ever executed is the
  two module-level constants ``OBSERVE_JS`` in :mod:`.observer` and
  ``EXTRACT_TABLES_JS`` in :mod:`.operations`. Neither interpolates
  user or model input.

Submodules:

- :mod:`.types`       — typed observations, element info, action results.
- :mod:`.observer`    — ``OBSERVE_JS`` + ``observe_page`` + ``build_locator``.
- :mod:`.registry`    — per-session observation-scoped element validity.
- :mod:`.operations`  — pure Playwright helpers (no policy, no state).
- :mod:`.downloads`   — download interception and bounded persistence.
- :mod:`.manager`     — ``BrowserSessionManager`` (lifecycle, tabs,
                        actions with re-observation).
"""

from __future__ import annotations

from .manager import (
    BrowserAlreadyRunningError,
    BrowserNotRunningError,
    BrowserSessionManager,
    BrowserUnavailableError,
)
from .registry import (
    ObservationRegistry,
    StaleObservationError,
    UnknownElementError,
)
from .types import (
    ActionResult,
    DownloadRecord,
    ElementDescriptor,
    ElementInfo,
    PageObservation,
    TabInfo,
    TabState,
)


__all__ = [
    "ActionResult",
    "BrowserAlreadyRunningError",
    "BrowserNotRunningError",
    "BrowserSessionManager",
    "BrowserUnavailableError",
    "DownloadRecord",
    "ElementDescriptor",
    "ElementInfo",
    "ObservationRegistry",
    "PageObservation",
    "StaleObservationError",
    "TabInfo",
    "TabState",
    "UnknownElementError",
]