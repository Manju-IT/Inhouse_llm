"""Agent package (Phase 3).

Typed contracts and the execution engine that turns a persisted task into
a verified result. Every tool call, observation, and final result is
persisted and streamed as an event. The agent never executes arbitrary
model-generated code; only registered tools run, and only through the
permission layer.

Modules (added across Phase 3 parts):

- :mod:`.contracts`  Typed plan, invocation, observation, verification
                     and result schemas.
- :mod:`.planner`    LLM-driven plan construction and revision.
- :mod:`.executor`   Bounded execution loop.
- :mod:`.observer`   Tool output → typed observation.
- :mod:`.verifier`   Observation → verification result.
- :mod:`.events`     Event writing and SSE fan-out.
- :mod:`.orchestrator` Top-level entry used by :class:`TaskRunner`.
- :mod:`.service`    Persistence-facing helpers for the executor.
"""

from __future__ import annotations

from .contracts import (
    AgentFinalResult,
    AgentPlanDraft,
    Evidence,
    ExecutionPlan,
    PlanStep,
    ToolInvocation,
    ToolObservation,
    VerificationResult,
)


__all__ = [
    "AgentFinalResult",
    "AgentPlanDraft",
    "Evidence",
    "ExecutionPlan",
    "PlanStep",
    "ToolInvocation",
    "ToolObservation",
    "VerificationResult",
]