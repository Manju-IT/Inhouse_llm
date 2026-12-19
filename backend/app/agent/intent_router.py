"""Conservative deterministic routing for single filename searches."""
import re
from .contracts import AgentPlanDraft, PlanStep
from ..database.enums import PlanStepKind


def filename_plan(instruction: str) -> AgentPlanDraft | None:
    text = instruction.strip().rstrip("?!")
    explicit = re.fullmatch(r'(reveal file|open file)\s+"([^"\n]+)"', text, re.I)
    if explicit:
        tool = "filesystem.open_file" if explicit.group(1).lower() == "open file" else "filesystem.open_containing_folder"
        return AgentPlanDraft(rationale="Direct file action; no model required.", steps=[PlanStep(step_id="file_action", step_index=0, kind=PlanStepKind.TOOL_CALL, description="Launch the requested file action.", tool_id=tool, tool_input={"path": explicit.group(2)})])
    open_requested = bool(re.match(r"(?:please\s+)?find and open\s+", text, re.I))
    if open_requested:
        text = re.sub(r"^(?:please\s+)?find and open\s+", "find ", text, flags=re.I)
    match = re.fullmatch(r"(?:please\s+)?(?:find|search for|locate)\s+(?:my\s+|the\s+)?(.+)", text, re.I)
    if not match:
        return None
    query = re.sub(r"\s+(?:on|in)\s+(?:my\s+)?(?:laptop|computer|pc|local files)$", "", match.group(1), flags=re.I).strip()
    scope = None
    scoped = re.fullmatch(r"(.+?)\s+(?:in|on|under)\s+(?:my\s+|the\s+)?(desktop|documents|downloads)(?:\s+folder)?", query, re.I)
    if scoped:
        query, scope = scoped.group(1).strip(), scoped.group(2).lower()
    # Do not silently discard source, filters or additional actions.
    if not query or len(query) > 500 or re.search(r"\b(?:and|then|or|gmail|outlook|email|drive|calendar|folder|folders|directory|yesterday|today|latest|recent|modified|containing|about|all|every|in|on|from|with|open|download|delete|send|summarize|compare)\b|[\n;:/\\]", query, re.I):
        return None
    query = re.sub(r"\s+(?:file|document)$", "", query, flags=re.I).strip()
    if not query:
        return None
    return AgentPlanDraft(rationale="Direct filename search and reveal; no model required.", steps=[
        PlanStep(step_id="local_search", step_index=0, kind=PlanStepKind.TOOL_CALL, description="Search approved local folders by filename.", tool_id="filesystem.search_files", tool_input={"query": query, "limit": 20, **({"folder_scope": scope} if scope else {})}),
        PlanStep(step_id="local_reveal", step_index=1, kind=PlanStepKind.TOOL_CALL, description="Reveal the unique matching file in Explorer." if not open_requested else "Open the unique matching file.", tool_id="filesystem.open_file" if open_requested else "filesystem.open_containing_folder", tool_input={"path": "$unique_search_result"}, depends_on=["local_search"]),
    ])


def desktop_plan(instruction: str) -> AgentPlanDraft | None:
    raw = instruction.strip()
    raw = re.sub(r"^\s*(?:please\s+)?", "", raw, flags=re.I)
    m = re.fullmatch(r'(?:please\s+)?open\s+notepad\s+(?:and|then)\s+type\s+["“]([^"”]+)["”]\s*[.!?]?', raw, re.I)
    args = {"application": "Notepad", "text": m[1]} if m else None
    if args is None:
        m = re.fullmatch(r'open\s+calculator\s+(?:and|then)\s+calculate\s+(\d{1,8})\s*(multiplied by|divided by|plus|minus|[+*/-])\s*(\d{1,8})\.?', raw, re.I)
        if m:
            op = {"multiplied by":"*", "divided by":"/", "plus":"+", "minus":"-"}.get(m[2].lower(), m[2])
            args = {"application":"Calculator", "text":m[1]+op+m[3]}
    if args:
        return AgentPlanDraft(rationale="Bounded desktop workflow; no model required.", steps=[PlanStep(step_id="desktop_compound", step_index=0, kind=PlanStepKind.TOOL_CALL, description="Launch and interact with verified application window.", tool_id="desktop.compound_action", tool_input=args)])
    return semantic_action_plan(raw) or compose_desktop_plan(raw)


# The supported grammar is deliberately compositional: validate the *entire*
# instruction before executing anything, and bind each read to its preceding
# verified window. Unsupported clauses remain model-dependent.
_APP_ALIASES = {"vs code": "visual studio code", "vscode": "visual studio code",
                "chrome": "google chrome", "edge": "microsoft edge"}
_RESERVED = re.compile(r"\b(?:and|then|or|with|in|from|using|after|before|while|if|except|without|not|but|to|read|write|type|click|delete|send|search|download|summarize|calculate|install|uninstall|update|run|command|script|file|files|folder|directory|document|resume|spreadsheet|photo|website|gmail|outlook|email|https?)\b", re.I)
_ACTIVE_READ = r"(?:read|show(?: me)?) (?:the )?(?:text|contents?)(?: (?:displayed|shown|visible))? (?:in|on|from) (?:the )?(?:active|current|foreground) window"
_OWN_READ = r"(?:read|show(?: me)?) (?:its |the )?(?:text|contents?)(?: (?:displayed|shown|visible))?(?: (?:in|on|from) (?:that|the) window)?"
_ACTIVE_OCR = r"(?:ocr|scan|inspect visually) (?:the )?(?:active|current|foreground) window|(?:read|show(?: me)?) (?:the )?(?:visible |screen )?text (?:in|on|from) (?:the )?(?:active|current|foreground) window (?:using|with) ocr"
_OWN_OCR = r"(?:ocr|scan) (?:its |the )?(?:text|window)|(?:read|show(?: me)?) (?:its |the )?(?:visible |screen )?text (?:using|with) ocr|inspect (?:it|its window) visually"
_SIMPLE_ROUTES = {
    "show running applications": ("desktop.list_running_apps", {}),
    "list running applications": ("desktop.list_running_apps", {}),
    "show open windows": ("desktop.list_windows", {"include_protected": False}),
    "list windows": ("desktop.list_windows", {"include_protected": False}),
    "show installed applications": ("desktop.list_installed_apps", {}),
    "list installed applications": ("desktop.list_installed_apps", {}),
    "what is the active window": ("desktop.get_active_window", {}),
}


def _app_name(value: str, *, opening: bool) -> str | None:
    value = value.strip()
    if opening:
        value = re.sub(r"^(?:the )?(?:app(?:lication)? )?", "", value)
    else:
        value = re.sub(r"^the ", "", value)
    value = re.sub(r" (?:app|application|window)$", "", value).strip()
    # No filesystem paths, executable parameters, URLs, quoted payloads or
    # unparsed qualifiers may be interpreted as a launch target.
    if not re.fullmatch(r"[a-z0-9][a-z0-9 +_.-]{0,149}", value) or _RESERVED.search(value):
        return None
    if opening and re.search(r"\.(?:exe|lnk|pdf|docx?|xlsx?|pptx?|txt|csv|zip|jpg|png|html?|com|bat|cmd|ps1)$", value):
        return None
    return _APP_ALIASES.get(value, value) if opening else value


def compose_desktop_plan(instruction: str) -> AgentPlanDraft | None:
    text = instruction.strip().rstrip(".?!").casefold()
    text = re.sub(r"^please\s+", "", text)
    if not text or len(text) > 1000 or re.search(r"[\n;]", text):
        return None
    # A conjunction only separates a new supported/unsupported verb phrase;
    # every clause must parse completely before the plan is accepted.
    clauses = re.split(r"\s+(?:and\s+then|and|then)\s+|,\s*(?:then\s+)?", text)
    if len(clauses) > 8 or any(not clause.strip() for clause in clauses):
        return None
    steps: list[PlanStep] = []
    target_name = None
    target_step = None

    def add(tool, args, description, *, rationale=None):
        step_id = f"desktop_{len(steps)+1}"
        step = PlanStep(step_id=step_id, step_index=len(steps),
                        kind=PlanStepKind.TOOL_CALL, description=description,
                        tool_id=tool, tool_input=args,
                        depends_on=[steps[-1].step_id] if steps else [],
                        rationale=rationale)
        steps.append(step)
        return step_id

    for clause in clauses:
        clause = clause.strip()
        clause = re.sub(r"^please\s+", "", clause)
        if clause in _SIMPLE_ROUTES:
            tool, args = _SIMPLE_ROUTES[clause]
            add(tool, args, "Execute the requested desktop observation.")
            continue
        opening = re.fullmatch(r"(?:open|launch|start) (.+)", clause)
        switching = re.fullmatch(r"(?:switch to|activate|focus(?: on)?|bring) (.+?)(?: to the foreground)?", clause)
        if opening or switching:
            name = _app_name((opening or switching)[1], opening=bool(opening))
            if not name:
                return None
            # An explicit redundant switch after opening this same application
            # may reuse the just-verified result, avoiding a new ambiguous lookup.
            if switching and target_name and _APP_ALIASES.get(name, name) == _APP_ALIASES.get(target_name, target_name) and steps and steps[-1].step_id == target_step:
                continue
            tool = "desktop.open_named_window" if opening else "desktop.switch_named_window"
            target_step = add(tool, {"name": name},
                 "Open or activate the requested application and verify its window." if opening else "Resolve and verify the existing window.")
            target_name = name
            continue
        if re.fullmatch(r"(?:list|inspect|show) (?:the |its )?controls(?: in (?:the )?(?:active|current|foreground) window)?", clause):
            if target_step:
                add("desktop.inspect_controls", {}, "List accessible control labels in the verified window.", rationale=f"bind_verified_window:{target_step}")
            elif "window" in clause:
                add("desktop.inspect_controls", {}, "List accessible control labels in the foreground window.")
            else:
                return None
            continue
        if re.fullmatch(_ACTIVE_OCR, clause) or re.fullmatch(_OWN_OCR, clause):
            if target_step:
                add("desktop.read_window_text", {"expected_name": target_name, "mode": "ocr", "region": "window" if re.search(r"\b(?:scan|inspect|window)\b", clause) else "auto"},
                    "Recognize visible text from the previously verified window, locally.",
                    rationale=f"bind_verified_window:{target_step}")
            elif re.fullmatch(_ACTIVE_OCR, clause):
                add("desktop.read_window_text", {"mode": "ocr", "region": "window"}, "Recognize text in the active window, locally.")
            else:
                return None
            continue
        if re.fullmatch(_ACTIVE_READ, clause) or re.fullmatch(_OWN_READ, clause):
            # "its text" needs a known antecedent; bare "read text" alone is
            # ambiguous. Explicit foreground text requires no antecedent.
            if target_step:
                add("desktop.read_window_text", {"expected_name": target_name},
                    "Read accessible text only from the previously verified window.",
                    rationale=f"bind_verified_window:{target_step}")
            elif re.fullmatch(_ACTIVE_READ, clause):
                add("desktop.read_window_text", {}, "Read the active window's accessible text.")
            else:
                return None
            continue
        return None
    if not steps:
        return None
    return AgentPlanDraft(rationale="Composed desktop workflow; no model required.", steps=steps)


def semantic_action_plan(instruction: str) -> AgentPlanDraft | None:
    """Cover generic explicit control actions without per-app mappings."""
    raw = instruction.strip()
    if len(raw) > 2500 or "\n" in raw or "\r" in raw:
        return None
    match = re.fullmatch(r'(open|launch|start|switch to|activate|focus(?: on)?)\s+([^"“”]+?)\s+(?:and(?: then)?|then)\s+(.+)', raw, re.I)
    steps = []
    if match:
        opening = match[1].casefold() in {"open", "launch", "start"}
        name = _app_name(match[2].casefold(), opening=opening)
        if not name:
            return None
        steps.append(PlanStep(step_id="action_window",step_index=0,kind=PlanStepKind.TOOL_CALL,
            tool_id="desktop.open_named_window" if opening else "desktop.switch_named_window",
            tool_input={"name":name}, description="Resolve the requested window and verify its identity."))
        raw = match[3]
    else:
        active = re.fullmatch(r'(.+?)\s+in\s+(?:the\s+)?(?:active|current|foreground) window[.!?]?',raw,re.I)
        if not active:
            return None
        raw = active[1]
    visual = re.fullmatch(r'(?:visually click|visual click|click visually)\s+["“]([^"”]+)["”][.!?]?',raw,re.I)
    visual = visual or re.fullmatch(r'click\s+["“]([^"”]+)["”]\s+(?:visually|using OCR|with OCR)[.!?]?',raw,re.I)
    action = re.fullmatch(r'(click|select|expand|collapse)\s+["“]([^"”]+)["”][.!?]?',raw,re.I)
    if visual:
        args = {"action":"click","label":visual[1],"strategy":"visual"}
    elif action:
        args = {"action":action[1].casefold(),"label":action[2]}
    else:
        value = re.fullmatch(r'set\s+["“]([^"”]+)["”]\s+to\s+["“]([^"”]*)["”][.!?]?',raw,re.I)
        if not value:
            return None
        args = {"action":"set_text","label":value[1],"text":value[2]}
    if len(args["label"]) > 200 or not args["label"].strip() or len(args.get("text","")) > 2000:
        return None
    steps.append(PlanStep(step_id="action_preview",step_index=len(steps),kind=PlanStepKind.TOOL_CALL,
        tool_id="desktop.prepare_action",tool_input=args,
        description="Preview an exact accessible control or guarded visual label; no input sent.",
        depends_on=["action_window"] if steps else [],
        rationale="bind_verified_window:action_window" if steps else None))
    steps.append(PlanStep(step_id="action_execute",step_index=len(steps),kind=PlanStepKind.TOOL_CALL,
        tool_id="desktop.execute_prepared_action",tool_input={"proposal_id":"$prepared_action"},
        description="Execute the exact prepared action only after approval.",
        depends_on=["action_preview"],rationale="bind_prepared_action:action_preview"))
    return AgentPlanDraft(rationale="Composed desktop action; preview and approval required.",steps=steps)
