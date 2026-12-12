"""Server-Sent Events stream for task execution.

Clients open one stream per task and receive every event after
``since_seq``. The stream:

1. Subscribes to the in-memory :class:`EventBus` **first**, so no event
   emitted during replay can be lost.
2. Replays persisted events from ``task_events`` with ``seq > since_seq``.
3. Then drains the live queue, skipping any event whose ``seq`` was
   already replayed.

Ordering is strictly by ``seq``. The stream ends with the terminal event
``task.completed``, ``task.failed``, ``task.cancelled``, or
``task.partially_completed`` — the frontend can then stop reading.

If the client disconnects, the generator returns cleanly and the bus
subscription is removed.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncIterator

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db, get_event_bus
from ...agent.events import EventBus
from ...database.enums import TaskEventKind
from ...database.models import Task, TaskEvent
from ...errors import NotFoundError


logger = logging.getLogger(__name__)


router = APIRouter(prefix="/tasks")


_TERMINAL_KINDS = frozenset(
    {
        TaskEventKind.TASK_COMPLETED.value,
        TaskEventKind.TASK_FAILED.value,
        TaskEventKind.TASK_CANCELLED.value,
        TaskEventKind.TASK_PARTIALLY_COMPLETED.value,
    }
)


def _format_sse(event: dict) -> str:
    kind = event.get("kind") or "message"
    data = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    return f"event: {kind}\ndata: {data}\n\n"


async def _load_persisted(
    session: AsyncSession, task_id: int, since_seq: int
) -> list[TaskEvent]:
    stmt = (
        select(TaskEvent)
        .where(
            TaskEvent.task_id == task_id,
            TaskEvent.seq > since_seq,
        )
        .order_by(TaskEvent.seq.asc())
        .limit(5000)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


@router.get(
    "/{public_id}/events/stream",
    summary="Stream task events (Server-Sent Events)",
)
async def stream_task_events(
    public_id: str,
    request: Request,
    since: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db),
    bus: EventBus = Depends(get_event_bus),
) -> StreamingResponse:
    task = (
        await session.execute(select(Task).where(Task.public_id == public_id))
    ).scalar_one_or_none()
    if task is None:
        raise NotFoundError(f"Task not found: {public_id}")
    task_id = task.id

    async def _generator() -> AsyncIterator[str]:
        # Subscribe first so no event is missed between replay and live.
        queue = await bus.subscribe(task_id)
        highest_seq = since
        try:
            # Replay persisted events.
            async with request.app.state.session_factory() as replay_session:
                persisted = await _load_persisted(replay_session, task_id, since)

            for row in persisted:
                if highest_seq < row.seq:
                    highest_seq = row.seq
                payload = {
                    "seq": row.seq,
                    "kind": row.kind,
                    "payload": row.payload,
                    "created_at": row.created_at.isoformat(),
                }
                yield _format_sse(payload)
                if row.kind in _TERMINAL_KINDS:
                    return

            # Drain live queue.
            while True:
                if await request.is_disconnected():
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    # Emit a keepalive comment so proxies and browsers
                    # do not close an idle stream.
                    yield ": keepalive\n\n"
                    continue

                seq = event.get("seq")
                if not isinstance(seq, int) or seq <= highest_seq:
                    continue
                highest_seq = seq
                yield _format_sse(event)
                if event.get("kind") in _TERMINAL_KINDS:
                    return
        finally:
            await bus.unsubscribe(task_id, queue)

    return StreamingResponse(
        _generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )