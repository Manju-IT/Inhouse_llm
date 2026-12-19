"""Conservative direct routes: never discard unparsed clauses."""
import re
from urllib.parse import urlencode
from .contracts import AgentPlanDraft, PlanStep
from ..database.enums import PlanStepKind


def browser_plan(instruction):
    text = instruction.strip()
    # Accept a literal URL or a Markdown link with an identical URL label.
    m = re.fullmatch(r'(?:please\s+)?(?:open|visit|navigate to)\s+(\[https?://[^\]\s]+\]\(https?://[^\s)]+\)|https?://[^\s<>]+?)(?:\s+in (?:the )?browser)?(?:\s+(?:and|then)\s+(inspect (?:the )?search field|read (?:the )?page|inspect (?:the )?page))?\s*[.!]?', text, re.I)
    if m:
        url = m[1]
        if url.startswith("["):
            label, target = url[1:-1].split("](", 1)
            if label != target:
                return None
            url = target
        # Validation occurs inside the tool before launching; even malformed
        # explicit HTTP(S) requests fail directly instead of involving Ollama.
        tool, args = 'browser.visit_and_observe', {'url': url, 'inspect_search': bool(m[2] and 'search field' in m[2].lower())}
        if m[2] and m[2].lower().startswith('read'):
            args['read_full'] = True
    elif (search := re.fullmatch(r'(?:please\s+)?search\s+(wikipedia|google|bing)\s+for\s+(.+?)\s*[.!]?', text,re.I)):
        query = search[2]
        if re.search(r'\b(?:and|then)\s+(?:open|send|delete|download|read|click|run|type|inspect)\b', query, re.I):
            return None
        base, param = {"wikipedia": ("https://en.wikipedia.org/w/index.php", "search"),
                       "google": ("https://www.google.com/search", "q"),
                       "bing": ("https://www.bing.com/search", "q")}[search[1].lower()]
        tool, args = 'browser.visit_and_observe', {'url': base + '?' + urlencode({param: query}), 'inspect_search': False}
    elif re.fullmatch(r'(?:please\s+)?(?:list|show) (?:the )?(?:open )?browser tabs[.!?]?', text,re.I):
        tool,args='browser.list_tabs',{}
    elif re.fullmatch(r'(?:please\s+)?(?:read|inspect) (?:the )?(?:currently open|current|active) (?:webpage|web page|page)[.!?]?',text,re.I):
        tool,args=('browser.read_text',{'text_limit':50000}) if re.match(r'(?:please\s+)?read',text,re.I) else ('browser.observe',{})
    else: return None
    return AgentPlanDraft(rationale='Direct browser workflow; no model required.',steps=[PlanStep(step_id='browser_direct',step_index=0,kind=PlanStepKind.TOOL_CALL,description='Execute explicit browser operation and observe result.',tool_id=tool,tool_input=args)])
