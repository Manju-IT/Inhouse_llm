"""Explicit multi-source requests; never silently broaden a single-source search."""
import re
from .contracts import AgentPlanDraft, PlanStep
from ..database.enums import PlanStepKind

def federated_plan(instruction: str) -> AgentPlanDraft | None:
    text = instruction.strip()
    m = re.fullmatch(r'(?:please\s+)?(?:find|search(?: for)?|look for)\s+(.+?)\s+(?:everywhere|across all (?:connected )?sources|across all (?:my )?files and emails)[.!]?', text, re.I)
    if m:
        query, sources = m[1], ["files","gmail","outlook"]
    else:
        m = re.fullmatch(r'(?:please\s+)?(?:find|search(?: for)?|look for)\s+(.+?)\s+(?:in|across)\s+((?:local files|files|gmail|outlook)(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)(?:local files|files|gmail|outlook)){1,2})[.!]?', text,re.I)
        if not m:
            return None
        query = m[1]
        sources = list(dict.fromkeys("files" if word in ("local files","files") else word for word in re.findall(r"local files|files|gmail|outlook", m[2].lower())))
        if len(sources) < 2:
            return None
    query = query.strip()
    if not query or len(query)>500 or re.search(r'\b(?:and|then)\s+(?:open|send|delete|download|read|move|archive|run|click|forward|reply)\b',query,re.I):
        return None
    return AgentPlanDraft(rationale="Direct multi-source search; no model required.", steps=[
        PlanStep(step_id="federated_direct",step_index=0,kind=PlanStepKind.TOOL_CALL,
                 description="Search selected authorized sources and report coverage.",
                 tool_id="search.federated",tool_input={"query":query,"sources":sources})])
