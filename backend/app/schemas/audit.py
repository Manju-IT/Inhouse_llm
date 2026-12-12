"""Audit event schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from ..database.enums import AuditSeverity


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int | None
    conversation_id: int | None
    category: str
    action: str
    actor: str
    severity: AuditSeverity
    message: str
    details: dict[str, Any] | None
    request_id: str | None
    created_at: datetime


class AuditEventList(BaseModel):
    items: list[AuditEventRead]
    total: int