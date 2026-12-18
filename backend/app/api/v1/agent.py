"""Agent introspection API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from ..deps import get_settings_dep
from ...config import Settings
from ...tools.base import Tool, ToolContext, ToolServices
from ...tools.registry import ToolRegistry


router = APIRouter(prefix="/agent")


class ToolSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str
    category: str
    risk: str
    side_effects: str
    retry_safe: bool
    timeout_seconds: float
    available: bool
    unavailable_reason: str | None = None


class ToolListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ToolSummary]
    total: int


class ToolDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str
    category: str
    risk: str
    side_effects: str
    retry_safe: bool
    timeout_seconds: float
    available: bool
    unavailable_reason: str | None = None
    scope_candidates: list[str]
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)


class AgentStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tools_registered: int
    task_runner_active: bool
    task_runner_poll_seconds: float
    event_bus_subscribers: int


def _registry(request: Request) -> ToolRegistry:
    registry = getattr(request.app.state, "tool_registry", None)
    if registry is None:
        from ...tools.registry import default_registry

        registry = default_registry
    return registry


def _context(
    request: Request, settings: Settings, registry: ToolRegistry
) -> ToolContext:
    return ToolContext(
        settings=settings,
        session_factory=getattr(request.app.state, "session_factory", None),
        registry=registry,
        services=ToolServices(
            extractor_registry=getattr(request.app.state, "extractor_registry", None),
            search_service=getattr(request.app.state, "search_service", None),
            document_service=getattr(request.app.state, "document_service", None),
            browser_manager=getattr(request.app.state, "browser_manager", None),
            integration_registry=getattr(request.app.state, "integration_registry", None),
            attachment_service=getattr(request.app.state, "attachment_service", None),
            desktop_manager=getattr(request.app.state, "desktop_manager", None),
        ),
    )


async def _summarize(tool_cls: type[Tool], context: ToolContext) -> ToolSummary:
    try:
        available, reason = await tool_cls.is_available(context)
    except Exception:  # pragma: no cover - defensive
        available, reason = False, "availability check raised an exception"
    return ToolSummary(
        id=tool_cls.id,
        name=tool_cls.name,
        description=tool_cls.description.strip(),
        category=tool_cls.category,
        risk=tool_cls.risk.value,
        side_effects=tool_cls.side_effects.value,
        retry_safe=tool_cls.retry_safe,
        timeout_seconds=tool_cls.timeout_seconds,
        available=available,
        unavailable_reason=reason,
    )


@router.get("/tools", response_model=ToolListResponse, summary="List tools")
async def list_tools(
    request: Request,
    settings: Settings = Depends(get_settings_dep),
) -> ToolListResponse:
    registry = _registry(request)
    context = _context(request, settings, registry)
    summaries: list[ToolSummary] = []
    for tool_cls in registry.list_all():
        summaries.append(await _summarize(tool_cls, context))
    return ToolListResponse(items=summaries, total=len(summaries))


@router.get(
    "/tools/{tool_id:path}",
    response_model=ToolDetail,
    summary="Tool details",
)
async def get_tool(
    tool_id: str,
    request: Request,
    settings: Settings = Depends(get_settings_dep),
) -> ToolDetail:
    registry = _registry(request)
    tool_cls = registry.get(tool_id)
    if tool_cls is None:
        from ...errors import NotFoundError

        raise NotFoundError(f"Tool not found: {tool_id}")

    context = _context(request, settings, registry)
    try:
        available, reason = await tool_cls.is_available(context)
    except Exception:
        available, reason = False, "availability check raised an exception"

    try:
        input_schema = tool_cls.input_schema.model_json_schema()
    except Exception:
        input_schema = {}
    try:
        output_schema = tool_cls.output_schema.model_json_schema()
    except Exception:
        output_schema = {}

    try:
        default_args = tool_cls.input_schema.model_validate({})
        scopes = tool_cls.scope_candidates(default_args)
    except Exception:
        scopes = tool_cls.scope_candidates(None)

    return ToolDetail(
        id=tool_cls.id,
        name=tool_cls.name,
        description=tool_cls.description.strip(),
        category=tool_cls.category,
        risk=tool_cls.risk.value,
        side_effects=tool_cls.side_effects.value,
        retry_safe=tool_cls.retry_safe,
        timeout_seconds=tool_cls.timeout_seconds,
        available=available,
        unavailable_reason=reason,
        scope_candidates=scopes,
        input_schema=input_schema,
        output_schema=output_schema,
    )


@router.get(
    "/status",
    response_model=AgentStatusResponse,
    summary="Agent runtime status",
)
async def agent_status(
    request: Request,
    settings: Settings = Depends(get_settings_dep),
) -> AgentStatusResponse:
    registry = _registry(request)
    runner = getattr(request.app.state, "task_runner", None)
    bus = getattr(request.app.state, "event_bus", None)
    subscribers = 0
    if bus is not None:
        try:
            subscribers = sum(
                len(q) for q in bus._subscribers.values()  # noqa: SLF001
            )
        except Exception:
            subscribers = 0
    return AgentStatusResponse(
        tools_registered=len(registry),
        task_runner_active=runner is not None and runner._loop_task is not None,  # noqa: SLF001
        task_runner_poll_seconds=settings.task_queue_poll_seconds,
        event_bus_subscribers=subscribers,
    )