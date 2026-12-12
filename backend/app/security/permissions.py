"""Permission evaluation independent of the LLM.

The permission layer is the sole arbiter of whether a proposed operation
is allowed. The LLM may *propose* tool calls; it never decides whether
they are authorized.

Two entry points:

- :func:`evaluate` — Phase 1 compatible. Takes a single
  :class:`PermissionContext`.
- :func:`evaluate_candidates` — Phase 3. Takes an ordered list of
  contexts (most specific first) and returns the first matching
  decision. This is how per-source policies (a specific filesystem path,
  a specific URL host) take precedence over tool-level and category-level
  policies.

Prohibited risk always wins — if any candidate is
:attr:`RiskLevel.PROHIBITED`, the result is ``DENY`` regardless of
policies.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database.enums import PermissionDecision, RiskLevel
from ..database.models import PermissionPolicy
from .risk import requires_approval


@dataclass(frozen=True)
class PermissionContext:
    scope: str
    risk: RiskLevel


async def _lookup_policy(
    session: AsyncSession, scope: str
) -> PermissionPolicy | None:
    stmt = select(PermissionPolicy).where(PermissionPolicy.scope == scope)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def evaluate(
    session: AsyncSession, context: PermissionContext
) -> PermissionDecision:
    """Return the decision for a single context (Phase 1 compatible)."""
    if context.risk == RiskLevel.PROHIBITED:
        return PermissionDecision.DENY

    policy = await _lookup_policy(session, context.scope)
    if policy is not None:
        try:
            return PermissionDecision(policy.decision)
        except ValueError:
            return PermissionDecision.DENY

    if requires_approval(context.risk):
        return PermissionDecision.REQUIRE_APPROVAL
    return PermissionDecision.ALLOW


async def evaluate_candidates(
    session: AsyncSession,
    candidates: list[PermissionContext],
) -> PermissionDecision:
    """Evaluate an ordered list of contexts, most specific first.

    Order matters. The first row in ``permission_policies`` that matches
    any candidate's scope wins. If no policy matches, the decision falls
    back to the risk level of the first candidate.

    Prohibited risk short-circuits to ``DENY`` regardless of any policy.
    """
    if not candidates:
        return PermissionDecision.DENY

    for candidate in candidates:
        if candidate.risk == RiskLevel.PROHIBITED:
            return PermissionDecision.DENY

    for candidate in candidates:
        policy = await _lookup_policy(session, candidate.scope)
        if policy is None:
            continue
        try:
            return PermissionDecision(policy.decision)
        except ValueError:
            continue

    primary = candidates[0]
    if requires_approval(primary.risk):
        return PermissionDecision.REQUIRE_APPROVAL
    return PermissionDecision.ALLOW