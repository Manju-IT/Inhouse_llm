"""Calendar search tool (unified over Google Calendar and Outlook Calendar)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ...integrations.contracts import SearchQuery
from ...integrations.errors import IntegrationError
from ..base import SideEffectKind, Tool, ToolContext, ToolPermanentError
from ._helpers import (
    iso,
    map_integration_error,
    require_registry,
    resolve_account,
)


class _CalendarSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["google_calendar", "outlook_calendar"]
    query: str | None = Field(default=None, max_length=2000)
    time_min: datetime | None = None
    time_max: datetime | None = None
    calendar_id: str | None = Field(default=None, max_length=500)
    limit: int = Field(default=25, ge=1, le=200)
    page_token: str | None = Field(default=None, max_length=1000)
    account_id: int | None = None


class _CalendarEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str
    title: str
    start: str | None
    end: str | None
    all_day: bool
    location: str | None
    organizer: str | None
    attendees: list[str]
    status: str | None
    url: str | None


class _CalendarSearchOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_key: str
    provider: str
    time_min: str | None
    time_max: str | None
    total: int
    next_page_token: str | None
    events: list[_CalendarEvent]


class CalendarSearchTool(Tool):
    id = "integrations.calendar_search"
    name = "Search calendar events"
    description = (
        "Search events on an authorized Google or Outlook calendar. "
        "Accepts a text query and/or a time range (``time_min``, "
        "``time_max``). Defaults to a 30-day window around now when no "
        "range is given. Read-only."
    )
    category = "integrations"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 60.0
    input_schema = _CalendarSearchInput  # type: ignore[assignment]
    output_schema = _CalendarSearchOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: _CalendarSearchInput, context: ToolContext
    ) -> _CalendarSearchOutput:
        registry = require_registry(context)
        provider = registry.require(arguments.provider)
        async with context.session_factory() as session:  # type: ignore[union-attr]
            account = await resolve_account(
                session,
                provider=arguments.provider,
                account_id=arguments.account_id,
            )
            now = datetime.now(timezone.utc)
            time_min = arguments.time_min
            time_max = arguments.time_max
            if time_min is None and time_max is None:
                time_min = now - timedelta(days=1)
                time_max = now + timedelta(days=30)
            q = SearchQuery(
                text=arguments.query,
                time_min=time_min,
                time_max=time_max,
                calendar_id=arguments.calendar_id,
                limit=arguments.limit,
                page_token=arguments.page_token,
            )
            try:
                hits = await provider.search(account, q)
            except IntegrationError as exc:
                raise map_integration_error(exc) from exc

        return _CalendarSearchOutput(
            account_key=account.account_key,
            provider=arguments.provider,
            time_min=iso(time_min),
            time_max=iso(time_max),
            total=len(hits),
            next_page_token=getattr(hits, "next_page_token", None),
            events=[
                _CalendarEvent(
                    item_id=h.item_id,
                    title=h.title,
                    start=h.metadata.get("start_iso"),
                    end=h.metadata.get("end_iso"),
                    all_day=bool(h.metadata.get("all_day")),
                    location=h.metadata.get("location"),
                    organizer=h.metadata.get("organizer"),
                    attendees=list(h.metadata.get("attendees") or []),
                    status=h.metadata.get("status"),
                    url=h.url,
                )
                for h in hits
            ],
        )