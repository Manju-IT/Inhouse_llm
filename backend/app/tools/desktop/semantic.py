"""Read-only semantic/visual action preview and approval-bound execution."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from ...database.enums import RiskLevel
from ...desktop.action_selection import ActionRequest, ActionProposal
from ...desktop.visual_action import VisualClickProposal
from ...desktop.errors import DesktopActionError
from ._helpers import check_desktop_available
from ..base import SideEffectKind, Tool, ToolPermanentError, ToolContext
from ._helpers import check_uia_available, require_manager, raise_for_desktop_error


class PrepareOutput(BaseModel):
    proposal_id: str
    proposal: ActionProposal | VisualClickProposal
    message: str


class ExecuteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    # Filled by the executor exclusively from this task's earlier preview.
    proposal: ActionProposal | VisualClickProposal | None = None


class ExecuteOutput(BaseModel):
    proposal_id: str
    target: str
    method: str
    issued: bool
    verified: bool
    message: str
    screen_change: Literal["changed","unchanged","unavailable"] | None = None
    change_fraction: float | None = None
    verification_method: str | None = None
    before_value: int | None = None
    after_value: int | None = None


def _visual_available(context):
    ok,reason=check_desktop_available(context)
    if not ok:
        return ok,reason
    mgr=context.services.desktop_manager
    return mgr.visual_action_availability() if hasattr(mgr,"visual_action_availability") else (False,"Visual action runtime is unavailable.")


class PrepareActionTool(Tool):
    id = "desktop.prepare_action"
    name = "Preview a verified semantic or text-labeled visual action"
    description = "No input sent. Auto uses exact UIA control first; an unsupported or absent plain click label can fall back to a unique high-confidence OCR label. strategy=visual explicitly requests a pointer label, semantic disables fallback. OCR is not proof of clickability. Only use user-requested actions; no coordinates. Returns proposal_id for approval."
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 60.0
    input_schema = ActionRequest
    output_schema = PrepareOutput

    @classmethod
    async def is_available(cls, context):
        ok,reason=check_uia_available(context)
        return (ok,reason) if ok else _visual_available(context)

    async def execute(self, arguments, context):
        mgr = require_manager(context)
        try:
            window = await mgr.get_active_window()
            if not window or window.is_protected or not window.is_visible:
                raise ToolPermanentError("No unprotected foreground window.",code="no_readable_window")
            if arguments.expected_handle is not None and (window.handle,window.process_id) != (arguments.expected_handle,arguments.expected_process_id):
                raise ToolPermanentError("The intended window is no longer foreground. No action prepared.",code="not_foreground")
            plain_click = arguments.action == "click" and arguments.role is None and arguments.automation_id is None
            if arguments.strategy != "visual":
                if context.progress:
                    await context.progress("desktop_action_resolve",f"Finding the exact accessible control: {arguments.label}")
                try:
                    uia_ok,reason=check_uia_available(context)
                    if not uia_ok:
                        raise DesktopActionError(reason or "UIA unavailable.",code="unavailable")
                    proposal = await mgr.prepare_semantic_action(window, arguments)
                except DesktopActionError as exc:
                    # Never use pixels to bypass ambiguity, stale window,
                    # emergency stop, protected windows or incomplete discovery.
                    if arguments.strategy != "auto" or not plain_click or exc.code not in {"action_target_not_found","action_pattern_unavailable","unavailable"}:
                        raise
                    ok,reason=_visual_available(context)
                    if not ok:
                        raise ToolPermanentError(f"{exc.message} Visual fallback unavailable: {reason}",code=exc.code) from exc
                else:
                    return PrepareOutput(proposal_id=proposal.proposal_id, proposal=proposal,
                        message=f"Prepared {proposal.method} on {proposal.control_name!r} in {proposal.window_title}. No input sent.")
            ok,reason=_visual_available(context)
            if not ok:
                raise ToolPermanentError(reason or "Visual actions unavailable.",code="visual_action_unavailable")
            if context.progress:
                await context.progress("desktop_visual_grounding",f"Locating exact visible text {arguments.label!r}. No input sent.")
            proposal=await mgr.prepare_visual_action(window, arguments)
            return PrepareOutput(proposal_id=proposal.proposal_id,proposal=proposal,
                message=f"Visual pointer preview: click the center of OCR label {proposal.control_name!r} in {proposal.window_title}. Confidence {proposal.confidence:.1f}%. This is not proof of an interactive control. Review and approve only if this is the intended target. No click sent.")
        except ToolPermanentError:
            raise
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise


class ExecutePreparedActionTool(Tool):
    id = "desktop.execute_prepared_action"
    name = "Execute the exact previously prepared action after approval"
    description = "Pass proposal_id only. The task executor retrieves the immutable approved preview and requires approval. Rechecks window and exact semantic or visual target; executes only the approved action. Never uses model coordinates or repeats a mutation."
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 120.0
    input_schema = ExecuteInput
    output_schema = ExecuteOutput

    @classmethod
    async def is_available(cls, context):
        ok,reason=check_uia_available(context)
        return (ok,reason) if ok else _visual_available(context)

    async def execute(self, arguments, context):
        proposal = arguments.proposal
        if proposal is None or proposal.proposal_id != arguments.proposal_id:
            raise ToolPermanentError("No approved prepared action was bound.",code="action_preview_missing")
        mgr = require_manager(context)
        try:
            if context.progress:
                await context.progress("desktop_action_recheck","Rechecking the approved window and exact control before input.")
            if isinstance(proposal,VisualClickProposal):
                if context.progress:
                    await context.progress("desktop_visual_recheck","Re-recognizing the approved label, matching pixels and checking point ownership before one click.")
                result=await mgr.execute_visual_action(proposal)
                return ExecuteOutput(proposal_id=proposal.proposal_id,target=proposal.control_name,method=proposal.method,
                    issued=True,verified=result.verified,message=result.message,screen_change=result.screen_change,change_fraction=result.change_fraction,
                    verification_method=result.verification_method,before_value=result.before_value,after_value=result.after_value)
            verified,message = await mgr.execute_semantic_action(proposal)
            return ExecuteOutput(proposal_id=proposal.proposal_id, target=proposal.control_name,
                                 method=proposal.method, issued=True, verified=verified,message=message)
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise


class InspectControlsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_handle: int | None = Field(default=None, gt=0)
    expected_process_id: int | None = Field(default=None, gt=0)


class InspectControlsOutput(BaseModel):
    window: dict
    controls: list[dict]
    total: int
    truncated: bool
    verified: bool
    message: str


class InspectControlsTool(Tool):
    id = "desktop.inspect_controls"
    name = "List accessible control labels in the verified foreground window"
    description = "Read-only inventory of visible enabled controls with supported semantic actions; use exact labels to prepare an action."
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 25.0
    input_schema = InspectControlsInput
    output_schema = InspectControlsOutput

    @classmethod
    async def is_available(cls, context):
        return check_uia_available(context)

    async def execute(self, arguments, context):
        from dataclasses import asdict
        mgr = require_manager(context)
        try:
            window = await mgr.get_active_window()
            if not window or window.is_protected or not window.is_visible:
                raise ToolPermanentError("No readable foreground window.", code="no_readable_window")
            pair = (arguments.expected_handle, arguments.expected_process_id)
            if pair != (None,None) and pair != (window.handle,window.process_id):
                raise ToolPermanentError("The intended window is no longer foreground.", code="not_foreground")
            controls = await mgr.inspect_semantic_controls(window)
            return InspectControlsOutput(window=asdict(window),controls=controls[:200],total=len(controls),
                truncated=len(controls)>200,verified=True,
                message=f"Found {len(controls)} visible accessible control(s) with supported action patterns. Use an exact label.")
        except ToolPermanentError:
            raise
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
