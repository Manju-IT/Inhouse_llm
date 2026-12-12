"""Browser lifecycle tools: launch, close, list sessions."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from ...database.enums import RiskLevel
from ...database.models import BrowserSession
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import check_browser_available, require_manager, session_running_state


# --- browser.launch ---------------------------------------------------


class _LaunchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, max_length=200)
    headless: bool | None = None
    channel: str | None = Field(default=None, max_length=32)
    initial_url: str | None = Field(default=None, max_length=4000)
    profile_name: str = Field(default="default", max_length=100)


class _LaunchOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    label: str | None
    channel: str | None
    headless: bool
    profile_name: str
    initial_url: str | None


class BrowserLaunchTool(Tool):
    id = "browser.launch"
    name = "Launch browser"
    description = (
        "Launch the dedicated PersonalOS browser (persistent profile). "
        "Only one session can be running at a time; close it before "
        "launching another. Visible by default so the user can manually "
        "authenticate."
    )
    category = "browser"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 90.0
    input_schema = _LaunchInput  # type: ignore[assignment]
    output_schema = _LaunchOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        available, reason = await check_browser_available(context)
        if not available:
            return False, reason
        mgr = context.services.browser_manager
        if mgr is not None and mgr.is_running():
            return False, "A browser session is already running (close it first)."
        return True, None

    async def execute(  # type: ignore[override]
        self, arguments: _LaunchInput, context: ToolContext
    ) -> _LaunchOutput:
        mgr = require_manager(context)
        try:
            row = await mgr.launch(
                headless=arguments.headless,
                channel=arguments.channel,
                initial_url=arguments.initial_url,
                label=arguments.label,
                profile_name=arguments.profile_name,
            )
        except Exception as exc:
            code = getattr(exc, "code", "launch_failed")
            message = getattr(exc, "message", str(exc))
            raise ToolPermanentError(message[:1000], code=code) from exc

        return _LaunchOutput(
            session_id=row.public_id,
            label=row.label,
            channel=row.channel,
            headless=row.headless,
            profile_name=row.profile_name,
            initial_url=row.initial_url,
        )


# --- browser.close_session ---------------------------------------------


class _CloseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=200)


class _CloseOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    closed: bool
    session_id: str | None
    reason: str | None


class BrowserCloseTool(Tool):
    id = "browser.close_session"
    name = "Close browser session"
    description = (
        "Close the currently running browser session. The persistent "
        "profile is preserved on disk so login state survives between "
        "sessions."
    )
    category = "browser"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 30.0
    input_schema = _CloseInput  # type: ignore[assignment]
    output_schema = _CloseOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return await check_browser_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _CloseInput, context: ToolContext
    ) -> _CloseOutput:
        mgr = require_manager(context)
        session_id = mgr.session_public_id()
        was_running = mgr.is_running()
        reason = arguments.reason or "user_requested"
        try:
            await mgr.close(reason=reason)
        except Exception as exc:
            raise ToolPermanentError(
                f"Failed to close browser: {type(exc).__name__}: {exc}",
                code="close_failed",
            ) from exc
        return _CloseOutput(
            closed=was_running,
            session_id=session_id,
            reason=reason if was_running else None,
        )


# --- browser.list_sessions ---------------------------------------------


class _SessionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    label: str | None
    profile_name: str
    channel: str | None
    headless: bool
    started_at: str
    last_active_at: str
    closed_at: str | None
    exit_reason: str | None
    is_live: bool


class _ListInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=20, ge=1, le=200)


class _ListOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[_SessionItem]
    total: int


class BrowserListSessionsTool(Tool):
    id = "browser.list_sessions"
    name = "List browser sessions"
    description = (
        "List recent browser sessions (live and historical). Historical "
        "sessions cannot be resumed; they are audit records only."
    )
    category = "browser"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    retry_safe = True
    timeout_seconds = 15.0
    input_schema = _ListInput  # type: ignore[assignment]
    output_schema = _ListOutput  # type: ignore[assignment]

    @classmethod
    async def is_available(cls, context: ToolContext) -> tuple[bool, str | None]:
        return await check_browser_available(context)

    async def execute(  # type: ignore[override]
        self, arguments: _ListInput, context: ToolContext
    ) -> _ListOutput:
        mgr = require_manager(context)
        live_id = mgr.session_public_id()
        rows: list[BrowserSession] = []
        try:
            async with context.session_factory() as session:  # type: ignore[union-attr]
                stmt = (
                    select(BrowserSession)
                    .order_by(BrowserSession.started_at.desc())
                    .limit(arguments.limit)
                )
                rows = list((await session.execute(stmt)).scalars().all())
        except Exception:
            rows = []

        items = [
            _SessionItem(
                session_id=row.public_id,
                label=row.label,
                profile_name=row.profile_name,
                channel=row.channel,
                headless=row.headless,
                started_at=row.started_at.isoformat(),
                last_active_at=row.last_active_at.isoformat(),
                closed_at=row.closed_at.isoformat() if row.closed_at else None,
                exit_reason=row.exit_reason,
                is_live=(row.public_id == live_id),
            )
            for row in rows
        ]
        return _ListOutput(items=items, total=len(items))