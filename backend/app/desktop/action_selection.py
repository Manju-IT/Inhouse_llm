"""General, approval-bound UI Automation action selection.

One exact visible control, one supported semantic pattern, no model-supplied
coordinates, shortcuts, fuzzy matching or shell. Fresh native resolution
before a mutation; no automatic replay if the outcome is uncertain.
"""
from __future__ import annotations

from datetime import datetime, timezone
from time import monotonic
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from ..config import Settings
from ..database.enums import DesktopControlRole
from ._win32 import get_foreground_window, get_window_pid, get_window_title, is_window, ensure_dpi_aware
from .contracts import ControlInfo, WindowInfo
from .errors import DesktopActionError, DesktopForegroundError, DesktopProtectedWindowError
from .safety import assert_action_live, assert_not_protected
from .uia import _connect_window, _supported_patterns, _control_info_from_wrapper

Action = Literal["click", "set_text", "select", "expand", "collapse"]
Method = Literal["invoke", "value", "toggle", "select", "expand", "collapse"]


class ActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Action
    strategy: Literal["auto", "semantic", "visual"] = "auto"
    label: str = Field(min_length=1, max_length=200)
    role: DesktopControlRole | None = None
    automation_id: str | None = Field(default=None, max_length=200)
    text: str | None = Field(default=None, max_length=2000)
    expected_handle: int | None = Field(default=None, gt=0)
    expected_process_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_request(self):
        if self.strategy == "visual" and (self.action != "click" or self.role is not None or self.automation_id is not None):
            raise ValueError("Visual strategy supports only a text-labeled click without UIA role or ID filters.")
        if not self.label.strip():
            raise ValueError("Control label must not be blank.")
        if (self.expected_handle is None) != (self.expected_process_id is None):
            raise ValueError("Expected window handle and process ID must be paired.")
        if (self.action == "set_text") != (self.text is not None):
            raise ValueError("Only set_text accepts a replacement text value.")
        return self


class ActionProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    proposal_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    created_at: datetime
    request: ActionRequest
    window_handle: int
    process_id: int
    window_title: str
    control_name: str
    control_role: DesktopControlRole
    automation_id: str
    class_name: str
    runtime_id: tuple[int, ...] = ()
    bounds: tuple[int, int, int, int] | None = None
    method: Method


def action_method(action: Action, control: ControlInfo) -> Method | None:
    p = set(control.supported_patterns)
    role = control.role
    if not control.enabled or not control.visible:
        return None
    if action == "set_text":
        return "value" if role in {DesktopControlRole.EDIT, DesktopControlRole.DOCUMENT, DesktopControlRole.COMBOBOX} and "value" in p else None
    if action == "select":
        return "select" if "selection_item" in p else None
    if action in {"expand", "collapse"}:
        return action if "expand_collapse" in p else None
    # Prefer semantically appropriate UIA patterns over blind pixel clicks.
    if role == DesktopControlRole.CHECKBOX and "toggle" in p:
        return "toggle"
    if role in {DesktopControlRole.TABITEM, DesktopControlRole.LISTITEM, DesktopControlRole.TREEITEM, DesktopControlRole.RADIO} and "selection_item" in p:
        return "select"
    if "invoke" in p:
        return "invoke"
    if role in {DesktopControlRole.MENUITEM, DesktopControlRole.MENU, DesktopControlRole.COMBOBOX, DesktopControlRole.TREEITEM} and "expand_collapse" in p:
        return "expand"
    if "selection_item" in p:
        return "select"
    return None


def label_matches(request: ActionRequest, control: ControlInfo) -> bool:
    return (control.visible and control.enabled and
            " ".join(control.name.split()).casefold() == " ".join(request.label.split()).casefold() and
            (request.role is None or control.role == request.role) and
            (request.automation_id is None or control.automation_id == request.automation_id))


def choose_control(request: ActionRequest, candidates: list[ControlInfo]):
    matches = [c for c in candidates if label_matches(request,c)]
    if not matches:
        raise DesktopActionError(f"No enabled, visible accessible control exactly matches {request.label!r}. Inspect the application or use its exact accessible label.", code="action_target_not_found")
    if len(matches) != 1:
        raise DesktopActionError(f"{len(matches)} controls match {request.label!r}; specify an exact role or automation ID. No input sent.", code="action_target_ambiguous")
    control = matches[0]
    method = action_method(request.action,control)
    if method is None:
        raise DesktopActionError("The matching label has no supported semantic action for this request. Visual text is not proof of a clickable control.", code="action_pattern_unavailable")
    return control,method


def assert_target(settings: Settings, hwnd: int, pid: int, title: str):
    if not is_window(hwnd):
        raise DesktopActionError("The proposed window no longer exists.", code="action_target_changed")
    assert_not_protected(settings, hwnd)
    if get_window_pid(hwnd) != pid or get_window_title(hwnd) != title:
        raise DesktopActionError("The proposed window identity changed. Prepare a new action.", code="action_target_changed")
    if get_foreground_window() != hwnd:
        raise DesktopForegroundError("The approved window is not foreground. No input was sent.")


def _runtime_id(wrapper) -> tuple[int,...]:
    try:
        return tuple(int(x) for x in wrapper.element_info.element.GetRuntimeId())
    except Exception:
        return ()


def scan_candidates(hwnd: int, settings: Settings, *, request: ActionRequest | None = None, max_nodes=1600, max_seconds=8.0):
    """Bounded generic UIA tree scan. Unknown password state is excluded."""
    ensure_dpi_aware()
    root = _connect_window(hwnd).wrapper_object()
    stack = [(root,0)]
    entries = []
    visited = 0
    deadline = monotonic()+max_seconds
    incomplete = False
    while stack and visited < max_nodes and monotonic() < deadline:
        wrapper, depth = stack.pop()
        visited += 1
        try:
            element = wrapper.element_info.element
            if element.CurrentIsPassword or element.CurrentIsOffscreen:
                continue
            if wrapper is not root and element.CurrentIsEnabled:
                # Do not query every expensive UIA pattern on unrelated nodes.
                name = str(wrapper.element_info.name or "")
                if name and (request is None or " ".join(name.split()).casefold() == " ".join(request.label.split()).casefold()):
                    info = _control_info_from_wrapper(index=len(entries), occurrence=0, wrapper=wrapper,
                                                      patterns=_supported_patterns(wrapper))
                    if info and info.visible and info.enabled and info.name:
                        entries.append((info, wrapper))
            children = wrapper.children()
            if depth >= 16:
                incomplete |= bool(children)
            else:
                room = max_nodes-visited-len(stack)
                if room < len(children):
                    incomplete = True
                stack.extend((child,depth+1) for child in reversed(children[:max(0,room)]))
        except Exception:
            # Cannot prove uniqueness if a subtree failed inspection.
            incomplete = True
    if stack or incomplete:
        raise DesktopActionError("Control discovery did not finish within its safety bounds. Narrow the application view and prepare again.", code="action_observation_incomplete")
    return entries


def _chosen(request: ActionRequest, entries):
    info, method = choose_control(request, [info for info,_ in entries])
    wrapper = next(wrapper for candidate,wrapper in entries if candidate.index == info.index)
    return info,wrapper,method


def prepare_action_sync(settings: Settings, window: WindowInfo, request: ActionRequest) -> ActionProposal:
    if window.is_protected:
        raise DesktopProtectedWindowError()
    assert_target(settings, window.handle, window.process_id, window.title)
    info, wrapper, method = _chosen(request, scan_candidates(window.handle,settings,request=request))
    assert_target(settings, window.handle, window.process_id, window.title)
    return ActionProposal(proposal_id=uuid4().hex, created_at=datetime.now(timezone.utc),
        request=request, window_handle=window.handle, process_id=window.process_id,
        window_title=window.title, control_name=info.name, control_role=info.role,
        automation_id=info.automation_id, class_name=info.class_name, runtime_id=_runtime_id(wrapper),
        bounds=info.bounds, method=method)


def _verify_same_control(proposal: ActionProposal, info: ControlInfo, wrapper, method: Method):
    if ((info.name,info.role,info.automation_id,info.class_name,method) !=
        (proposal.control_name,proposal.control_role,proposal.automation_id,proposal.class_name,proposal.method)):
        raise DesktopActionError("The selected control or its supported action changed. Prepare again.", code="action_control_changed")
    current_id = _runtime_id(wrapper)
    if proposal.runtime_id:
        if proposal.runtime_id != current_id:
            raise DesktopActionError("The selected control instance changed. Prepare again.", code="action_control_changed")
    elif info.bounds != proposal.bounds or not info.bounds:
        raise DesktopActionError("The selected control cannot be reidentified at its approved location.", code="action_control_changed")
    try:
        native = wrapper.element_info.element
        if native.CurrentIsPassword or native.CurrentIsOffscreen or not native.CurrentIsEnabled:
            raise DesktopActionError("Control is protected, offscreen or disabled.", code="action_control_unavailable")
    except DesktopActionError:
        raise
    except Exception as exc:
        raise DesktopActionError("Could not verify current control safety.", code="action_control_unavailable") from exc


def _execute_pattern(settings: Settings, proposal: ActionProposal, wrapper) -> tuple[bool, str]:
    """Return whether the actual UIA postcondition was verified."""
    method = proposal.method
    if method == "value":
        iface = wrapper.iface_value
        if iface.CurrentIsReadOnly:
            raise DesktopActionError("The selected field is read-only.", code="action_control_unavailable")
        text = proposal.request.text
        if iface.CurrentValue == text:
            return True, "Field already contained the requested text; no write needed."
        assert_target(settings,proposal.window_handle,proposal.process_id,proposal.window_title)
        assert_action_live()
        iface.SetValue(text)
        try:
            matches = iface.CurrentValue == text
            return matches, "Text entered and exact read-back matched." if matches else "ValuePattern returned, but read-back did not match the requested text."
        except Exception:
            return False, "ValuePattern write returned; read-back unavailable."
    if method == "select":
        iface = wrapper.iface_selection_item
        if iface.CurrentIsSelected:
            return True, "Item was already selected."
        assert_target(settings,proposal.window_handle,proposal.process_id,proposal.window_title); assert_action_live()
        iface.Select()
        try: return bool(iface.CurrentIsSelected), "SelectionItemPattern returned; checked selected state."
        except Exception: return False, "Selection returned; selected state unavailable."
    if method in {"expand","collapse"}:
        iface = wrapper.iface_expand_collapse
        desired = 1 if method == "expand" else 0
        if iface.CurrentExpandCollapseState == desired:
            return True, "Control already had the requested expansion state."
        assert_target(settings,proposal.window_handle,proposal.process_id,proposal.window_title); assert_action_live()
        (iface.Expand if method == "expand" else iface.Collapse)()
        try: return iface.CurrentExpandCollapseState == desired, "Expansion action returned; checked expansion state."
        except Exception: return False, "Expansion action returned; state unavailable."
    if method == "toggle":
        iface = wrapper.iface_toggle
        initial = iface.CurrentToggleState
        assert_target(settings,proposal.window_handle,proposal.process_id,proposal.window_title); assert_action_live()
        iface.Toggle()
        try: return iface.CurrentToggleState != initial, "Toggle action returned; checked toggle state."
        except Exception: return False, "Toggle returned; state unavailable."
    if method != "invoke":
        raise DesktopActionError("Unsupported semantic method.", code="action_pattern_unavailable")
    assert_target(settings,proposal.window_handle,proposal.process_id,proposal.window_title); assert_action_live()
    wrapper.iface_invoke.Invoke()
    return False, "InvokePattern returned. The requested control was invoked, but the resulting application outcome is not independently verified."


def execute_action_sync(settings: Settings, proposal: ActionProposal) -> tuple[bool,str]:
    now = datetime.now(timezone.utc)
    if proposal.created_at.tzinfo is None or not 0 <= (now-proposal.created_at).total_seconds() <= 300:
        raise DesktopActionError("The action preview expired. Prepare a fresh action.", code="action_preview_expired")
    assert_target(settings, proposal.window_handle, proposal.process_id, proposal.window_title)
    info,wrapper,method = _chosen(proposal.request,scan_candidates(proposal.window_handle,settings,request=proposal.request))
    _verify_same_control(proposal,info,wrapper,method)
    assert_target(settings, proposal.window_handle, proposal.process_id, proposal.window_title)
    assert_action_live()
    return _execute_pattern(settings,proposal,wrapper)


def inspect_controls_sync(settings: Settings, window: WindowInfo):
    if window.is_protected:
        raise DesktopProtectedWindowError()
    assert_target(settings,window.handle,window.process_id,window.title)
    entries=scan_candidates(window.handle,settings)
    assert_target(settings,window.handle,window.process_id,window.title)
    results=[]
    for info,_ in entries:
        actions=[action for action in ("click","set_text","select","expand","collapse") if action_method(action,info)]
        if actions:
            results.append({"label":info.name,"role":info.role.value,"automation_id":info.automation_id,"actions":actions})
    return results
