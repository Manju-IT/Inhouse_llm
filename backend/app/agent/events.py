"""Persisted task events and live SSE fan-out.

Two responsibilities in one module because they always go together:

- :class:`AgentEventWriter` persists events via
  :class:`TaskEventRepository`, then pushes a lightweight dict to every
  subscriber of that task.
- :class:`EventBus` owns the subscriber queues. Subscribers are typically
  SSE generators; they call :meth:`EventBus.subscribe` and
  :meth:`EventBus.unsubscribe`.

The persisted ``seq`` value is authoritative. Reconnecting clients pass
``since_seq`` to the SSE endpoint (Part 5) which first replays persisted
events with ``seq > since_seq`` from the database, then attaches to the
live bus for anything newer.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from ..database.enums import TaskEventKind
from ..database.repositories import TaskEventRepository
from ..security.redaction import redact_dict


logger = logging.getLogger(__name__)


_MAX_QUEUE_SIZE = 512


class EventBus:
    """In-memory pub/sub keyed by task_id."""

    def __init__(self) -> None:
        self._subscribers: dict[int, list[asyncio.Queue[dict]]] = {}
        self._lock = asyncio.Lock()

    async def subscribe(self, task_id: int) -> asyncio.Queue[dict]:
        queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=_MAX_QUEUE_SIZE)
        async with self._lock:
            self._subscribers.setdefault(task_id, []).append(queue)
        return queue

    async def unsubscribe(self, task_id: int, queue: asyncio.Queue[dict]) -> None:
        async with self._lock:
            queues = self._subscribers.get(task_id)
            if queues is None:
                return
            try:
                queues.remove(queue)
            except ValueError:
                pass
            if not queues:
                self._subscribers.pop(task_id, None)

    def publish(self, task_id: int, event: dict) -> None:
        """Non-blocking publish. Drops the event for slow subscribers.

        Persistence guarantees no data is lost — a slow subscriber that
        reconnects with ``since_seq`` will catch up from the database.
        """
        for queue in self._subscribers.get(task_id, ()):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning(
                    "events.subscriber_queue_full", extra={"task_id": task_id}
                )

    async def stream(
        self, task_id: int
    ) -> AsyncIterator[dict]:
        """Yield events for ``task_id`` until the subscriber unsubscribes."""
        queue = await self.subscribe(task_id)
        try:
            while True:
                event = await queue.get()
                yield event
        finally:
            await self.unsubscribe(task_id, queue)


class AgentEventWriter:
    """Persist + fan-out events for a task."""

    def __init__(self, session: AsyncSession, bus: EventBus) -> None:
        self.session = session
        self.repo = TaskEventRepository(session)
        self.bus = bus

    async def phase(self, task_id: int, stage: str, message: str, **details: Any) -> None:
        logger.info("agent.phase task=%s stage=%s %s", task_id, stage, message)
        await self.emit(task_id=task_id, kind=TaskEventKind.EXECUTION_PHASE,
                        payload={"stage": stage, "message": message, **details})

    async def emit(
        self,
        *,
        task_id: int,
        kind: TaskEventKind,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        safe_payload = redact_dict(payload or {})
        event = await self.repo.append(
            task_id=task_id,
            kind=kind.value,
            payload=safe_payload if isinstance(safe_payload, dict) else {},
        )
        await self.session.commit()

        event_dict = {
            "seq": event.seq,
            "kind": event.kind,
            "payload": event.payload,
            "created_at": event.created_at.isoformat(),
        }
        self.bus.publish(task_id, event_dict)
        return event_dict