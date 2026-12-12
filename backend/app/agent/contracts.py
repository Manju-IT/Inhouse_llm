"""Typed contracts for the agent execution layer.

These types are what the planner produces, what the executor manipulates,
and what the API serializes. They are distinct from the ORM models (which
persist the same data) and from the LLM contracts (which describe model
I/O). Conversion between the layers is explicit.

Design rules:

- No ``dict[str, Any]`` at the top level of any contract.
- Free-form payloads are typed as ``dict[str, Any]`` **only** where the
  value is user-defined data (tool arguments, observation data) — never
  for control structures.
- ``PlanStep.rationale`` is a short, user-visible sentence. It is **not**
  chain-of-thought and must never expose model reasoning tokens.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..database.enums import (
    EvidenceKind,
    ObservationStatus,
    PlanStepKind,
    RiskLevel,
    VerificationStatus,
)


# --- Plan --------------------------------------------------------------


class PlanStep(BaseModel):
    """One proposed step inside an :class:`ExecutionPlan`."""

    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(min_length=1, max_length=64)
    step_index: int = Field(ge=0, le=500)
    kind: PlanStepKind
    description: str = Field(min_length=1, max_length=2000)
    tool_id: str | None = Field(default=None, max_length=200)
    tool_input: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    rationale: str | None = Field(default=None, max_length=500)
    expected_outcome: str | None = Field(default=None, max_length=1000)
    risk_hint: RiskLevel | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)


class ExecutionPlan(BaseModel):
    """A complete plan revision produced by the planner."""

    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1, le=1000)
    rationale: str = Field(default="", max_length=2000)
    steps: list[PlanStep] = Field(default_factory=list, max_length=64)
    missing_information: list[str] = Field(default_factory=list, max_length=32)


class AgentPlanDraft(BaseModel):
    """What the planner returns before persistence."""

    model_config = ConfigDict(extra="forbid")

    rationale: str = Field(default="", max_length=2000)
    steps: list[PlanStep] = Field(default_factory=list, max_length=64)
    missing_information: list[str] = Field(default_factory=list, max_length=32)


# --- Evidence ----------------------------------------------------------


class Evidence(BaseModel):
    """A concrete, verifiable pointer supporting a result claim.

    The agent must be able to produce evidence for its assertions. The
    executor populates evidence from tool observations; the verifier
    checks it; the API returns it; the frontend renders it.
    """

    model_config = ConfigDict(extra="forbid")

    kind: EvidenceKind
    source: str = Field(min_length=1, max_length=2000)
    label: str = Field(min_length=1, max_length=500)
    details: dict[str, Any] = Field(default_factory=dict)


# --- Invocation --------------------------------------------------------


def compute_invocation_fingerprint(
    tool_id: str, arguments: dict[str, Any]
) -> str:
    """Deterministic SHA-256 fingerprint of a proposed invocation.

    Used to bind approvals to exact arguments: a model that alters
    arguments after approval produces a different fingerprint and the
    invocation is rejected.
    """
    canonical = json.dumps(
        arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    material = f"{tool_id}:{canonical}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


class ToolInvocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_id: str = Field(min_length=1, max_length=200)
    arguments: dict[str, Any] = Field(default_factory=dict)
    fingerprint: str = Field(min_length=64, max_length=64)

    @classmethod
    def create(cls, tool_id: str, arguments: dict[str, Any]) -> "ToolInvocation":
        return cls(
            tool_id=tool_id,
            arguments=arguments,
            fingerprint=compute_invocation_fingerprint(tool_id, arguments),
        )


# --- Observation -------------------------------------------------------


class ToolObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ObservationStatus
    data: dict[str, Any] | None = None
    error_code: str | None = Field(default=None, max_length=128)
    error_message: str | None = Field(default=None, max_length=2000)
    duration_ms: float = Field(default=0.0, ge=0.0)
    evidence: list[Evidence] = Field(default_factory=list)


# --- Verification ------------------------------------------------------


class VerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: VerificationStatus
    summary: str = Field(default="", max_length=2000)
    evidence: list[Evidence] = Field(default_factory=list)


# --- Execution state ---------------------------------------------------


class AgentExecutionState(BaseModel):
    """In-memory state of the running executor for a single task.

    Persisted as a JSON blob inside recovery checkpoints. Never returned
    to clients directly — the API serializes a sanitized projection.
    """

    model_config = ConfigDict(extra="forbid")

    task_id: int
    current_plan_revision: int = 1
    current_step_index: int = 0
    iteration_count: int = 0
    tool_call_count: int = 0
    started_at: datetime
    deadline_at: datetime | None = None
    last_observation_at: datetime | None = None
    seen_fingerprints: list[str] = Field(default_factory=list)


# --- Final result ------------------------------------------------------


class AgentFinalResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str  # FinalStatus value
    summary: str = Field(default="", max_length=4000)
    plan_revision: int | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    steps_executed: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    duration_ms: float = Field(default=0.0, ge=0.0)


# --- Recovery ----------------------------------------------------------


class RecoveryCheckpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: int
    iteration_count: int = 0
    tool_call_count: int = 0
    plan_revision: int = 1
    next_step_index: int | None = None
    last_observation_status: ObservationStatus | None = None
    created_at: datetime