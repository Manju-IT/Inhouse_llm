"""Schemas for agent execution endpoints.

These mirror the shapes in :mod:`app.agent.contracts` but are kept
independent so that the wire format can evolve without touching the
internal execution layer.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..database.enums import (
    EvidenceKind,
    FinalStatus,
    ObservationStatus,
    PlanStepKind,
    RiskLevel,
    VerificationStatus,
)


class EvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: EvidenceKind
    source: str
    label: str
    details: dict[str, Any] = Field(default_factory=dict)


class PlanStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    step_id: str
    step_index: int
    kind: PlanStepKind
    description: str
    tool_id: str | None
    tool_input: dict[str, Any] | None
    depends_on: list[str]
    rationale: str | None
    expected_outcome: str | None
    risk_hint: RiskLevel | None
    timeout_seconds: int | None


class PlanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int
    revision: int
    rationale: str
    missing_information: list[str]
    created_at: datetime
    steps: list[PlanStepRead]


class PlanList(BaseModel):
    items: list[PlanRead]
    total: int


class ExecutionStepDetailRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int
    step_index: int
    kind: str
    status: str
    tool_name: str | None
    input_json: dict[str, Any] | None
    output_json: dict[str, Any] | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    plan_id: int | None
    plan_step_id: int | None
    observation_status: ObservationStatus | None
    evidence_json: list[EvidenceRead] | None
    verification_status: VerificationStatus | None
    verification_summary: str | None
    risk_level: RiskLevel | None
    scope: str | None
    duration_ms: float | None
    attempt_number: int
    invocation_fingerprint: str | None


class ExecutionStepDetailList(BaseModel):
    items: list[ExecutionStepDetailRead]
    total: int


class TaskEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    seq: int
    kind: str
    payload: dict[str, Any]
    created_at: datetime


class TaskEventList(BaseModel):
    items: list[TaskEventRead]
    total: int


class AgentFinalResultRead(BaseModel):
    status: FinalStatus
    summary: str
    plan_revision: int | None
    evidence: list[EvidenceRead] = Field(default_factory=list)
    steps_executed: int = 0
    tool_calls: int = 0
    duration_ms: float = 0.0