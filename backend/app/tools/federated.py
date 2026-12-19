"""Bounded search fan-out across authorized sources, without an LLM.

Child tool policy is explicitly evaluated; the federated operation never
bypasses denies or approvals. A skipped source is reported, not guessed.
"""
from __future__ import annotations

import asyncio
from typing import Literal, Any
from pydantic import BaseModel, ConfigDict, Field
from ..database.enums import RiskLevel, ObservationStatus, PermissionDecision
from ..database.repositories import IntegrationAccountRepository
from ..services.permissions import PermissionService
from .base import Tool, ToolContext, SideEffectKind, ToolPermanentError
from .executor import invoke_tool

Source = Literal["files", "gmail", "outlook"]

class FederatedInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=500)
    sources: list[Source] = Field(min_length=1, max_length=3)
    limit: int = Field(default=10, ge=1, le=20)

class Group(BaseModel):
    source: str
    tool: str
    account_id: int | None = None
    status: Literal["searched", "skipped", "failed"]
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)

class FederatedOutput(BaseModel):
    query: str
    groups: list[Group]
    searched: int
    skipped: int
    failed: int
    total_returned: int

class FederatedSearchTool(Tool):
    id = "search.federated"
    name = "Search across files and email"
    description = ("Search approved local filenames and indexed document contents, plus explicitly selected authorized Gmail/Outlook accounts. "
                   "Returns source-grouped observations with failure and coverage information. No modifications.")
    category = "search"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    timeout_seconds = 110.0
    input_schema = FederatedInput
    output_schema = FederatedOutput

    async def execute(self, arguments: FederatedInput, context: ToolContext) -> FederatedOutput:
        jobs: list[tuple[str, str, int | None]] = []
        groups: list[Group] = []
        for source in dict.fromkeys(arguments.sources):
            if source == "files":
                jobs += [("files:filename", "filesystem.search_files", None),
                         ("files:content", "filesystem.search_content", None)]
                continue
            tool = f"integrations.{source}_search"
            if not context.settings.integrations_enabled or context.registry.get(tool) is None:
                groups.append(Group(source=source, tool=tool, status="skipped", message="Integration disabled or unavailable."))
                continue
            async with context.session_factory() as session:
                accounts = await IntegrationAccountRepository(session).list_by_provider(source)
            # Explicitly authorized API accounts only, no unverified browser identity.
            ids = sorted(a.id for a in accounts if a.status == "connected" and a.auth_kind == "api")
            if not ids:
                groups.append(Group(source=source, tool=tool, status="skipped", message="No connected OAuth account. Connect from Integrations."))
            if len(ids) > 4:
                groups.append(Group(source=source, tool=tool, status="skipped", message=f"{len(ids)-4} additional accounts omitted by the per-provider limit. Search these accounts separately."))
            jobs.extend((source, tool, aid) for aid in ids[:4])

        semaphore = asyncio.Semaphore(1)  # executor shares one AsyncSession
        async def run(source: str, tool: str, aid: int | None) -> Group:
            async with semaphore:
                info = dict(source=source, tool=tool, account_id=aid)
                cls = context.registry.get(tool)
                if cls is None:
                    return Group(**info, status="skipped", message="Tool unavailable.")
                args: dict[str, Any] = {"query": arguments.query, "limit": arguments.limit}
                if aid is not None:
                    args["account_id"] = aid
                try:
                    parsed = cls.input_schema.model_validate(args)
                    async with context.session_factory() as session:
                        decision = await PermissionService(session).decide(tool_cls=cls, arguments=parsed)
                    if decision.decision != PermissionDecision.ALLOW:
                        return Group(**info, status="skipped", message=f"Permission: {decision.decision.value}. Run the source-specific search to request approval.")
                    result = await invoke_tool(tool_cls=cls, raw_arguments=args, context=context, timeout_override=20)
                    if result.status not in (ObservationStatus.SUCCEEDED, ObservationStatus.EMPTY):
                        # Do not expose exception details or credential-bearing provider responses.
                        return Group(**info, status="failed", message=f"Source returned {result.error_code or result.status.value}. Check the connection or run a source-specific search.")
                    return Group(**info, status="searched", data=result.output or {})
                except Exception as exc:
                    return Group(**info, status="failed", message=f"Source failed ({type(exc).__name__}).")
        deadline = asyncio.get_running_loop().time() + 95
        for job in jobs:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining > 0:
                try:
                    groups.append(await asyncio.wait_for(run(*job), timeout=remaining))
                    continue
                except asyncio.TimeoutError:
                    pass
            groups.append(Group(source=job[0],tool=job[1],account_id=job[2],status="skipped",message="Combined search time budget exhausted."))
        searched = sum(g.status == "searched" for g in groups)
        if not searched:
            raise ToolPermanentError("; ".join(f"{g.source}: {g.message}" for g in groups)[:1800] or "No selected source available.", code="no_search_sources")
        # Avoid duplicate file results in the global count; keep source-local ranks.
        files = {str(row.get("path")).casefold() for g in groups if g.source.startswith("files:") for row in g.data.get("results", []) if row.get("path")}
        emails = sum(len(g.data.get("hits", [])) for g in groups if g.account_id is not None)
        return FederatedOutput(query=arguments.query, groups=groups, searched=searched,
            skipped=sum(g.status=="skipped" for g in groups), failed=sum(g.status=="failed" for g in groups),
            total_returned=len(files)+emails)
