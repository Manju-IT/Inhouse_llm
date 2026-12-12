"""Per-session observation-scoped element registry.

The registry is in-memory (per application process). It stores the
element list produced by each :func:`app.browser.observer.observe_page`
call, keyed by ``(tab_id, observation_id)``. When a new observation is
recorded for the same tab, all previous observations for that tab are
marked stale: resolving an element through a stale observation raises
:class:`StaleObservationError`.

Why this design:

- Element references must survive across tool calls, but Playwright
  locators do not survive DOM mutations. By tying resolution to an
  observation, we force the agent to re-observe whenever the DOM has
  changed, which is the only safe way to handle unknown sites.
- The registry is bounded: only the last few observations per tab are
  retained. Older observations are dropped automatically.

Concurrency: single-threaded (asyncio) access. No locks.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .types import ElementDescriptor, ElementInfo
from .observer import to_descriptor


# --- Exceptions --------------------------------------------------------


class StaleObservationError(Exception):
    code = "stale_observation"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class UnknownElementError(Exception):
    code = "unknown_element"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# --- Entries -----------------------------------------------------------


@dataclass
class _ObservationEntry:
    observation_id: str
    elements: list[ElementInfo]
    captured_at: datetime
    resolved_count: int = 0


@dataclass
class _TabState:
    observations: "OrderedDict[str, _ObservationEntry]" = field(
        default_factory=OrderedDict
    )
    current_id: str | None = None


_MAX_OBSERVATIONS_PER_TAB = 4


# --- Registry ----------------------------------------------------------


class ObservationRegistry:
    """Owns observation-scoped element references for one session."""

    def __init__(self) -> None:
        self._tabs: dict[str, _TabState] = {}

    # ------------------------------------------------------------------
    # Recording / invalidation
    # ------------------------------------------------------------------

    def record(self, tab_id: str, observation_id: str, elements: list[ElementInfo]) -> None:
        state = self._tabs.setdefault(tab_id, _TabState())
        entry = _ObservationEntry(
            observation_id=observation_id,
            elements=elements,
            captured_at=datetime.now(timezone.utc),
        )
        state.observations[observation_id] = entry
        state.current_id = observation_id
        # Trim old observations (keeps the registry bounded).
        while len(state.observations) > _MAX_OBSERVATIONS_PER_TAB:
            state.observations.popitem(last=False)

    def invalidate_tab(self, tab_id: str) -> None:
        state = self._tabs.get(tab_id)
        if state is not None:
            state.current_id = None

    def forget_tab(self, tab_id: str) -> None:
        self._tabs.pop(tab_id, None)

    # ------------------------------------------------------------------
    # Resolution
    # ------------------------------------------------------------------

    def resolve(
        self, tab_id: str, observation_id: str, element_index: int
    ) -> ElementDescriptor:
        state = self._tabs.get(tab_id)
        if state is None:
            raise StaleObservationError(
                "No observations have been recorded for this tab."
            )
        if state.current_id != observation_id:
            raise StaleObservationError(
                "Observation is stale; re-observe the page before acting on it."
            )
        entry = state.observations.get(observation_id)
        if entry is None:
            raise StaleObservationError(
                "Observation was evicted from the registry; re-observe."
            )
        if element_index < 0 or element_index >= len(entry.elements):
            raise UnknownElementError(
                f"Element index {element_index} is out of range for this observation."
            )
        element = entry.elements[element_index]
        if not element.visible:
            raise UnknownElementError(
                f"Element {element_index} is not visible."
            )
        if element.disabled:
            raise UnknownElementError(
                f"Element {element_index} is disabled."
            )
        entry.resolved_count += 1
        return to_descriptor(element)

    def latest_observation_id(self, tab_id: str) -> str | None:
        state = self._tabs.get(tab_id)
        return state.current_id if state is not None else None

    def element_count(self, tab_id: str, observation_id: str) -> int:
        state = self._tabs.get(tab_id)
        if state is None:
            return 0
        entry = state.observations.get(observation_id)
        return len(entry.elements) if entry is not None else 0