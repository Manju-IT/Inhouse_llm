"""Bounded, permission-gated workflows for Notepad and Calculator."""
from __future__ import annotations

import asyncio
import operator
import re
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field
from ...database.enums import RiskLevel
from ..base import Tool, ToolContext, ToolPermanentError, SideEffectKind
from ._helpers import check_uia_available, require_manager, raise_for_desktop_error

class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")
    application: str
    text: str = Field(min_length=1, max_length=500)

class Output(BaseModel):
    target: str
    message: str
    verified: bool
    expected: str | None = None

class CompoundDesktopTool(Tool):
    id = "desktop.compound_action"
    name = "Type in Notepad or calculate in Calculator"
    description = "Launch Notepad and fill a new blank editor, or launch Calculator and evaluate simple arithmetic. Never executes shell commands."
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 140.0
    input_schema = Input
    output_schema = Output

    @classmethod
    async def is_available(cls, context):
        return check_uia_available(context)

    async def execute(self, arguments: Input, context: ToolContext) -> Output:
        app, text = arguments.application, arguments.text
        expected = None
        if app == "Calculator":
            m = re.fullmatch(r"(\d{1,8})([+*/-])(\d{1,8})", text)
            if not m or (m[2] == "/" and int(m[3]) == 0):
                raise ToolPermanentError("Unsupported arithmetic expression.")
            a, b = Decimal(m[1]), Decimal(m[3])
            result = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv}[m[2]](a, b)
            expected = format(result, "f")
        elif app != "Notepad":
            raise ToolPermanentError("Unsupported application.")
        mgr = require_manager(context)

        async def phase(stage, message):
            if context.progress:
                await context.progress(stage, message)

        async def bounded(stage, description, operation, seconds, *, writing=False):
            await phase(stage, description)
            try:
                return await asyncio.wait_for(operation(), timeout=seconds)
            except asyncio.TimeoutError as exc:
                warning = " A native action may still be finishing; inspect the window before retrying." if writing else " No further input sent."
                raise ToolPermanentError(f"{description} Timed out after {seconds:g}s.{warning}", code="desktop_stage_timeout") from exc

        processes = {"notepad", "notepad.exe"} if app == "Notepad" else {"calculatorapp.exe", "calculator.exe", "calculator", "calculatorapp", "calc.exe"}
        try:
            before = {w.handle for w in await bounded("desktop_enumeration", "Enumerating current windows.", mgr.list_windows, 4)}
            await bounded("desktop_launch", f"Launching Windows {app}.", lambda: mgr.launch_builtin(app), 5, writing=True)
            await phase("desktop_wait_window", f"Waiting for a {app} window.")
            target = None
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 8
            while loop.time() < deadline:
                windows = await asyncio.wait_for(mgr.list_windows(), timeout=max(.1, min(2, deadline-loop.time())))
                candidates = [w for w in windows if w.is_visible and not w.is_protected and (w.process_name or "").casefold() in processes and (w.handle not in before or app == "Calculator")]
                if len(candidates) == 1:
                    target = candidates[0]
                    break
                await asyncio.sleep(.25)
            if target is None:
                raise ToolPermanentError(f"No unique new {app} window appeared. Close any existing {app} windows manually if safe and retry; no input sent.")
            hwnd = target.handle
            async def foreground():
                await bounded("desktop_activate", f"Activating {app}.", lambda: mgr.activate_window(hwnd), 8 + context.settings.desktop_focus_wait_seconds, writing=True)
                active = await bounded("desktop_foreground", "Verifying the foreground window.", mgr.get_active_window, 3)
                if not active or active.handle != hwnd or (active.process_name or "").casefold() not in processes:
                    raise ToolPermanentError("Target is not foreground or its process changed; no input sent.")
            if app == "Notepad":
                await foreground()
                obs = await bounded("desktop_observe", "Finding the Notepad editor.", lambda: mgr.observe_window(hwnd), 6)
                editors = [c for c in obs.controls if c.role.value in ("edit", "document") and c.visible and c.enabled and ({"text", "value"} & set(c.supported_patterns))]
                if len(editors) != 1:
                    raise ToolPermanentError("Could not identify one readable Notepad editor; no input sent.")
                verified = await bounded("desktop_type_verify", "Entering text in the proven blank editor and reading it back.", lambda: mgr.fill_blank_notepad_editor(hwnd, obs.observation_id, editors[0].index, text), 9, writing=True)
                return Output(target=app, message="Text entered and read back." if verified else "Text entry attempted; read-back could not be verified.", verified=verified)

            # Programmatic UIA InvokePattern needs no foreground, unlike
            # simulated input. Use verified controls, never screen coordinates.
            obs = await bounded("desktop_observe", "Inspecting Calculator controls.", lambda: mgr.observe_window(hwnd), 6)
            button_ids = ["clearButton"] + [
                f"num{char}Button" if char.isdigit() else
                {"+": "plusButton", "-": "minusButton", "*": "multiplyButton", "/": "divideButton"}[char]
                for char in text
            ] + ["equalButton"]
            def control_for(observation, identifier):
                if observation.window_handle != hwnd or (observation.process_name or "").casefold() not in processes:
                    return None
                matches = [c for c in observation.controls if c.automation_id.casefold() == identifier.casefold()
                           and c.visible and c.enabled and "invoke" in c.supported_patterns]
                return matches[0] if len(matches) == 1 else None

            if all(control_for(obs, button) is not None for button in set(button_ids)):
                await phase("desktop_uia_calculate", "Invoking accessible Calculator buttons without stealing focus.")
                for button in button_ids:
                    control = control_for(obs, button)
                    if control is None:
                        raise ToolPermanentError("Calculator controls changed during entry. Review its display; no blind retry.")
                    result = await bounded("desktop_uia_button", f"Invoking {button}.",
                        lambda: mgr.invoke_control(hwnd, obs.observation_id, control.index), 6, writing=True)
                    if not result.ok:
                        raise ToolPermanentError(result.message)
                    obs = result.observation
                    if obs is None or not obs.process_name:
                        obs = await bounded("desktop_observe", "Refreshing Calculator controls.", lambda: mgr.observe_window(hwnd), 5)
            else:
                # Safe fallback before ANY calculator input has occurred.
                await foreground()
                result = await bounded("desktop_calculate", "Sending the arithmetic expression to Calculator.", lambda: mgr.send_keys(hwnd, "{ESC}" + text.replace("+", "{+}") + "{ENTER}"), 8, writing=True)
                if not result.ok:
                    raise ToolPermanentError(result.message)
                obs = result.observation or await bounded("desktop_verify", "Reading the Calculator display.", lambda: mgr.observe_window(hwnd), 5)
            verified = False
            for control in obs.controls:
                if control.automation_id.casefold() != "calculatorresults":
                    continue
                try:
                    value = Decimal(control.name.replace(",", "").strip().removeprefix("Display is ").strip())
                    target_value = Decimal(expected)
                    verified = abs(value - target_value) <= max(abs(target_value) * Decimal("1e-13"), Decimal("1e-15"))
                except (InvalidOperation, ValueError):
                    continue
                if verified:
                    break
            return Output(target=app, message="Calculator input sent." + (" Display verified." if verified else " Display not verified."), verified=verified, expected=expected)
        except ToolPermanentError:
            raise
        except asyncio.TimeoutError as exc:
            raise ToolPermanentError("Timed out while waiting for the application window; no input sent.", code="desktop_window_timeout") from exc
        except Exception as exc:
            raise_for_desktop_error(exc)
            raise
