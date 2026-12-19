"""Background task runner.

The runner polls for QUEUED tasks and invokes an injected processor. The
processor owns its own transaction boundary and is responsible for the
entire lifecycle of the task (planning, tool invocation, finalization).

In Phase 1 no processor is registered and the runner is not started by the
application. Phase 3 provides the processor (the agent orchestrator) and
starts the runner during application startup.

Contract:

- ``processor(task_id: int) -> None`` is awaited for each queued task.
- Exceptions raised by the processor are logged but do not stop the loop.
- The runner never fabricates success or transitions a task without
  delegating to the processor.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..database.repositories import TaskRepository


logger = logging.getLogger(__name__)


TaskProcessor = Callable[[int], Awaitable[None]]


class TaskRunner:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        poll_interval_seconds: float,
        batch_size: int = 1,
        event_bus=None,
    ) -> None:
        self.session_factory = session_factory
        self.poll_interval_seconds = max(0.1, float(poll_interval_seconds))
        self.batch_size = max(1, int(batch_size))
        self.event_bus = event_bus
        self._stop_event = asyncio.Event()
        self._loop_task: asyncio.Task[None] | None = None
        self._processor: TaskProcessor | None = None
        self._recovery_pending: set[int] = set()

    async def start(self, processor: TaskProcessor) -> None:
        """Start the poll loop. Must be called once from the app lifespan."""
        if self._loop_task is not None and not self._loop_task.done():
            raise RuntimeError("TaskRunner is already running.")
        self._processor = processor
        from ..agent.task_recovery import recover_orphaned_tasks
        recovered = await recover_orphaned_tasks(self.session_factory)
        if recovered:
            logger.warning("task_runner.recovered_orphans count=%s", recovered)
        self._stop_event.clear()
        self._loop_task = asyncio.create_task(self._run(), name="task-runner")
        logger.info("task_runner.started")

    async def stop(self) -> None:
        """Signal stop and await the loop's termination."""
        self._stop_event.set()
        if self._loop_task is not None:
            try:
                await self._loop_task
            except asyncio.CancelledError:  # pragma: no cover - defensive
                pass
            finally:
                self._loop_task = None
        logger.info("task_runner.stopped")

    async def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                processed = await self._run_once()
            except Exception:
                logger.exception("task_runner.iteration_failed")
                processed = 0

            if processed == 0:
                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(),
                        timeout=self.poll_interval_seconds,
                    )
                except asyncio.TimeoutError:
                    pass

    async def _run_once(self) -> int:
        """Claim and process up to ``batch_size`` queued tasks.

        The runner does not transition task state itself; the processor is
        solely responsible. The runner only decides which tasks are eligible.
        """
        if self._processor is None:
            return 0

        if self._recovery_pending:
            from ..agent.task_recovery import record_terminal_failure
            for task_id in tuple(self._recovery_pending):
                try:
                    await record_terminal_failure(self.session_factory, task_id,
                        "Previous execution could not save terminal state. Review partial actions.", interrupted=True)
                    self._recovery_pending.discard(task_id)
                except Exception:
                    logger.exception("task_runner.deferred_recovery_failed task_id=%s", task_id)
                    return 0
        # Expired confirmations must not leave the UI waiting forever.
        from ..agent.task_recovery import expire_waiting_approvals
        await expire_waiting_approvals(self.session_factory, bus=self.event_bus)
        async with self.session_factory() as session:
            repo = TaskRepository(session)
            tasks = await repo.list_pickable(limit=self.batch_size)
            task_ids = [task.id for task in tasks]

        for task_id in task_ids:
            try:
                await self._processor(task_id)
            except Exception:
                logger.exception(
                    "task_runner.processor_failed", extra={"task_id": task_id}
                )
                from ..agent.task_recovery import record_terminal_failure
                try:
                    await record_terminal_failure(self.session_factory, task_id,
                        "Execution was interrupted while saving task state. Review partial actions before retrying.",
                        interrupted=True)
                except Exception:
                    logger.exception("task_runner.recovery_failed task_id=%s", task_id)
                    self._recovery_pending.add(task_id)
        return len(task_ids)