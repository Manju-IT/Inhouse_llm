"""Safe tool invocation.

The executor:

1. Looks up the tool in the registry (unknown id → failure).
2. Validates ``arguments`` against ``input_schema``.
3. Checks ``is_available``.
4. Runs ``execute`` with a hard timeout.
5. Validates the returned object against ``output_schema``.
6. Maps ``ToolPermanentError`` / ``ToolRecoverableError`` /
   :class:`asyncio.TimeoutError` / other exceptions to
   :class:`ObservationStatus` values.

It does **not** run the permission check — the caller (executor loop in
the agent) does that before calling. Separation of concerns: the
permission decision is a policy concern, the timeout and validation are
an execution concern.

Blocking tools that need to run in a worker thread should be declared
``async`` and call ``await asyncio.to_thread(...)`` themselves. This
keeps the executor simple and gives each tool full control over which
portions of its work need to be offloaded.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from ..database.enums import ObservationStatus
from .base import (
    Tool,
    ToolContext,
    ToolPermanentError,
    ToolRecoverableError,
    serialize_output,
)


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolExecutionResult:
    status: ObservationStatus
    output: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    duration_ms: float = 0.0
    retry_safe: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


async def invoke_tool(
    *,
    tool_cls: type[Tool],
    raw_arguments: dict[str, Any],
    context: ToolContext,
    timeout_override: float | None = None,
) -> ToolExecutionResult:
    started = time.monotonic()

    # 1. Validate arguments.
    try:
        arguments = tool_cls.input_schema.model_validate(raw_arguments)
    except ValidationError as exc:
        return ToolExecutionResult(
            status=ObservationStatus.FAILED_PERMANENT,
            error_code="invalid_arguments",
            error_message=f"The tool's input schema rejected the arguments: "
            f"{_summarize_validation_errors(exc)}",
            duration_ms=_ms_since(started),
        )

    # 2. Availability.
    try:
        available, reason = await asyncio.wait_for(tool_cls.is_available(context), timeout=5.0)
    except asyncio.TimeoutError:
        return ToolExecutionResult(status=ObservationStatus.TIMEOUT, error_code="availability_timeout", error_message=f"{tool_cls.id}: availability check timed out after 5 seconds.", duration_ms=_ms_since(started), retry_safe=False)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("tool.availability_check_failed", extra={"tool": tool_cls.id})
        return ToolExecutionResult(
            status=ObservationStatus.FAILED_PERMANENT,
            error_code="availability_check_failed",
            error_message=f"Availability check raised: {exc}",
            duration_ms=_ms_since(started),
        )
    if not available:
        return ToolExecutionResult(
            status=ObservationStatus.FAILED_PERMANENT,
            error_code="unavailable",
            error_message=reason or "The tool is not currently available.",
            duration_ms=_ms_since(started),
        )

    # 3. Execute with timeout.
    tool = tool_cls()
    timeout = min(timeout_override or tool_cls.timeout_seconds, tool_cls.timeout_seconds)
    # A model-proposed short timeout must not truncate the human handoff.
    # The overall task deadline still applies.
    if tool_cls.id in {"desktop.activate_window", "desktop.switch_named_window",
                       "desktop.open_named_window", "desktop.compound_action", "desktop.execute_prepared_action"}:
        timeout = tool_cls.timeout_seconds
    try:
        from ..desktop.focus import focus_progress
        progress_token = focus_progress.set(context.progress)
        try:
            output = await asyncio.wait_for(
                tool.execute(arguments, context),
                timeout=timeout,
            )
        finally:
            focus_progress.reset(progress_token)
    except asyncio.TimeoutError:
        return ToolExecutionResult(
            status=ObservationStatus.TIMEOUT,
            error_code="timeout",
            error_message=f"{tool_cls.id} exceeded {timeout:.1f}s timeout. Check the last recorded phase. If input was already attempted, inspect the app before retrying.",
            duration_ms=_ms_since(started),
            retry_safe=tool_cls.retry_safe,
        )
    except ToolPermanentError as exc:
        return ToolExecutionResult(
            status=ObservationStatus.FAILED_PERMANENT,
            error_code=exc.code,
            error_message=exc.message,
            duration_ms=_ms_since(started),
            retry_safe=False,
        )
    except ToolRecoverableError as exc:
        return ToolExecutionResult(
            status=ObservationStatus.FAILED_RECOVERABLE,
            error_code=exc.code,
            error_message=exc.message,
            duration_ms=_ms_since(started),
            retry_safe=tool_cls.retry_safe,
        )
    except Exception as exc:
        logger.exception("tool.unexpected_error", extra={"tool": tool_cls.id})
        return ToolExecutionResult(
            status=ObservationStatus.FAILED_RECOVERABLE,
            error_code="unexpected_error",
            error_message=f"{type(exc).__name__}: {exc}",
            duration_ms=_ms_since(started),
            retry_safe=tool_cls.retry_safe,
        )

    # 4. Validate output.
    try:
        if not isinstance(output, tool_cls.output_schema):
            output = tool_cls.output_schema.model_validate(
                output
                if isinstance(output, dict)
                else output.model_dump(mode="python")
            )
    except ValidationError as exc:
        return ToolExecutionResult(
            status=ObservationStatus.FAILED_PERMANENT,
            error_code="invalid_output",
            error_message=f"The tool returned an unexpected shape: "
            f"{_summarize_validation_errors(exc)}",
            duration_ms=_ms_since(started),
            retry_safe=False,
        )

    serialized = serialize_output(output)
    # Desktop adapters return a structured result even when the native action
    # failed. Do not translate an explicit ok=false into tool success.
    native = serialized.get("result")
    if tool_cls.category == "desktop" and isinstance(native, dict) and native.get("ok") is False:
        return ToolExecutionResult(
            status=ObservationStatus.FAILED_PERMANENT,
            output=serialized, error_code=native.get("error_code") or "desktop_action_failed",
            error_message=native.get("message") or "Desktop action failed.",
            duration_ms=_ms_since(started), retry_safe=False,
        )
    empty = not serialized or (tool_cls.id == "filesystem.search_files" and serialized.get("results") == [])

    return ToolExecutionResult(
        status=ObservationStatus.EMPTY if empty else ObservationStatus.SUCCEEDED,
        output=serialized,
        duration_ms=_ms_since(started),
        retry_safe=tool_cls.retry_safe,
    )


def _ms_since(started: float) -> float:
    return round((time.monotonic() - started) * 1000.0, 3)


def _summarize_validation_errors(exc: ValidationError) -> str:
    errors = exc.errors()
    parts: list[str] = []
    for err in errors[:3]:
        loc = ".".join(str(x) for x in err.get("loc", ()))
        msg = err.get("msg", "")
        parts.append(f"{loc}: {msg}" if loc else msg)
    if len(errors) > 3:
        parts.append(f"(+{len(errors) - 3} more)")
    return "; ".join(parts)