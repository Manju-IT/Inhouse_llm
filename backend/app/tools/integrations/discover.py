"""Read-only bounded inspection of authorized candidate messages."""
from __future__ import annotations
import asyncio
import logging

logger = logging.getLogger(__name__)
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from ...database.enums import RiskLevel, ObservationStatus, PermissionDecision
from ...services.permissions import PermissionService
from ..base import Tool, ToolContext, ToolPermanentError, SideEffectKind
from ..executor import invoke_tool

class MessageRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(min_length=1,max_length=200)
    title: str = Field(default="",max_length=500)

class DiscoverInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["gmail","outlook"]
    account_id: int = Field(gt=0)
    messages: list[MessageRef] = Field(min_length=1,max_length=8)
    filename: str | None = Field(default=None,max_length=200)
    search_bounded: bool = True

class Candidate(BaseModel):
    item_id: str
    title: str
    attachment_id: str
    filename: str
    mime_type: str | None = None
    size_bytes: int | None = None

class DiscoverOutput(BaseModel):
    provider: Literal["gmail","outlook"]
    account_id: int
    filename: str | None
    candidates: list[Candidate]
    inspected: int
    skipped: int
    complete: bool
    reason: str

class DiscoverAttachmentsTool(Tool):
    id="integrations.discover_attachments"
    name="Inspect candidate mail attachments"
    description="List attachment metadata for at most eight explicitly supplied messages in one account, matching an optional exact filename. No downloads."
    category="integrations"
    risk=RiskLevel.READ_ONLY
    side_effects=SideEffectKind.READ
    timeout_seconds=80.0
    input_schema=DiscoverInput
    output_schema=DiscoverOutput

    async def execute(self, arguments: DiscoverInput, context: ToolContext) -> DiscoverOutput:
        cls=context.registry.get(f"integrations.{arguments.provider}_list_attachments")
        if cls is None:
            raise ToolPermanentError("Attachment listing is not available.",code="unavailable")
        # The executor shares one SQLAlchemy AsyncSession with its tools.
        # Never run its child DB operations concurrently.
        sem=asyncio.Semaphore(1)
        async def inspect(ref: MessageRef):
            async with sem:
                raw={"account_id":arguments.account_id,"item_id":ref.item_id}
                try:
                    parsed=cls.input_schema.model_validate(raw)
                    async with context.session_factory() as session:
                        decision=await PermissionService(session).decide(tool_cls=cls,arguments=parsed)
                    if decision.decision != PermissionDecision.ALLOW:
                        return None
                    result=await invoke_tool(tool_cls=cls,raw_arguments=raw,context=context,timeout_override=15)
                    data=result.output or {}
                    if (result.status != ObservationStatus.SUCCEEDED or data.get("account_id") != arguments.account_id
                        or data.get("item_id") != ref.item_id or not isinstance(data.get("attachments"),list)
                        or data.get("total") != len(data["attachments"])):
                        return None
                    candidates=[]
                    for a in data["attachments"]:
                        if not isinstance(a,dict) or type(a.get("is_inline")) is not bool: return None
                        if a["is_inline"]: continue
                        name=a.get("filename")
                        aid=a.get("attachment_id")
                        if not isinstance(name,str) or not isinstance(aid,str) or not 0<len(aid)<=500: return None
                        if arguments.filename and name.casefold()!=arguments.filename.casefold(): continue
                        candidates.append(Candidate(item_id=ref.item_id,title=ref.title,attachment_id=aid,
                            filename=name,mime_type=a.get("mime_type"),size_bytes=a.get("size_bytes")))
                    return candidates
                except Exception as exc:
                    logger.warning("attachment_discovery.child_failed",extra={"error_type":type(exc).__name__})
                    return None
        messages=list({m.item_id:m for m in arguments.messages}.values())
        results=[]
        deadline=asyncio.get_running_loop().time()+65
        for message in messages:
            remaining=deadline-asyncio.get_running_loop().time()
            if remaining<=0:
                results.append(None)
                continue
            try:
                results.append(await asyncio.wait_for(inspect(message),timeout=remaining))
            except asyncio.TimeoutError:
                results.append(None)
        all_candidates=[c for r in results if r is not None for c in r]
        unique=list({(c.item_id,c.attachment_id):c for c in all_candidates}.values())
        skipped=sum(r is None for r in results)
        complete=not arguments.search_bounded and not skipped and len(unique)<=100
        reason=("Candidate coverage incomplete; refine search or select a result." if not complete
                else "Select an attachment if multiple matches exist." if len(unique)>1
                else "No matching non-inline attachment found." if not unique else "One matching attachment found.")
        return DiscoverOutput(provider=arguments.provider,account_id=arguments.account_id,filename=arguments.filename,
            candidates=unique[:100],inspected=len(results)-skipped,skipped=skipped,complete=complete,reason=reason)
