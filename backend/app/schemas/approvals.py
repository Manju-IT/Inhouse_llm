"""Approval schemas."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..database.enums import ApprovalStatus, RiskLevel


class ApprovalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int | None
    step_id: int | None
    scope: str
    risk_level: RiskLevel
    payload: dict[str, Any]
    status: ApprovalStatus
    requested_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    note: str | None
    expires_at: datetime | None = None

    @field_validator("expires_at")
    @classmethod
    def utc_expiry(cls, value):
        return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


class ApprovalList(BaseModel):
    items: list[ApprovalRead]
    total: int


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["granted", "denied"]
    note: str | None = Field(default=None, max_length=2000)