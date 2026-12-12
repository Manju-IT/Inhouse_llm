"""Risk level helpers built on :mod:`app.database.enums`."""

from __future__ import annotations

from ..database.enums import RiskLevel


APPROVAL_REQUIRED_RISK: frozenset[RiskLevel] = frozenset(
    {
        RiskLevel.LOCAL_DESTRUCTIVE,
        RiskLevel.EXTERNAL_WRITE,
        RiskLevel.SENSITIVE,
    }
)

AUTOMATIC_RISK: frozenset[RiskLevel] = frozenset(
    {
        RiskLevel.READ_ONLY,
        RiskLevel.LOCAL_REVERSIBLE,
    }
)

PROHIBITED_RISK: frozenset[RiskLevel] = frozenset({RiskLevel.PROHIBITED})


def requires_approval(risk: RiskLevel) -> bool:
    return risk in APPROVAL_REQUIRED_RISK


def is_prohibited(risk: RiskLevel) -> bool:
    return risk in PROHIBITED_RISK


def is_automatic(risk: RiskLevel) -> bool:
    return risk in AUTOMATIC_RISK