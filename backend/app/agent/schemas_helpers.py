"""Conversion helpers between ORM models and API schemas.

Kept in the agent package so both the task router and any future
execution-focused router can reuse them without duplicating field maps.
No I/O and no business logic — pure data conversion.
"""

from __future__ import annotations

from ..database.models import (
    AgentPlan,
    ExecutionStep,
    TaskEvent,
)
from ..schemas.agent import (
    EvidenceRead,
    ExecutionStepDetailRead,
    PlanRead,
    PlanStepRead,
    TaskEventRead,
)


def _evidence_list(raw) -> list[EvidenceRead] | None:
    if not raw:
        return None
    result: list[EvidenceRead] = []
    for item in raw:
        if isinstance(item, dict):
            result.append(EvidenceRead.model_validate(item))
    return result or None


def execution_step_to_detail(step: ExecutionStep) -> ExecutionStepDetailRead:
    return ExecutionStepDetailRead(
        id=step.id,
        task_id=step.task_id,
        step_index=step.step_index,
        kind=step.kind,
        status=step.status,
        tool_name=step.tool_name,
        input_json=step.input_json,
        output_json=step.output_json,
        error=step.error,
        started_at=step.started_at,
        finished_at=step.finished_at,
        created_at=step.created_at,
        plan_id=step.plan_id,
        plan_step_id=step.plan_step_id,
        observation_status=step.observation_status,
        evidence_json=_evidence_list(step.evidence_json),
        verification_status=step.verification_status,
        verification_summary=step.verification_summary,
        risk_level=step.risk_level,
        scope=step.scope,
        duration_ms=step.duration_ms,
        attempt_number=step.attempt_number,
        invocation_fingerprint=step.invocation_fingerprint,
    )


def plan_step_to_read(row) -> PlanStepRead:
    return PlanStepRead(
        step_id=row.step_id,
        step_index=row.step_index,
        kind=row.kind,
        description=row.description,
        tool_id=row.tool_id,
        tool_input=row.tool_input,
        depends_on=list(row.depends_on or []),
        rationale=row.rationale,
        expected_outcome=row.expected_outcome,
        risk_hint=row.risk_hint,
        timeout_seconds=row.timeout_seconds,
    )


def plan_to_read(plan: AgentPlan) -> PlanRead:
    steps = sorted(plan.steps, key=lambda s: s.step_index)
    return PlanRead(
        id=plan.id,
        task_id=plan.task_id,
        revision=plan.revision,
        rationale=plan.rationale,
        missing_information=list(plan.missing_information or []),
        created_at=plan.created_at,
        steps=[plan_step_to_read(s) for s in steps],
    )


def task_event_to_read(event: TaskEvent) -> TaskEventRead:
    return TaskEventRead(
        seq=event.seq,
        kind=event.kind,
        payload=event.payload or {},
        created_at=event.created_at,
    )