"""Safe resumption of tasks after a restart.

The executor writes a :class:`RecoveryCheckpoint` after every successful
step. After a process restart, this module decides per task what to do:

- **RESUME_FROM_START** — no checkpoint, and no prior step performed an
  external side effect. Safe to re-run the whole pipeline.
- **RESUME_FROM_STEP** — a checkpoint exists and the most recent step
  was side-effect-free (or already succeeded). Resume at the next
  unexecuted step.
- **INTERRUPT** — the most recent step performed (or might have
  performed) a side effect and its outcome is unknown, or the user has
  requested cancellation, or no plan exists. The task transitions to
  ``interrupted`` and a terminal event is emitted. The user must take
  action to continue.

Rules:
- ``SideEffectKind.EXTERNAL_WRITE`` steps are never replayed
  automatically.
- ``SideEffectKind.LOCAL_WRITE`` steps that are still ``running`` are
  treated as potentially partial and force ``INTERRUPT``.
- ``SideEffectKind.READ`` and ``NONE`` steps can always be safely
  resumed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum

from ..database.enums import StepStatus
from ..database.models import (
    ExecutionStep,
    RecoveryCheckpoint,
    Task,
)
from ..tools.base import SideEffectKind


logger = logging.getLogger(__name__)


class ResumeAction(str, Enum):
    RESUME_FROM_START = "resume_from_start"
    RESUME_FROM_STEP = "resume_from_step"
    INTERRUPT = "interrupt"


@dataclass(frozen=True)
class ResumeDecision:
    action: ResumeAction
    next_step_index: int | None
    reason: str


# Only errors known to occur before performing the requested mutation.
# Never use arbitrary provider/model prose as proof of a safe failure.
_PRECONDITIONS = {
    "desktop.launch_named_app": {"app_name_unresolved"},
    "desktop.open_named_window": {"app_name_unresolved"},
    "desktop.invoke_control": {"stale_control", "not_foreground", "window_not_found", "no_invoke_pattern"},
    "desktop.set_text": {"stale_control", "not_foreground", "window_not_found", "no_value_pattern"},
    "desktop.click_control": {"stale_control", "not_foreground", "window_not_found"},
    "desktop.activate_window": {"window_not_found"},
    "desktop.switch_named_window": {"window_name_unresolved", "window_name_ambiguous", "window_not_found"},
}


def proven_precondition(tool_id, error_code):
    return error_code in _PRECONDITIONS.get(tool_id, set())


def decide_resume(
    *,
    task: Task,
    checkpoint: RecoveryCheckpoint | None,
    last_step: ExecutionStep | None,
    has_plan: bool,
) -> ResumeDecision:
    # 1. User cancellation always wins.
    if task.cancel_requested:
        return ResumeDecision(
            action=ResumeAction.INTERRUPT,
            next_step_index=None,
            reason="user_cancelled",
        )

    # 2. No plan was persisted — nothing to resume from; the planner
    #    will produce a fresh plan, which is a "from start" scenario
    #    only if no side-effecting step has executed.
    if not has_plan and last_step is None:
        return ResumeDecision(
            action=ResumeAction.RESUME_FROM_START,
            next_step_index=None,
            reason="no_plan_no_steps",
        )

    # 3. No checkpoint, but steps exist. Classify the last step.
    if checkpoint is None:
        return _classify_last_step(
            last_step=last_step,
            fallback_reason="no_checkpoint",
            has_plan=has_plan,
        )

    # 4. Checkpoint exists. The last executed step is the one
    #    immediately before ``checkpoint.next_step_index``. If there is
    #    no such step, the checkpoint is inconsistent with the steps
    #    table and we start over (safe because only READ/NONE steps
    #    would have been recorded before the checkpoint).
    if last_step is None:
        if checkpoint.next_step_index in (None, 0):
            return ResumeDecision(
                action=ResumeAction.RESUME_FROM_START,
                next_step_index=None,
                reason="checkpoint_without_steps",
            )
        return ResumeDecision(
            action=ResumeAction.INTERRUPT,
            next_step_index=None,
            reason="inconsistent_checkpoint",
        )

    if last_step.status == StepStatus.RUNNING.value:
        # The step was interrupted mid-execution. Its side effect status
        # determines whether replay is safe.
        side_effect = _side_effect_of(last_step)
        if side_effect in (SideEffectKind.READ, SideEffectKind.NONE):
            return ResumeDecision(
                action=ResumeAction.RESUME_FROM_STEP,
                next_step_index=last_step.step_index,
                reason=f"interrupted_{side_effect.value}_safe_to_retry",
            )
        # LOCAL_WRITE or EXTERNAL_WRITE while running: partial state
        # possible. Force user intervention.
        return ResumeDecision(
            action=ResumeAction.INTERRUPT,
            next_step_index=None,
            reason=f"interrupted_{side_effect.value}_requires_review",
        )

    if last_step.status == StepStatus.SUCCEEDED.value:
        return ResumeDecision(
            action=ResumeAction.RESUME_FROM_STEP,
            next_step_index=checkpoint.next_step_index,
            reason="last_step_succeeded",
        )

    if last_step.status == StepStatus.FAILED.value:
        state = checkpoint.state_json or {}
        proof = state.get("precondition_failure") or {}
        if (
            has_plan and state.get("needs_replan") is True
            and checkpoint.next_step_index is None
            and checkpoint.task_id == task.id == last_step.task_id
            and last_step.observation_status in ("failed_permanent", "failed_recoverable")
            and proof.get("step_id") == last_step.id
            and proof.get("plan_id") == last_step.plan_id
            and proof.get("plan_revision") == checkpoint.plan_revision
            and proof.get("tool_id") == last_step.tool_name
            and proven_precondition(last_step.tool_name, proof.get("code"))
        ):
            # Replan from fresh state, not replay the failed tool.
            return ResumeDecision(ResumeAction.RESUME_FROM_STEP, None, "confirmed_precondition_replan")
        # The checkpoint may predate the failure. If the checkpoint's
        # next_step_index points at the failed step, retry it only if
        # its side effects are safe to replay.
        side_effect = _side_effect_of(last_step)
        if side_effect in (SideEffectKind.READ, SideEffectKind.NONE):
            return ResumeDecision(
                action=ResumeAction.RESUME_FROM_STEP,
                next_step_index=last_step.step_index,
                reason="retry_failed_read_step",
            )
        return ResumeDecision(
            action=ResumeAction.INTERRUPT,
            next_step_index=None,
            reason="failed_side_effecting_step_requires_review",
        )

    # Any other status (pending, skipped) — the checkpoint is the
    # authoritative source of truth.
    return ResumeDecision(
        action=ResumeAction.RESUME_FROM_STEP,
        next_step_index=checkpoint.next_step_index,
        reason="checkpoint_authoritative",
    )


def _classify_last_step(
    *,
    last_step: ExecutionStep | None,
    fallback_reason: str,
    has_plan: bool,
) -> ResumeDecision:
    if last_step is None:
        return ResumeDecision(
            action=ResumeAction.RESUME_FROM_START,
            next_step_index=None,
            reason=fallback_reason,
        )
    side_effect = _side_effect_of(last_step)
    if last_step.status == StepStatus.SUCCEEDED.value:
        return ResumeDecision(
            action=ResumeAction.RESUME_FROM_STEP,
            next_step_index=last_step.step_index + 1,
            reason=f"{fallback_reason}_last_succeeded",
        )
    if last_step.status == StepStatus.RUNNING.value and side_effect in (
        SideEffectKind.READ,
        SideEffectKind.NONE,
    ):
        return ResumeDecision(
            action=ResumeAction.RESUME_FROM_STEP,
            next_step_index=last_step.step_index,
            reason=f"{fallback_reason}_interrupted_read",
        )
    if last_step.status == StepStatus.RUNNING.value:
        return ResumeDecision(
            action=ResumeAction.INTERRUPT,
            next_step_index=None,
            reason=f"{fallback_reason}_interrupted_side_effect",
        )
    if last_step.status == StepStatus.FAILED.value and side_effect not in (SideEffectKind.READ, SideEffectKind.NONE):
        return ResumeDecision(ResumeAction.INTERRUPT, None, "failed_side_effecting_step_requires_review")
    if not has_plan:
        return ResumeDecision(
            action=ResumeAction.RESUME_FROM_START,
            next_step_index=None,
            reason=f"{fallback_reason}_no_plan",
        )
    return ResumeDecision(
        action=ResumeAction.RESUME_FROM_STEP,
        next_step_index=last_step.step_index,
        reason=f"{fallback_reason}_retry_last",
    )


def _side_effect_of(step: ExecutionStep) -> SideEffectKind:
    """Infer the side effect class of an executed step.

    ``execution_steps`` does not store the tool's side-effect class
    directly; it stores the tool id in ``tool_name``. Look it up in the
    live registry, defaulting to ``EXTERNAL_WRITE`` (most conservative)
    when the tool is unknown. That default forces user intervention
    rather than silently retrying something that might have external
    effects.
    """
    tool_id = step.tool_name
    if not tool_id:
        return SideEffectKind.NONE
    try:
        from ..tools.registry import default_registry

        tool_cls = default_registry.get(tool_id)
        if tool_cls is None:
            return SideEffectKind.EXTERNAL_WRITE
        return tool_cls.side_effects
    except Exception:  # pragma: no cover - defensive
        return SideEffectKind.EXTERNAL_WRITE