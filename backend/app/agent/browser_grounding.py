"""Ground adaptive browser decisions in actual task observations."""
ELEMENT_ACTIONS = {"browser.click", "browser.fill", "browser.type_text", "browser.select_option"}
INVALIDATORS = ELEMENT_ACTIONS | {"browser.navigate", "browser.go_back", "browser.go_forward",
    "browser.refresh", "browser.press_key", "browser.scroll", "browser.close_tab", "browser.close_session"}

def validate_browser_grounding(tool, args, history):
    tab = args.get("tab_id")
    if tool not in ELEMENT_ACTIONS:
        return
    if not tab:
        raise ValueError("Supply the explicit observed browser tab_id.")
    latest = None
    for row in history:
        name = row.get("tool")
        if not str(name).startswith("browser."):
            continue
        out = row.get("output") or {}
        obs = out.get("observation") or out
        row_tab = obs.get("tab_id") or (row.get("args") or {}).get("tab_id")
        if name == "browser.close_session" or name == "browser.launch":
            latest = None
        if name in INVALIDATORS and (row_tab == tab or not row_tab):
            latest = None
        if row.get("status") == "succeeded" and row_tab == tab and obs.get("observation_id"):
            latest = obs
    if not latest or latest["observation_id"] != args.get("observation_id"):
        raise ValueError("Browser observation missing or stale; observe the target tab again.")
    elements = latest.get("elements", latest.get("matched", []))
    matches = [e for e in elements if e.get("index") == args.get("element_index")]
    if len(matches) != 1 or matches[0].get("disabled") or not matches[0].get("visible", True):
        raise ValueError("Element is not a unique visible enabled target in the latest observation.")
    if matches[0].get("input_type") == "password":
        raise ValueError("Authentication must be completed manually.")
