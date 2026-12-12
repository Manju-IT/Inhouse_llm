"""Task and execution-step schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..database.enums import StepKind, StepStatus, TaskStatus


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instruction: str = Field(min_length=1, max_length=20_000)
    conversation_id: int | None = None
    priority: int = Field(default=0, ge=-100, le=100)
    max_iterations: int | None = Field(default=None, ge=1, le=100)
    max_seconds: int | None = Field(default=None, ge=10, le=3600)
    extra: dict[str, Any] | None = None


class TaskCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=2000)


class TaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    public_id: str
    conversation_id: int | None
    instruction: str
    status: TaskStatus
    priority: int
    error: str | None
    result_summary: str | None
    max_iterations: int
    max_seconds: int
    cancel_requested: bool
    cancellation_reason: str | None
    extra: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class TaskList(BaseModel):
    items: list[TaskRead]
    total: int


class ExecutionStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int
    step_index: int
    kind: StepKind
    status: StepStatus
    tool_name: str | None
    input_json: dict[str, Any] | None
    output_json: dict[str, Any] | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class ExecutionStepList(BaseModel):
    items: list[ExecutionStepRead]
    total: int