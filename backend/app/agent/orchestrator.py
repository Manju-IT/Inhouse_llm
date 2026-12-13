"""Top-level orchestrator.

Phase 6 adds ``integration_registry`` and ``attachment_service`` so
integration tools can reach them through ``ToolServices``.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..database.enums import FinalStatus, TaskEventKind, TaskStatus
from ..database.models import AgentPlan, Task
from ..database.repositories import (
    AgentPlanRepository,
    ModelRepository,
    TaskRepository,
)
from ..llm.manager import LLMManager
from ..tools.base import ToolServices
from ..tools.registry import ToolRegistry
from .contracts import AgentPlanDraft, PlanStep
from .events import AgentEventWriter, EventBus
from .executor import AgentExecutor
from .planner import Planner, PlanValidationError
from .recovery import ResumeAction, decide_resume
from .service import AgentPersistenceService


if TYPE_CHECKING:  # pragma: no cover
    from ..browser.manager import BrowserSessionManager
    from ..documents.registry import ExtractorRegistry
    from ..integrations.attachments import AttachmentService
    from ..integrations.registry import IntegrationRegistry
    from ..search.service import SearchService
    from ..services.document_service import DocumentService


logger = logging.getLogger(__name__)


_DEFAULT_TEMPERATURE = 0.3
_DEFAULT_CONTEXT = 8192
_DEFAULT_OUTPUT = 2048


class AgentOrchestrator:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        registry: ToolRegistry,
        manager: LLMManager,
        event_bus: EventBus,
        extractor_registry: "ExtractorRegistry | None" = None,
        search_service: "SearchService | None" = None,
        document_service: "DocumentService | None" = None,
        browser_manager: "BrowserSessionManager | None" = None,
        integration_registry: "IntegrationRegistry | None" = None,
        attachment_service: "AttachmentService | None" = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.registry = registry
        self.manager = manager
        self.event_bus = event_bus
        self.extractor_registry = extractor_registry
        self.search_service = search_service
        self.document_service = document_service
        self.browser_manager = browser_manager
        self.integration_registry = integration_registry
        self.attachment_service = attachment_service

    def _services(self) -> ToolServices:
        return ToolServices(
            extractor_registry=self.extractor_registry,
            search_service=self.search_service,
            document_service=self.document_service,
            browser_manager=self.browser_manager,
            integration_registry=self.integration_registry,
            attachment_service=self.attachment_service,
        )

    async def run(self, task_id: int) -> None:
        async with self.session_factory() as session:
            task = await session.get(Task, task_id)
            if task is None:
                logger.warning("orchestrator.task_missing", extra={"task_id": task_id})
                return
            if task.status in (
                TaskStatus.COMPLETED.value,
                TaskStatus.PARTIALLY_COMPLETED.value,
                TaskStatus.FAILED.value,
                TaskStatus.CANCELLED.value,
                TaskStatus.INTERRUPTED.value,
            ):
                logger.info(
                    "orchestrator.task_already_terminal",
                    extra={"task_id": task_id, "status": task.status},
                )
                return
            if task.cancel_requested:
                await AgentPersistenceService(session).finalize_task(
                    task,
                    status=TaskStatus.CANCELLED.value,
                    summary="Task was cancelled before execution.",
                )
                await session.commit()
                await AgentEventWriter(session, self.event_bus).emit(
                    task_id=task.id,
                    kind=TaskEventKind.TASK_CANCELLED,
                    payload={"reason": task.cancellation_reason or "user_requested"},
                )
                return

            model_name = await self._resolve_model(session)
            if model_name is None:
                await AgentPersistenceService(session).finalize_task(
                    task,
                    status=TaskStatus.FAILED.value,
                    summary="No usable local model is installed.",
                )
                await session.commit()
                await AgentEventWriter(session, self.event_bus).emit(
                    task_id=task.id,
                    kind=TaskEventKind.TASK_FAILED,
                    payload={"summary": "No model available."},
                )
                return

            preferences = await ModelRepository(session).get_preferences("ollama")
            temperature = (
                preferences.temperature
                if preferences and preferences.temperature is not None
                else _DEFAULT_TEMPERATURE
            )
            context_length = (
                preferences.context_length
                if preferences and preferences.context_length is not None
                else _DEFAULT_CONTEXT
            )
            output_limit = (
                preferences.output_limit
                if preferences and preferences.output_limit is not None
                else _DEFAULT_OUTPUT
            )

            plan_repo = AgentPlanRepository(session)
            persistence = AgentPersistenceService(session)
            latest_plan = await plan_repo.latest_for_task(task.id)
            latest_checkpoint = await persistence.latest_checkpoint(task.id)
            last_step = await persistence.last_step(task.id)

            decision = decide_resume(
                task=task,
                checkpoint=latest_checkpoint,
                last_step=last_step,
                has_plan=latest_plan is not None,
            )

            if decision.action == ResumeAction.INTERRUPT:
                await persistence.finalize_task(
                    task,
                    status=TaskStatus.INTERRUPTED.value,
                    summary=(
                        "The task was interrupted and cannot be safely "
                        f"resumed automatically ({decision.reason})."
                    ),
                )
                await session.commit()
                await AgentEventWriter(session, self.event_bus).emit(
                    task_id=task.id,
                    kind=TaskEventKind.TASK_FAILED,
                    payload={"summary": "Interrupted; requires user review."},
                )
                return

            plan, _draft = await self._select_or_create_plan(
                session=session,
                task=task,
                model_name=model_name,
                plan_repo=plan_repo,
                latest_plan=latest_plan,
                latest_checkpoint=latest_checkpoint,
                temperature=temperature,
                context_length=context_length,
                output_limit=output_limit,
            )
            if plan is None:
                return

            await TaskRepository(session).transition(task, TaskStatus.RUNNING)
            await session.commit()

        async with self.session_factory() as session:
            task = await session.get(Task, task_id)
            plan = await AgentPlanRepository(session).latest_for_task(task_id)
            if task is None or plan is None:
                return
            writer = AgentEventWriter(session, self.event_bus)
            executor = AgentExecutor(
                session=session,
                settings=self.settings,
                registry=self.registry,
                manager=self.manager,
                event_writer=writer,
                task=task,
                plan=plan,
                model_name=model_name,
                temperature=temperature,
                context_length=context_length,
                output_limit=output_limit,
                services=self._services(),
            )
            await executor.run()

    async def _select_or_create_plan(
        self,
        *,
        session: AsyncSession,
        task: Task,
        model_name: str,
        plan_repo: AgentPlanRepository,
        latest_plan: AgentPlan | None,
        latest_checkpoint,
        temperature: float,
        context_length: int,
        output_limit: int,
    ) -> tuple[AgentPlan | None, AgentPlanDraft | None]:
        planner = Planner(
            manager=self.manager,
            registry=self.registry,
            model_name=model_name,
            temperature=temperature,
            context_length=context_length,
            output_limit=output_limit,
        )
        persistence = AgentPersistenceService(session)
        writer = AgentEventWriter(session, self.event_bus)

        needs_replan = bool(
            latest_checkpoint
            and latest_checkpoint.state_json
            and latest_checkpoint.state_json.get("needs_replan")
        )

        try:
            if latest_plan is None:
                draft = await planner.plan(task=task)
                return await self._persist_plan(
                    session=session,
                    task=task,
                    plan_repo=plan_repo,
                    draft=draft,
                    event_writer=writer,
                )
            if needs_replan:
                state = latest_checkpoint.state_json or {}
                observations = [
                    {
                        "step_id": state.get("last_step_id", "?"),
                        "status": state.get("replan_reason", ""),
                        "summary": state.get("replan_reason", ""),
                    }
                ]
                draft = await planner.replan(
                    task=task,
                    previous_plan=_draft_from_plan(latest_plan),
                    observations=observations,
                    replan_reason=state.get("replan_reason", "unknown"),
                    remaining_iterations=max(
                        1,
                        task.max_iterations
                        - (latest_checkpoint.iteration_count or 0),
                    ),
                )
                return await self._persist_plan(
                    session=session,
                    task=task,
                    plan_repo=plan_repo,
                    draft=draft,
                    event_writer=writer,
                    is_replan=True,
                )
            return latest_plan, _draft_from_plan(latest_plan)

        except PlanValidationError as exc:
            await persistence.finalize_task(
                task,
                status=TaskStatus.FAILED.value,
                summary=f"Planner failed: {exc.message}",
            )
            await session.commit()
            await writer.emit(
                task_id=task.id,
                kind=TaskEventKind.TASK_FAILED,
                payload={"summary": exc.message},
            )
            return None, None

    async def _persist_plan(
        self,
        *,
        session: AsyncSession,
        task: Task,
        plan_repo: AgentPlanRepository,
        draft: AgentPlanDraft,
        event_writer: AgentEventWriter,
        is_replan: bool = False,
    ) -> tuple[AgentPlan | None, AgentPlanDraft | None]:
        if not draft.steps:
            summary = draft.rationale.strip() or "No action required."
            if draft.missing_information:
                summary = (
                    "The agent needs more information before proceeding: "
                    + "; ".join(draft.missing_information[:5])
                )
            await AgentPersistenceService(session).finalize_task(
                task,
                status=TaskStatus.COMPLETED.value,
                summary=summary,
            )
            await session.commit()
            await event_writer.emit(
                task_id=task.id,
                kind=TaskEventKind.TASK_COMPLETED,
                payload={"summary": summary, "status": "completed"},
            )
            return None, draft

        revision = await plan_repo.next_revision(task.id)
        plan = await plan_repo.create_with_steps(
            task_id=task.id,
            revision=revision,
            rationale=draft.rationale,
            missing_information=draft.missing_information,
            steps=[
                {
                    "step_id": step.step_id,
                    "step_index": step.step_index,
                    "kind": step.kind.value,
                    "description": step.description,
                    "tool_id": step.tool_id,
                    "tool_input": step.tool_input,
                    "depends_on": step.depends_on,
                    "rationale": step.rationale,
                    "expected_outcome": step.expected_outcome,
                    "risk_hint": step.risk_hint.value if step.risk_hint else None,
                    "timeout_seconds": step.timeout_seconds,
                }
                for step in draft.steps
            ],
        )
        await session.commit()
        await event_writer.emit(
            task_id=task.id,
            kind=(
                TaskEventKind.PLAN_REVISED
                if is_replan
                else TaskEventKind.PLAN_CREATED
            ),
            payload={
                "revision": revision,
                "step_count": len(draft.steps),
                "rationale": draft.rationale[:400],
            },
        )
        return plan, draft

    async def _resolve_model(self, session: AsyncSession) -> str | None:
        try:
            models = await self.manager.list_models(refresh=True)
        except Exception:
            models = self.manager.last_models() or []
        names = {m.name for m in models}
        prefs = await ModelRepository(session).get_preferences("ollama")
        preferred = prefs.chat_model if prefs else None
        return await self.manager.resolve_default_model(
            preferred=preferred,
            discovered_names=names,
        )


def _draft_from_plan(plan: AgentPlan) -> AgentPlanDraft:
    steps: list[PlanStep] = []
    for row in sorted(plan.steps, key=lambda s: s.step_index):
        steps.append(
            PlanStep(
                step_id=row.step_id,
                step_index=row.step_index,
                kind=row.kind,
                description=row.description,
                tool_id=row.tool_id,
                tool_input=row.tool_input or {},
                depends_on=row.depends_on or [],
                rationale=row.rationale,
                expected_outcome=row.expected_outcome,
                risk_hint=row.risk_hint,
                timeout_seconds=row.timeout_seconds,
            )
        )
    return AgentPlanDraft(
        rationale=plan.rationale,
        steps=steps,
        missing_information=plan.missing_information or [],
    )