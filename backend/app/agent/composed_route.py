"""Deterministic multi-tool mailbox workflows with persisted result bindings."""
import re
from .contracts import AgentPlanDraft, PlanStep
from ..database.enums import PlanStepKind

RATIONALE = "Composed mailbox workflow; grounded choices and normal tool approvals."
_PROVIDER = r"(gmail|outlook)"
_ACCOUNT = r"(?: using account ([1-9]\d{0,8}))?"

def composed_plan(instruction: str) -> AgentPlanDraft | None:
    text = re.sub(r"^please\s+", "", instruction.strip(), flags=re.I).rstrip(".")
    # Explicit filename search narrows the Gmail query using its native syntax.
    m = re.fullmatch(r'(?:find|search for) (?:the )?attachment "([^"\r\n]{1,200})" in (?:my )?'+_PROVIDER+_ACCOUNT+r' and (download(?: and read)? (?:it|the attachment)|read (?:it|the attachment))', text, re.I)
    filename = None
    if m:
        filename, provider, account, action = m.groups()
        query = filename
        exact_filename = True
    else:
        m = re.fullmatch(r'(?:find|search(?: for)?|look for) (.+?) in (?:my )?'+_PROVIDER+_ACCOUNT+r' (?:and|then) (read (?:it|the (?:email|message))|list (?:its |the )?attachments|download (?:(?:the|its) )?attachment(?: "[^"\r\n]{1,200}")?(?: and read (?:it|the attachment))?)', text,re.I)
        if not m: return None
        query, provider, account, action = m.groups()
        exact_filename = False
        name = re.search(r'"([^"\r\n]+)"', action)
        filename = name[1] if name else None
    query = re.sub(r"^(?:the|my)\s+", "", query.strip(), flags=re.I) if not exact_filename else query
    if not query or len(query)>500 or re.search(r'\b(?:and|then)\s+(?:open|send|delete|forward|reply|download|read|move|archive|click|run)\b',query,re.I):
        return None
    provider = provider.lower()
    action = action.lower()
    download = exact_filename or action.startswith("download")
    list_only = action.startswith("list")
    args = {"query":query,"limit":8}
    if exact_filename and provider=="gmail":
        # Quotes cannot be embedded, and do not permit operators in filename.
        if re.search(r'[\\\x00-\x1f]',filename): return None
        args = {"raw_query":f'filename:"{filename}"',"limit":8}
    if download or list_only: args["has_attachments"] = True
    if account: args["account_id"] = int(account)
    def step(i, sid, tool, args, desc, deps=()):
        return PlanStep(step_id=sid,step_index=i,kind=PlanStepKind.TOOL_CALL,
                        description=desc,tool_id=tool,tool_input=args,depends_on=list(deps))
    steps = [step(0,"mail_search",f"integrations.{provider}_search",args,"Find bounded candidate emails in the selected account.")]
    if download:
        steps += [
            step(1,"mail_discover","integrations.discover_attachments",{"filename":filename}, "Inspect attachment lists from search results; never guess an attachment ID.",("mail_search",)),
            step(2,"mail_download",f"integrations.{provider}_retrieve_attachment",{"require_text": "read" in action},"Download the unique verified attachment, with normal approval, and extract text.",("mail_discover",))]
    else:
        operation = "list_attachments" if list_only else "read_message"
        steps.append(step(1,"mail_unique",f"integrations.{provider}_{operation}",{},"Use only a unique verified message; otherwise request a result selection.",("mail_search",)))
    return AgentPlanDraft(rationale=RATIONALE,steps=steps)
