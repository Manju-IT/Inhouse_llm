"""Permission service used by the agent executor.

Wraps :mod:`app.security.permissions` and manages approval records:

- ``decide`` — evaluate a tool invocation against policies and risk.
- ``request_approval`` — persist a pending approval bound to a specific
  invocation fingerprint.
- ``find_grant`` — return a valid grant for a fingerprint, if one exists.
  Used by the executor to skip re-approval when the same action is
  proposed again within the approval's TTL.
- ``expire_stale`` — transition stale pending approvals to ``expired``.

Approvals are bound to ``(tool_id, canonical_json(arguments))`` via
``invocation_fingerprint``. This is the mechanism that prevents a model
from changing arguments after approval: the executor recomputes the
fingerprint at execution time and rejects a mismatch.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database.enums import (
    ApprovalStatus,
    ObservationStatus,
    PermissionDecision,
    RiskLevel,
)
from ..database.models import Approval
from ..security.permissions import (
    PermissionContext,
    evaluate_candidates,
)
from ..security.risk import is_prohibited, requires_approval
from ..tools.base import Tool


logger = logging.getLogger(__name__)


_DEFAULT_APPROVAL_TTL_SECONDS = 900  # 15 minutes


@dataclass(frozen=True)
class PermissionDecisionResult:
    decision: PermissionDecision
    matching_scope: str | None
    reason: str
    risk: RiskLevel


class PermissionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Decision
    # ------------------------------------------------------------------

    async def decide(
        self,
        *,
        tool_cls: type[Tool],
        arguments: BaseModel | None,
    ) -> PermissionDecisionResult:
        if is_prohibited(tool_cls.risk):
            return PermissionDecisionResult(
                decision=PermissionDecision.DENY,
                matching_scope=None,
                reason="risk:prohibited",
                risk=tool_cls.risk,
            )

        candidates = tool_cls.scope_candidates(arguments)
        contexts = [
            PermissionContext(scope=scope, risk=tool_cls.risk)
            for scope in candidates
        ]
        decision = await evaluate_candidates(self.session, contexts)

        matching_scope: str | None = None
        if decision != _default_for_risk(tool_cls.risk):
            # A policy matched and overrode the risk default.
            for ctx in contexts:
                from ..database.repositories import PermissionPolicyRepository  # local to avoid cycle

                _ = PermissionPolicyRepository  # placeholder to keep imports clean
            matching_scope = await self._find_matching_scope(candidates)

        reason = (
            f"policy:{matching_scope}" if matching_scope else f"risk:{tool_cls.risk.value}"
        )
        return PermissionDecisionResult(
            decision=decision,
            matching_scope=matching_scope,
            reason=reason,
            risk=tool_cls.risk,
        )

    async def _find_matching_scope(
        self, candidates: list[str]
    ) -> str | None:
        from ..database.models import PermissionPolicy

        stmt = select(PermissionPolicy.scope).where(
            PermissionPolicy.scope.in_(candidates)
        )
        result = await self.session.execute(stmt)
        rows = {row[0] for row in result.all()}
        for candidate in candidates:
            if candidate in rows:
                return candidate
        return None

    # ------------------------------------------------------------------
    # Approvals
    # ------------------------------------------------------------------

    async def request_approval(
        self,
        *,
        task_id: int,
        step_id: int | None,
        tool_cls: type[Tool],
        arguments: BaseModel,
        fingerprint: str,
        ttl_seconds: int = _DEFAULT_APPROVAL_TTL_SECONDS,
        extra_payload: dict[str, Any] | None = None,
    ) -> Approval:
        now = datetime.now(timezone.utc)
        payload: dict[str, Any] = {
            "tool_id": tool_cls.id,
            "tool_name": tool_cls.name,
            "risk": tool_cls.risk.value,
            "arguments": arguments.model_dump(mode="json"),
        }
        if extra_payload:
            payload.update(extra_payload)

        approval = Approval(
            task_id=task_id,
            step_id=step_id,
            scope=tool_cls.scope_candidates(arguments)[0],
            risk_level=tool_cls.risk.value,
            payload=payload,
            status=ApprovalStatus.PENDING.value,
            requested_at=now,
            invocation_fingerprint=fingerprint,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
        self.session.add(approval)
        await self.session.flush()
        logger.info(
            "approval.requested",
            extra={
                "task_id": task_id,
                "step_id": step_id,
                "tool_id": tool_cls.id,
                "fingerprint": fingerprint[:16],
            },
        )
        return approval

    async def find_grant(
        self,
        *,
        fingerprint: str,
        task_id: int | None = None,
    ) -> Approval | None:
        """Return a granted, non-expired approval for this exact fingerprint."""
        now = datetime.now(timezone.utc)
        stmt = select(Approval).where(
            Approval.invocation_fingerprint == fingerprint,
            Approval.status == ApprovalStatus.GRANTED.value,
        )
        if task_id is not None:
            stmt = stmt.where(Approval.task_id == task_id)
        stmt = stmt.order_by(Approval.decided_at.desc()).limit(1)
        result = await self.session.execute(stmt)
        approval = result.scalar_one_or_none()
        if approval is None:
            return None
        if approval.expires_at is not None and approval.expires_at < now:
            return None
        return approval

    async def expire_stale(self, *, limit: int = 200) -> int:
        """Transition expired pending approvals to ``expired``.

        Called by the executor before each permission check. Bounded so a
        single task cannot sweep an arbitrarily large table.
        """
        now = datetime.now(timezone.utc)
        stmt = (
            select(Approval)
            .where(
                Approval.status == ApprovalStatus.PENDING.value,
                Approval.expires_at.is_not(None),
                Approval.expires_at < now,
            )
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        rows = list(result.scalars().all())
        for row in rows:
            row.status = ApprovalStatus.EXPIRED.value
            row.decided_at = now
            row.decided_by = "system"
            row.note = "Expired automatically."
        if rows:
            await self.session.flush()
            logger.info("approval.expired", extra={"count": len(rows)})
        return len(rows)


def _default_for_risk(risk: RiskLevel) -> PermissionDecision:
    return (
        PermissionDecision.REQUIRE_APPROVAL
        if requires_approval(risk)
        else PermissionDecision.ALLOW
    )


# --- Helpers used by the executor --------------------------------------


def observation_for_decision(
    decision: PermissionDecision,
) -> ObservationStatus | None:
    """Map a permission decision to the observation status the executor
    should record for a step that was *not* executed because of it.

    ``ALLOW`` returns ``None`` (the executor proceeds normally). ``DENY``
    returns ``FAILED_PERMANENT``. ``REQUIRE_APPROVAL`` returns
    ``NEEDS_APPROVAL``.
    """
    if decision == PermissionDecision.ALLOW:
        return None
    if decision == PermissionDecision.DENY:
        return ObservationStatus.FAILED_PERMANENT
    return ObservationStatus.NEEDS_APPROVAL