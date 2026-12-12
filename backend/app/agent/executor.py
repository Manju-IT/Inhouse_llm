"""Bounded execution loop for a single task.

Same behaviour as Phase 3, with one change: the executor now receives a
:class:`ToolServices` and threads it into the ``ToolContext`` passed to
every tool. Phase 4 tools use ``services.search_service`` and
``services.document_service``; Phase 3 tools do not touch it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..database.enums import (
    FinalStatus,
    ObservationStatus,
    PermissionDecision,
    PlanStepKind,
    StepKind,
    StepStatus,
    TaskEventKind,
    TaskStatus,
    VerificationStatus,
)
from ..database.models import AgentPlan, Task
from ..database.repositories import AgentPlanRepository, TaskRepository
from ..llm.manager import LLMManager
from ..security.redaction import redact
from ..tools.base import (
    Tool,
    ToolContext,
    ToolServices,
)
from ..tools.executor import invoke_tool
from ..tools.registry import ToolRegistry
from .contracts import (
    AgentFinalResult,
    Evidence,
    PlanStep,
    ToolInvocation,
    ToolObservation,
)
from .events import AgentEventWriter
from .observer import observation_summary, observe
from .planner import Planner
from .service import AgentPersistenceService
from .verifier import verify


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExecutorOutcome:
    kind: str  # "paused" | "terminal"
    final_status: FinalStatus | None = None
    summary: str = ""


@dataclass
class _StepResult:
    kind: str  # "continue" | "pause" | "terminal" | "replan"
    observation: ToolObservation | None
    evidence: list[Evidence] | None
    needs_replan: bool
    replan_reason: str
    final_status: FinalStatus | None = None
    summary: str = ""


class AgentExecutor:
    def __init__(
        self,
        *,
        session: AsyncSession,
        settings: Settings,
        registry: ToolRegistry,
        manager: LLMManager,
        event_writer: AgentEventWriter,
        task: Task,
        plan: AgentPlan,
        model_name: str,
        temperature: float,
        context_length: int,
        output_limit: int,
        services: ToolServices | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.registry = registry
        self.manager = manager
        self.events = event_writer
        self.task = task
        self.plan = plan
        self.model_name = model_name
        self.planner = Planner(
            manager=manager,
            registry=registry,
            model_name=model_name,
            temperature=temperature,
            context_length=context_length,
            output_limit=output_limit,
        )
        self.persistence = AgentPersistenceService(session)
        self.task_repo = TaskRepository(session)
        self.plan_repo = AgentPlanRepository(session)
        self.tool_context = ToolContext(
            settings=settings,
            session_factory=settings_session_factory(session),
            registry=registry,
            services=services or ToolServices(),
        )

        self.max_iterations = task.max_iterations
        self.max_seconds = task.max_seconds
        self.deadline = (
            task.started_at + timedelta(seconds=self.max_seconds)
            if task.started_at is not None
            else datetime.now(timezone.utc) + timedelta(seconds=self.max_seconds)
        )

    # ------------------------------------------------------------------
    # Public entry
    # ------------------------------------------------------------------

    async def run(self) -> ExecutorOutcome:
        await self.task_repo.transition(self.task, TaskStatus.RUNNING)
        await self.session.commit()
        await self.events.emit(
            task_id=self.task.id,
            kind=TaskEventKind.TASK_STARTED,
            payload={
                "plan_revision": self.plan.revision,
                "max_iterations": self.max_iterations,
                "max_seconds": self.max_seconds,
            },
        )

        checkpoint = await self.persistence.latest_checkpoint(self.task.id)
        iteration_count = checkpoint.iteration_count if checkpoint else 0
        tool_call_count = checkpoint.tool_call_count if checkpoint else 0
        accumulated_evidence: list[Evidence] = []

        plan_steps = sorted(self.plan.steps, key=lambda s: s.step_index)
        succeeded = await self.persistence.succeeded_plan_step_ids(self.plan.id)

        try:
            while True:
                if await self._refresh_cancellation():
                    return await self._finish_cancelled()
                if datetime.now(timezone.utc) > self.deadline:
                    return await self._finish_failed(
                        summary=f"Exceeded time budget of {self.max_seconds}s."
                    )
                if iteration_count >= self.max_iterations:
                    return await self._finish_budget_exhausted(accumulated_evidence)

                next_step = next(
                    (s for s in plan_steps if s.step_id not in succeeded),
                    None,
                )
                if next_step is None:
                    return await self._finish_completed(
                        accumulated_evidence, iteration_count, tool_call_count
                    )

                iteration_count += 1
                await self.events.emit(
                    task_id=self.task.id,
                    kind=TaskEventKind.STEP_STARTED,
                    payload={
                        "step_id": next_step.step_id,
                        "step_index": next_step.step_index,
                        "kind": next_step.kind.value,
                        "tool_id": next_step.tool_id,
                        "description": next_step.description[:400],
                        "iteration": iteration_count,
                    },
                )

                outcome = await self._execute_step(
                    next_step,
                    tool_call_count=tool_call_count,
                    iteration_count=iteration_count,
                )

                if outcome.kind == "paused":
                    return ExecutorOutcome(kind="paused")
                if outcome.kind == "terminal":
                    return ExecutorOutcome(
                        kind="terminal",
                        final_status=outcome.final_status,
                        summary=outcome.summary,
                    )

                if outcome.observation is not None:
                    if outcome.observation.status == ObservationStatus.SUCCEEDED:
                        succeeded.add(next_step.step_id)
                        if outcome.evidence:
                            accumulated_evidence.extend(outcome.evidence)
                        if next_step.kind == PlanStepKind.TOOL_CALL:
                            tool_call_count += 1
                    elif outcome.observation.status == ObservationStatus.EMPTY:
                        succeeded.add(next_step.step_id)
                    elif outcome.needs_replan:
                        return await self._prepare_replan(
                            replan_reason=outcome.replan_reason,
                            accumulated_evidence=accumulated_evidence,
                            iteration_count=iteration_count,
                            tool_call_count=tool_call_count,
                        )
                    else:
                        return await self._finish_failed(
                            summary=(
                                f"Step {next_step.step_id} could not be "
                                f"completed: {outcome.replan_reason}"
                            )
                        )

        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("executor.unhandled_error")
            return await self._finish_failed(summary=f"Internal error: {exc}")

    # ------------------------------------------------------------------
    # Step execution
    # ------------------------------------------------------------------

    async def _execute_step(
        self,
        plan_step: PlanStep,
        *,
        tool_call_count: int,
        iteration_count: int,
    ) -> _StepResult:
        if plan_step.kind == PlanStepKind.FINAL:
            return await self._execute_final_step(plan_step)
        if plan_step.kind == PlanStepKind.ASK_USER:
            return await self._execute_ask_user_step(plan_step)

        tool_cls = self.registry.get(plan_step.tool_id or "")
        if tool_cls is None:
            return await self._fail_step_and_request_replan(
                plan_step,
                reason=f"Tool '{plan_step.tool_id}' is not registered.",
            )

        try:
            arguments = tool_cls.input_schema.model_validate(plan_step.tool_input or {})
        except Exception as exc:
            return await self._fail_step_and_request_replan(
                plan_step,
                reason=f"Arguments do not match {tool_cls.id} schema: {exc}",
            )
        invocation = ToolInvocation.create(
            tool_cls.id, arguments.model_dump(mode="json")
        )

        from ..services.permissions import PermissionService

        permission = PermissionService(self.session)
        await permission.expire_stale()
        decision = await permission.decide(tool_cls=tool_cls, arguments=arguments)

        if decision.decision == PermissionDecision.DENY:
            return await self._fail_step_permanent(
                plan_step,
                tool_cls=tool_cls,
                reason=f"Permission denied ({decision.reason}).",
                fingerprint=invocation.fingerprint,
            )

        if decision.decision == PermissionDecision.REQUIRE_APPROVAL:
            grant = await permission.find_grant(
                fingerprint=invocation.fingerprint, task_id=self.task.id
            )
            if grant is None:
                return await self._pause_for_approval(
                    plan_step,
                    tool_cls=tool_cls,
                    arguments=arguments,
                    fingerprint=invocation.fingerprint,
                )
            await self.events.emit(
                task_id=self.task.id,
                kind=TaskEventKind.APPROVAL_DECIDED,
                payload={
                    "approval_id": grant.id,
                    "status": grant.status,
                    "reused": True,
                },
            )

        await self.events.emit(
            task_id=self.task.id,
            kind=TaskEventKind.TOOL_EXECUTING,
            payload={
                "step_id": plan_step.step_id,
                "tool_id": tool_cls.id,
                "fingerprint": invocation.fingerprint[:16],
            },
        )

        plan_step_row = await self.plan_repo.get_plan_step(
            self.plan.id, plan_step.step_id
        )
        exec_step = await self.persistence.record_step(
            task_id=self.task.id,
            step_index=await self._next_exec_step_index(),
            kind=StepKind.TOOL_CALL,
            status=StepStatus.RUNNING,
            plan_id=self.plan.id,
            plan_step_id=plan_step_row.id if plan_step_row else None,
            tool_name=tool_cls.id,
            input_json=arguments.model_dump(mode="json"),
            risk_level=tool_cls.risk.value,
            scope=tool_cls.scope_candidates(arguments)[0],
            invocation_fingerprint=invocation.fingerprint,
        )
        await self.session.commit()

        result = await invoke_tool(
            tool_cls=tool_cls,
            raw_arguments=arguments.model_dump(mode="json"),
            context=self.tool_context,
            timeout_override=plan_step.timeout_seconds,
        )
        observation = observe(tool_cls=tool_cls, result=result)
        verification = verify(tool_cls=tool_cls, observation=observation)

        exec_status = (
            StepStatus.SUCCEEDED
            if observation.status
            in (
                ObservationStatus.SUCCEEDED,
                ObservationStatus.EMPTY,
                ObservationStatus.UNVERIFIED,
            )
            else StepStatus.FAILED
        )
        await self.persistence.complete_step(
            exec_step,
            status=exec_status,
            observation_status=observation.status,
            output_json=observation.data,
            error=observation.error_message,
            evidence=observation.evidence,
            verification_status=verification.status,
            verification_summary=verification.summary,
            duration_ms=observation.duration_ms,
        )
        await self.session.commit()

        await self.events.emit(
            task_id=self.task.id,
            kind=TaskEventKind.OBSERVATION_RECEIVED,
            payload={
                "step_id": plan_step.step_id,
                "status": observation.status.value,
                "summary": observation_summary(observation),
                "duration_ms": observation.duration_ms,
                "evidence_count": len(observation.evidence),
            },
        )

        await self.persistence.write_checkpoint(
            task_id=self.task.id,
            plan_revision=self.plan.revision,
            next_step_index=plan_step.step_index + 1,
            iteration_count=iteration_count,
            tool_call_count=tool_call_count
            + (1 if observation.status == ObservationStatus.SUCCEEDED else 0),
            last_observation_status=observation.status,
            state={"last_step_id": plan_step.step_id},
        )
        await self.session.commit()

        if observation.status == ObservationStatus.SUCCEEDED:
            await self.events.emit(
                task_id=self.task.id,
                kind=TaskEventKind.STEP_COMPLETED,
                payload={
                    "step_id": plan_step.step_id,
                    "status": observation.status.value,
                    "verification": verification.status.value,
                    "summary": verification.summary,
                },
            )
            return _StepResult(
                kind="continue",
                observation=observation,
                evidence=verification.evidence,
                needs_replan=False,
                replan_reason="",
            )

        if observation.status == ObservationStatus.EMPTY:
            await self.events.emit(
                task_id=self.task.id,
                kind=TaskEventKind.STEP_COMPLETED,
                payload={
                    "step_id": plan_step.step_id,
                    "status": observation.status.value,
                    "summary": "empty result",
                },
            )
            return _StepResult(
                kind="continue",
                observation=observation,
                evidence=None,
                needs_replan=False,
                replan_reason="",
            )

        if observation.status == ObservationStatus.UNVERIFIED:
            await self.events.emit(
                task_id=self.task.id,
                kind=TaskEventKind.VERIFICATION_FAILED,
                payload={"step_id": plan_step.step_id, "summary": verification.summary},
            )
            return _StepResult(
                kind="continue",
                observation=observation,
                evidence=observation.evidence,
                needs_replan=False,
                replan_reason="",
            )

        if observation.status == ObservationStatus.CANCELLED:
            return _StepResult(
                kind="terminal",
                observation=None,
                evidence=None,
                needs_replan=False,
                replan_reason="cancelled",
                final_status=FinalStatus.CANCELLED,
                summary="The step was cancelled.",
            )

        await self.events.emit(
            task_id=self.task.id,
            kind=TaskEventKind.STEP_FAILED,
            payload={
                "step_id": plan_step.step_id,
                "error_code": observation.error_code,
                "error_message": observation.error_message,
            },
        )

        if observation.status == ObservationStatus.TIMEOUT:
            return await self._fail_step_and_request_replan(
                plan_step,
                reason=observation.error_message or "Step timed out.",
            )
        if observation.status == ObservationStatus.FAILED_PERMANENT:
            return await self._fail_step_permanent(
                plan_step,
                tool_cls=tool_cls,
                reason=observation.error_message or "Tool failed.",
                fingerprint=invocation.fingerprint,
            )
        return await self._fail_step_and_request_replan(
            plan_step,
            reason=observation.error_message or "Recoverable failure.",
        )

    # --- remaining methods unchanged from Phase 3 ---

    async def _execute_final_step(self, plan_step: PlanStep) -> _StepResult:
        summary = plan_step.description.strip() or "Completed."
        evidence: list[Evidence] = []
        await self.persistence.finalize_task(
            self.task,
            status=TaskStatus.COMPLETED.value,
            summary=summary,
            extra={"agent_result": self._compose_final_payload(
                FinalStatus.COMPLETED, summary, evidence,
                steps_executed=plan_step.step_index + 1, tool_calls=0,
            )},
        )
        await self.session.commit()
        await self.events.emit(
            task_id=self.task.id,
            kind=TaskEventKind.TASK_COMPLETED,
            payload={"summary": summary, "status": "completed"},
        )
        return _StepResult(
            kind="terminal", observation=None, evidence=evidence,
            needs_replan=False, replan_reason="",
            final_status=FinalStatus.COMPLETED, summary=summary,
        )

    async def _execute_ask_user_step(self, plan_step: PlanStep) -> _StepResult:
        question = plan_step.description.strip() or "The agent needs more information."
        await self.persistence.finalize_task(
            self.task,
            status=TaskStatus.INTERRUPTED.value,
            summary=question,
            extra={"agent_result": self._compose_final_payload(
                FinalStatus.NEEDS_USER_INPUT, question, [],
                steps_executed=plan_step.step_index + 1, tool_calls=0,
            )},
        )
        await self.session.commit()
        await self.events.emit(
            task_id=self.task.id,
            kind=TaskEventKind.TASK_COMPLETED,
            payload={"summary": question, "status": "needs_user_input"},
        )
        return _StepResult(
            kind="terminal", observation=None, evidence=None,
            needs_replan=False, replan_reason="",
            final_status=FinalStatus.NEEDS_USER_INPUT, summary=question,
        )

    async def _pause_for_approval(
        self,
        plan_step: PlanStep,
        *,
        tool_cls: type[Tool],
        arguments: BaseModel,
        fingerprint: str,
    ) -> _StepResult:
        from ..services.permissions import PermissionService

        plan_step_row = await self.plan_repo.get_plan_step(
            self.plan.id, plan_step.step_id
        )
        approval = await PermissionService(self.session).request_approval(
            task_id=self.task.id,
            step_id=None,
            tool_cls=tool_cls,
            arguments=arguments,
            fingerprint=fingerprint,
            extra_payload={
                "step_id": plan_step.step_id,
                "step_index": plan_step.step_index,
            },
        )
        await self.persistence.record_step(
            task_id=self.task.id,
            step_index=await self._next_exec_step_index(),
            kind=StepKind.TOOL_CALL,
            status=StepStatus.PENDING,
            plan_id=self.plan.id,
            plan_step_id=plan_step_row.id if plan_step_row else None,
            tool_name=tool_cls.id,
            input_json=arguments.model_dump(mode="json"),
            risk_level=tool_cls.risk.value,
            scope=tool_cls.scope_candidates(arguments)[0],
            invocation_fingerprint=fingerprint,
        )
        await self.task_repo.transition(self.task, TaskStatus.WAITING_FOR_APPROVAL)
        await self.session.commit()
        await self.events.emit(
            task_id=self.task.id,
            kind=TaskEventKind.APPROVAL_REQUESTED,
            payload={
                "approval_id": approval.id,
                "step_id": plan_step.step_id,
                "tool_id": tool_cls.id,
                "risk": tool_cls.risk.value,
                "scope": approval.scope,
                "expires_at": approval.expires_at.isoformat()
                if approval.expires_at else None,
            },
        )
        return _StepResult(
            kind="pause", observation=None, evidence=None,
            needs_replan=False, replan_reason="awaiting_approval",
        )

    async def _fail_step_permanent(
        self,
        plan_step: PlanStep,
        *,
        tool_cls: type[Tool],
        reason: str,
        fingerprint: str,
    ) -> _StepResult:
        plan_step_row = await self.plan_repo.get_plan_step(
            self.plan.id, plan_step.step_id
        )
        exec_step = await self.persistence.record_step(
            task_id=self.task.id,
            step_index=await self._next_exec_step_index(),
            kind=StepKind.TOOL_CALL,
            status=StepStatus.RUNNING,
            plan_id=self.plan.id,
            plan_step_id=plan_step_row.id if plan_step_row else None,
            tool_name=tool_cls.id,
            input_json=plan_step.tool_input,
            risk_level=tool_cls.risk.value,
            scope=tool_cls.scope_candidates(None)[0],
            invocation_fingerprint=fingerprint,
        )
        await self.persistence.complete_step(
            exec_step,
            status=StepStatus.FAILED,
            observation_status=ObservationStatus.FAILED_PERMANENT,
            error=reason,
        )
        await self.session.commit()
        return await self._fail_step_and_request_replan(plan_step, reason=reason)

    async def _fail_step_and_request_replan(
        self, plan_step: PlanStep, *, reason: str
    ) -> _StepResult:
        return _StepResult(
            kind="replan", observation=None, evidence=None,
            needs_replan=True,
            replan_reason=f"Step {plan_step.step_id}: {reason}",
        )

    async def _prepare_replan(
        self,
        *,
        replan_reason: str,
        accumulated_evidence: list[Evidence],
        iteration_count: int,
        tool_call_count: int,
    ) -> ExecutorOutcome:
        await self.events.emit(
            task_id=self.task.id,
            kind=TaskEventKind.REPLANNING,
            payload={"reason": replan_reason, "iteration_count": iteration_count},
        )
        await self.persistence.write_checkpoint(
            task_id=self.task.id,
            plan_revision=self.plan.revision,
            next_step_index=None,
            iteration_count=iteration_count,
            tool_call_count=tool_call_count,
            last_observation_status=None,
            state={
                "needs_replan": True,
                "replan_reason": replan_reason,
                "evidence": [e.model_dump(mode="json") for e in accumulated_evidence],
            },
        )
        await self.task_repo.transition(self.task, TaskStatus.QUEUED)
        await self.session.commit()
        return ExecutorOutcome(
            kind="paused", final_status=None,
            summary=f"Replanning after: {replan_reason}",
        )

    async def _finish_completed(
        self,
        accumulated_evidence: list[Evidence],
        iteration_count: int,
        tool_call_count: int,
    ) -> ExecutorOutcome:
        summary = (
            f"Completed {len(self.plan.steps)} plan step(s). "
            f"Collected {len(accumulated_evidence)} evidence item(s)."
        )
        await self.persistence.finalize_task(
            self.task,
            status=TaskStatus.COMPLETED.value,
            summary=summary,
            extra={"agent_result": self._compose_final_payload(
                FinalStatus.COMPLETED, summary, accumulated_evidence,
                steps_executed=iteration_count, tool_calls=tool_call_count,
            )},
        )
        await self.session.commit()
        await self.events.emit(
            task_id=self.task.id,
            kind=TaskEventKind.TASK_COMPLETED,
            payload={
                "summary": summary, "status": "completed",
                "evidence_count": len(accumulated_evidence),
            },
        )
        return ExecutorOutcome(
            kind="terminal", final_status=FinalStatus.COMPLETED, summary=summary,
        )

    async def _finish_budget_exhausted(
        self, accumulated_evidence: list[Evidence]
    ) -> ExecutorOutcome:
        summary = (
            "Reached the maximum number of execution iterations before the "
            "objective was completed."
        )
        status = (
            TaskStatus.PARTIALLY_COMPLETED.value
            if accumulated_evidence else TaskStatus.FAILED.value
        )
        final_status = (
            FinalStatus.PARTIALLY_COMPLETED
            if accumulated_evidence else FinalStatus.FAILED
        )
        await self.persistence.finalize_task(
            self.task, status=status, summary=summary,
            extra={"agent_result": self._compose_final_payload(
                final_status, summary, accumulated_evidence,
                steps_executed=self.max_iterations,
                tool_calls=len(accumulated_evidence),
            )},
        )
        await self.session.commit()
        kind = (
            TaskEventKind.TASK_PARTIALLY_COMPLETED
            if accumulated_evidence else TaskEventKind.TASK_FAILED
        )
        await self.events.emit(
            task_id=self.task.id, kind=kind,
            payload={"summary": summary, "status": status},
        )
        return ExecutorOutcome(
            kind="terminal", final_status=final_status, summary=summary,
        )

    async def _finish_cancelled(self) -> ExecutorOutcome:
        await self.persistence.finalize_task(
            self.task, status=TaskStatus.CANCELLED.value,
            summary="The task was cancelled.",
            extra={"agent_result": self._compose_final_payload(
                FinalStatus.CANCELLED, "The task was cancelled.", [],
                steps_executed=0, tool_calls=0,
            )},
        )
        await self.session.commit()
        await self.events.emit(
            task_id=self.task.id, kind=TaskEventKind.TASK_CANCELLED,
            payload={"reason": self.task.cancellation_reason or "user_requested"},
        )
        return ExecutorOutcome(
            kind="terminal", final_status=FinalStatus.CANCELLED, summary="Cancelled.",
        )

    async def _finish_failed(self, *, summary: str) -> ExecutorOutcome:
        await self.persistence.finalize_task(
            self.task, status=TaskStatus.FAILED.value, summary=summary,
            extra={"agent_result": self._compose_final_payload(
                FinalStatus.FAILED, summary, [],
                steps_executed=0, tool_calls=0,
            )},
        )
        await self.session.commit()
        await self.events.emit(
            task_id=self.task.id, kind=TaskEventKind.TASK_FAILED,
            payload={"summary": summary},
        )
        return ExecutorOutcome(
            kind="terminal", final_status=FinalStatus.FAILED, summary=summary,
        )

    async def _next_exec_step_index(self) -> int:
        from sqlalchemy import func, select
        from ..database.models import ExecutionStep

        stmt = select(func.coalesce(func.max(ExecutionStep.step_index), -1)).where(
            ExecutionStep.task_id == self.task.id
        )
        current = (await self.session.execute(stmt)).scalar_one()
        return int(current or 0) + 1 if current is not None else 0

    async def _refresh_cancellation(self) -> bool:
        await self.session.refresh(self.task, attribute_names=["cancel_requested"])
        return bool(self.task.cancel_requested)

    def _compose_final_payload(
        self,
        status: FinalStatus,
        summary: str,
        evidence: list[Evidence],
        *,
        steps_executed: int,
        tool_calls: int,
    ) -> dict[str, Any]:
        payload = AgentFinalResult(
            status=status.value, summary=summary,
            plan_revision=self.plan.revision, evidence=evidence,
            steps_executed=steps_executed, tool_calls=tool_calls, duration_ms=0.0,
        )
        return payload.model_dump(mode="json")


def settings_session_factory(session: AsyncSession):
    """Return an async factory yielding the executor's own session."""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _factory():
        yield session

    return _factory