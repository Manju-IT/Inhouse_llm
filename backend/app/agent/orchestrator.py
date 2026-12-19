"""Top-level orchestrator.

Phase 7 adds ``desktop_manager`` so desktop tools can reach it through
``ToolServices``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import traceback
import sys
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..database.enums import FinalStatus, TaskEventKind, TaskStatus
from ..database.models import AgentPlan, Task
from ..database.repositories import (
    AgentPlanRepository,
    ModelRepository,
    TaskRepository, TaskEventRepository,
)
from ..llm.manager import LLMManager
from ..llm.errors import ProviderError
from ..tools.base import ToolServices
from ..tools.registry import ToolRegistry
from .contracts import AgentPlanDraft, PlanStep
from .adaptive import RATIONALE as ADAPTIVE_RATIONALE, history_for, next_action
from .events import AgentEventWriter, EventBus
from .executor import AgentExecutor
from .planner import Planner, PlanValidationError
from .intent_router import filename_plan, desktop_plan
from .browser_route import browser_plan
from .email_route import email_plan
from .composed_route import composed_plan
from .federated_route import federated_plan
from .recovery import ResumeAction, decide_resume
from .service import AgentPersistenceService


if TYPE_CHECKING:  # pragma: no cover
    from ..browser.manager import BrowserSessionManager
    from ..desktop.manager import DesktopManager
    from ..documents.registry import ExtractorRegistry
    from ..integrations.attachments import AttachmentService
    from ..integrations.registry import IntegrationRegistry
    from ..search.service import SearchService
    from ..services.document_service import DocumentService


logger = logging.getLogger(__name__)


_DEFAULT_TEMPERATURE = 0.3
_DEFAULT_CONTEXT = 4096
_DEFAULT_OUTPUT = 384
_DIAGNOSTIC_BUILD = "phase12-composed-mail-20261218"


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
        desktop_manager: "DesktopManager | None" = None,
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
        self.desktop_manager = desktop_manager

    def _services(self) -> ToolServices:
        return ToolServices(
            extractor_registry=self.extractor_registry,
            search_service=self.search_service,
            document_service=self.document_service,
            browser_manager=self.browser_manager,
            integration_registry=self.integration_registry,
            attachment_service=self.attachment_service,
            desktop_manager=self.desktop_manager,
        )

    async def run(self, task_id: int) -> None:
        started = time.monotonic()
        async with self.session_factory() as session:
            task = await session.get(Task, task_id)
            if task is None:
                return
            # Count active execution time across adaptive revisions, but
            # exclude time waiting in the queue or for user confirmation.
            prior_elapsed = float((task.extra or {}).get("agent_active_seconds", 0))
            budget = max(0.01, task.max_seconds - prior_elapsed)
        try:
            logger.info("agent.execution.start task_id=%s budget=%s", task_id, budget)
            # Poll cancellation independently of model latency. Cancelling a
            # native action cannot undo input already delivered.
            async def watch_cancel():
                while True:
                    async with self.session_factory() as check:
                        current = await check.get(Task, task_id)
                        if current is None or current.cancel_requested:
                            return
                    await asyncio.sleep(1)
            execution = asyncio.create_task(self._run_task(task_id))
            watcher = asyncio.create_task(watch_cancel())
            try:
                done, _ = await asyncio.wait({execution, watcher}, timeout=budget, return_when=asyncio.FIRST_COMPLETED)
                if execution in done:
                    await execution
                elif watcher in done:
                    await watcher
                    execution.cancel()
                    await asyncio.gather(execution, return_exceptions=True)
                    await self._record_failure(task_id, "Cancelled by user. Review any partially completed desktop action.")
                else:
                    raise asyncio.TimeoutError()
            finally:
                for work in (execution, watcher):
                    if not work.done():
                        work.cancel()
                await asyncio.gather(execution, watcher, return_exceptions=True)
        except asyncio.TimeoutError:
            logger.exception("agent.execution.timeout task_id=%s", task_id)
            await self._record_failure(task_id, f"Execution exceeded its remaining time budget ({budget:.0f} seconds).", include_stage=True)
        except Exception as exc:
            logger.exception("agent.execution.failed task_id=%s", task_id)
            # Independent diagnostic channel, even if logging is disabled.
            print(f"AGENT EXECUTION EXCEPTION task_id={task_id}", file=sys.stderr, flush=True)
            traceback.print_exc(file=sys.stderr)
            sys.stderr.flush()
            await self._record_failure(task_id, f"Internal execution error ({type(exc).__name__}). See backend log.")
        finally:
            try:
                async with self.session_factory() as accounting:
                    current = await accounting.get(Task, task_id)
                    if current and current.status in {TaskStatus.QUEUED.value, TaskStatus.WAITING_FOR_APPROVAL.value}:
                        current.extra = {**(current.extra or {}), "agent_active_seconds": prior_elapsed + time.monotonic() - started}
                        await accounting.commit()
            except Exception:
                logger.exception("agent.budget_accounting_failed task=%s", task_id)

    async def _record_failure(self, task_id: int, summary: str, *, include_stage: bool = False) -> None:
        from .task_recovery import record_terminal_failure
        await record_terminal_failure(self.session_factory, task_id, summary, bus=self.event_bus, include_stage=include_stage)

    async def _run_task(self, task_id: int) -> None:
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

            writer = AgentEventWriter(session, self.event_bus)
            await TaskRepository(session).transition(task, TaskStatus.RUNNING)
            await session.commit()
            await writer.phase(task.id, "routing", "Inspecting the objective.", build=_DIAGNOSTIC_BUILD)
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

            direct = composed_plan(task.instruction) or federated_plan(task.instruction) or browser_plan(task.instruction) or email_plan(task.instruction) or filename_plan(task.instruction) or desktop_plan(task.instruction)
            if direct is not None:
                ids = [step.tool_id for step in direct.steps if step.tool_id]
                missing = [tool_id for tool_id in ids if self.registry.get(tool_id) is None]
                desktop = any(tool_id.startswith("desktop.") for tool_id in ids)
                await writer.phase(task.id, "direct_preflight", "Checking direct tool availability.", tools=ids, model_required=False)
                reason = None
                if desktop and not self.settings.enable_desktop_automation:
                    reason = "Desktop automation is disabled. Set PERSONALOS_ENABLE_DESKTOP_AUTOMATION=true in backend/.env and restart."
                elif missing:
                    reason = "Required tools not registered: " + ", ".join(missing) + ". Check backend startup and patch installation."
                elif desktop and self.desktop_manager is None:
                    reason = "Desktop manager did not initialize. Check backend startup logs."
                elif any(t == "filesystem.search_files" for t in ids) and self.search_service is None:
                    reason = "Local search service did not initialize."
                if reason:
                    logger.error("agent.direct_unavailable: %s", reason)
                    await AgentPersistenceService(session).finalize_task(task, status=TaskStatus.FAILED.value, summary=reason)
                    await session.commit()
                    await AgentEventWriter(session, self.event_bus).emit(task_id=task.id, kind=TaskEventKind.TASK_FAILED, payload={"summary": reason})
                    return
                await writer.phase(task.id, "direct_route", "Direct tool route; Ollama is not needed.", tools=ids, model_required=False)
            else:
                await writer.phase(task.id, "model_route", "Objective requires a local model plan.", model_required=True)
            needs_replan = bool(latest_checkpoint and latest_checkpoint.state_json and latest_checkpoint.state_json.get("needs_replan") and (latest_plan is None or latest_checkpoint.plan_revision == latest_plan.revision))
            direct_resume = bool(direct and latest_plan and not needs_replan and latest_plan.rationale == direct.rationale)
            if direct and (latest_plan is None or direct_resume):
                model_name = ""  # Executor does not invoke a model for direct plans.
                if latest_plan is None:
                    plan, _draft = await self._persist_plan(session=session, task=task, plan_repo=plan_repo, draft=direct, event_writer=AgentEventWriter(session, self.event_bus))
                else:
                    plan = latest_plan
            else:
                # Never silently send a recognized direct action to a model after a
                # failed/foreign previous plan. The user can submit a new task.
                if direct is not None:
                    reason = "Previous direct workflow needs review. Start a new task; no model fallback or automatic replay."
                    await persistence.finalize_task(task, status=TaskStatus.FAILED.value, summary=reason)
                    await session.commit()
                    await writer.emit(task_id=task.id, kind=TaskEventKind.TASK_FAILED, payload={"summary": reason})
                    return
                await writer.phase(task.id, "model_discovery", "Resolving the selected planning model.")
                try:
                    model_name = await asyncio.wait_for(self._resolve_model(session), timeout=15)
                except (asyncio.TimeoutError, ProviderError) as exc:
                    reason = "Model discovery timed out after 15 seconds." if isinstance(exc, asyncio.TimeoutError) else f"Model discovery failed: {exc.message}"
                    await persistence.finalize_task(task, status=TaskStatus.FAILED.value, summary=reason)
                    await session.commit()
                    await writer.emit(task_id=task.id, kind=TaskEventKind.TASK_FAILED, payload={"summary": reason})
                    return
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

                await writer.phase(task.id, "model_planning", f"Preparing a plan with {model_name}.", model=model_name)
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
            await writer.phase(task.id, "execution", "Executing the persisted plan.", model_required=bool(model_name))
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
        task_id_for_failure = task.id
        async def progress(stage: str, message: str) -> None:
            await writer.phase(task_id_for_failure, stage, message, model=model_name)

        planner = Planner(
            manager=self.manager,
            registry=self.registry,
            model_name=model_name,
            temperature=temperature,
            context_length=context_length,
            output_limit=output_limit,
            progress=progress,
        )
        persistence = AgentPersistenceService(session)
        writer = AgentEventWriter(session, self.event_bus)

        needs_replan = bool(
            latest_checkpoint
            and latest_checkpoint.state_json
            and latest_checkpoint.state_json.get("needs_replan")
            and (latest_plan is None or latest_checkpoint.plan_revision == latest_plan.revision)
        )

        try:
            if latest_plan is None and re.match(r"^\s*(explain|define|describe|what is|what are)\b", task.instruction, re.I):
                draft = await asyncio.wait_for(planner.plan(task=task), timeout=self.settings.agent_planner_timeout_seconds)
                return await self._persist_plan(session=session, task=task, plan_repo=plan_repo, draft=draft, event_writer=writer)
            if latest_plan is None or (needs_replan and latest_plan.rationale == ADAPTIVE_RATIONALE):
                history = await history_for(session, task.id)
                instruction = task.instruction
                await session.commit()  # no database transaction across inference
                draft = await asyncio.wait_for(next_action(
                    manager=self.manager, registry=self.registry, model=model_name,
                    instruction=instruction, history=history, context_length=context_length,
                    output_limit=output_limit, progress=progress,
                    desktop_enabled=self.settings.enable_desktop_automation,
                    precondition_failure=(latest_checkpoint.state_json or {}).get("precondition_failure") if needs_replan and latest_checkpoint else None,
                ), timeout=self.settings.agent_planner_timeout_seconds)
                await session.refresh(task, attribute_names=["cancel_requested"])
                if task.cancel_requested:
                    await session.rollback()
                    await self._record_failure(task_id_for_failure, "Task cancelled before executing the proposed action.")
                    return None, None
                return await self._persist_plan(
                    session=session,
                    task=task,
                    plan_repo=plan_repo,
                    draft=draft,
                    event_writer=writer,
                    is_replan=latest_plan is not None,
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
                draft = await asyncio.wait_for(planner.replan(
                    task=task,
                    previous_plan=_draft_from_plan(latest_plan),
                    observations=observations,
                    replan_reason=state.get("replan_reason", "unknown"),
                    remaining_iterations=max(
                        1,
                        task.max_iterations
                        - (latest_checkpoint.iteration_count or 0),
                    ),
                ), timeout=self.settings.agent_planner_timeout_seconds)
                return await self._persist_plan(
                    session=session,
                    task=task,
                    plan_repo=plan_repo,
                    draft=draft,
                    event_writer=writer,
                    is_replan=True,
                )
            return latest_plan, _draft_from_plan(latest_plan)

        except (PlanValidationError, asyncio.TimeoutError) as exc:
            message = exc.message if isinstance(exc, PlanValidationError) else f"Planning exceeded {self.settings.agent_planner_timeout_seconds:g} seconds. The last model phase is shown above."
            await session.rollback()
            await self._record_failure(task_id_for_failure, f"Planner failed: {message}")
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
            models = self.manager.last_models() or await self.manager.list_models(refresh=True)
        except ProviderError:
            models = self.manager.last_models()
            if not models:
                raise
        names = {m.name for m in models if m.capabilities.embeddings is not True or m.capabilities.text_generation is True}
        prefs = await ModelRepository(session).get_preferences("ollama")
        preferred = (prefs.planner_model or prefs.chat_model) if prefs else None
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