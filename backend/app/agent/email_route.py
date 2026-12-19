"""Direct, source-scoped mailbox workflows; no LLM or model-generated IDs."""
import re
from .contracts import AgentPlanDraft, PlanStep
from ..database.enums import PlanStepKind

_PROVIDER = r"(gmail|outlook)"
_ID = r'([A-Za-z0-9_=.\-+/:%]+)'
_ACCOUNT = r'(?: using account ([1-9]\d{0,8}))?'


def email_plan(instruction: str) -> AgentPlanDraft | None:
    text = re.sub(r'^please\s+', '', instruction.strip(), flags=re.I)
    # UI result buttons send exact, source-scoped IDs, not untrusted subjects.
    for verb, operation in (
        (r'read', 'read_message'),
        (r'list attachments (?:for|of)', 'list_attachments'),
        (r'get original link (?:for|of)', 'open_original'),
    ):
        m = re.fullmatch(verb+r'\s+'+_PROVIDER+r'\s+(?:message|email)\s+"'+_ID+r'"'+_ACCOUNT+r'\.?', text, re.I)
        if m:
            provider, item, account = m.groups()
            args = {'item_id': item}
            if account: args['account_id'] = int(account)
            if operation == 'open_original':
                args['provider'] = provider.lower()
                return _plan('integrations.open_original', args)
            return _plan(f'integrations.{provider.lower()}_{operation}', args)

    m = re.fullmatch(r'download\s+'+_PROVIDER+r'\s+attachment\s+"'+_ID+r'"\s+from message\s+"'+_ID+r'"'+_ACCOUNT+r'\.?', text,re.I)
    if m:
        provider, attachment, item, account = m.groups()
        args = {'item_id':item, 'attachment_id':attachment}
        if account: args['account_id'] = int(account)
        return _plan(f'integrations.{provider.lower()}_retrieve_attachment', args)

    # Source and requested query must both be explicit. Do not reinterpret
    # unrelated follow-up actions as a search-only task.
    m = re.fullmatch(r'(?:search|find|look for)\s+'+_PROVIDER+r'\s+for\s+(.+?)'+_ACCOUNT+r'\.?', text, re.I)
    if m:
        provider, query, account = m.groups()
    else:
        m = re.fullmatch(r'(?:search(?: for)?|find|look for)\s+(.+?)\s+(?:in|from)\s+(?:my\s+)?'+_PROVIDER+_ACCOUNT+r'\.?', text,re.I)
        if not m: return None
        query, provider, account = m.groups()
    if re.search(r'\b(?:and|then)\s+(?:open|send|delete|forward|reply|download|read|move|archive|click|run)\b', query, re.I):
        return None
    query = re.sub(r'^(?:the|my)\s+', '', query.strip(), flags=re.I)
    if not query or len(query) > 2000: return None
    args = {'query': query}
    # Explicit attachment-only phrases, not guessed from generic "document".
    attach = re.fullmatch(r'(?:emails?|messages?)\s+with attachments(?:\s+(?:about|for|matching)\s+(.+))?', query, re.I)
    if attach:
        args = {'query': attach[1], 'has_attachments': True}
    if account: args['account_id'] = int(account)
    return _plan(f'integrations.{provider.lower()}_search', args)


def _plan(tool: str, args: dict) -> AgentPlanDraft:
    return AgentPlanDraft(rationale='Direct email workflow; no model required.',steps=[
        PlanStep(step_id='email_direct',step_index=0,kind=PlanStepKind.TOOL_CALL,
                 description='Use the selected authorized mailbox and return grounded results.',
                 tool_id=tool,tool_input=args)
    ])
