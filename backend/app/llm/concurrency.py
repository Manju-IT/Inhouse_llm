"""Concurrency, cancellation, and context-budget helpers for the LLM layer.

Resource policy:

- **One active inference per provider by default.** Enforced by
  :class:`ProviderSemaphore`. The limit is configurable per provider.
- **Cancellation is cooperative.** A caller registers a ``request_id``
  and gets back an ``asyncio.Event``. Streaming loops poll it between
  chunks and stop cleanly when set. The API layer exposes a
  ``cancel(request_id)`` endpoint that flips the event.
- **Context budget is estimated conservatively.** We do not have the
  model's exact tokenizer, so we use a character-based estimate and
  truncate the oldest non-system messages until the estimate fits.
"""

from __future__ import annotations

import asyncio
from typing import Iterable

from .contracts import ChatMessage


# Rough and deliberately conservative. Modern local models are in the
# ~3–4 chars/token range for English; using 3 avoids overrunning.
_CHARS_PER_TOKEN = 3


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + _CHARS_PER_TOKEN - 1) // _CHARS_PER_TOKEN)


def estimate_messages_tokens(messages: Iterable[ChatMessage]) -> int:
    total = 0
    for m in messages:
        total += estimate_tokens(m.content)
        # Small per-message overhead for role and special tokens.
        total += 4
    return total


def fit_to_context(
    messages: list[ChatMessage],
    context_length: int,
    output_limit: int,
) -> tuple[list[ChatMessage], int]:
    """Truncate oldest non-system messages until the estimate fits.

    Returns ``(kept_messages, dropped_count)``. Raises :class:`ValueError`
    if the system messages alone exceed the budget.
    """
    if output_limit < 1:
        raise ValueError("output_limit must be >= 1")
    budget = context_length - output_limit
    if budget <= 0:
        raise ValueError("output_limit leaves no room for input")

    system_messages = [m for m in messages if m.role == "system"]
    other_messages = [m for m in messages if m.role != "system"]

    system_tokens = estimate_messages_tokens(system_messages)
    remaining = budget - system_tokens
    if remaining <= 0:
        raise ValueError(
            "system messages alone exceed context budget "
            f"({system_tokens} > {budget})"
        )

    kept_reversed: list[ChatMessage] = []
    for message in reversed(other_messages):
        cost = estimate_messages_tokens([message])
        if cost > remaining:
            break
        kept_reversed.append(message)
        remaining -= cost

    kept = list(reversed(kept_reversed))
    dropped = len(other_messages) - len(kept)
    return system_messages + kept, dropped


class ProviderSemaphore:
    """Bounded concurrency per provider.

    Constructed once at startup with the configured limit (default 1).
    Provides :func:`acquire` as an async context manager.
    """

    def __init__(self, limit: int) -> None:
        self._limit = max(1, int(limit))
        self._semaphore = asyncio.Semaphore(self._limit)
        self._active = 0

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def active(self) -> int:
        return self._active

    def acquire(self) -> "ProviderSemaphoreLease":
        return ProviderSemaphoreLease(self)


class ProviderSemaphoreLease:
    def __init__(self, parent: ProviderSemaphore) -> None:
        self._parent = parent

    async def __aenter__(self) -> None:
        await self._parent._semaphore.acquire()
        self._parent._active += 1

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self._parent._active = max(0, self._parent._active - 1)
        self._parent._semaphore.release()


class CancellationRegistry:
    """Tracks cancel events per active request.

    Thread-safety is not required because everything runs on a single
    asyncio loop. The registry is intentionally small and only holds
    *active* requests; callers must ``unregister`` in a ``finally`` block.
    """

    def __init__(self) -> None:
        self._events: dict[str, asyncio.Event] = {}

    def register(self, request_id: str) -> asyncio.Event:
        event = asyncio.Event()
        self._events[request_id] = event
        return event

    def cancel(self, request_id: str) -> bool:
        event = self._events.get(request_id)
        if event is None:
            return False
        event.set()
        return True

    def is_cancelled(self, request_id: str | None) -> bool:
        if not request_id:
            return False
        event = self._events.get(request_id)
        return event is not None and event.is_set()

    def unregister(self, request_id: str | None) -> None:
        if request_id:
            self._events.pop(request_id, None)

    def active_count(self) -> int:
        return len(self._events)