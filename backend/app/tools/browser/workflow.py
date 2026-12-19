"""Bounded, approved navigation and observation without model inference."""
from pydantic import BaseModel, ConfigDict, Field
from ...browser.types import PageObservation, ElementInfo
from ...database.enums import RiskLevel
from ..base import Tool, ToolContext, ToolPermanentError, SideEffectKind
from ._helpers import check_browser_available, require_manager, resolve_tab_id

class VisitInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    url: str = Field(min_length=1, max_length=4000)
    inspect_search: bool = False
    read_full: bool = False

class VisitOutput(BaseModel):
    observation: PageObservation
    search_fields: list[ElementInfo]
    search_field_found: bool | None = None
    read_full: bool = False

class BrowserVisitTool(Tool):
    id = 'browser.visit_and_observe'
    name = 'Visit and inspect webpage'
    description = 'Open an explicit HTTP(S) URL in the dedicated browser and observe its DOM. May launch the browser.'
    category = 'browser'
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    timeout_seconds = 120.0
    input_schema = VisitInput
    output_schema = VisitOutput

    @classmethod
    async def is_available(cls, context):
        try:
            require_manager(context)
        except ToolPermanentError as exc:
            return False, exc.message
        # Actual launch/probe is bounded by the tool budget, not the five
        # second availability check (which may be too short on Windows).
        return True, None

    async def execute(self, arguments, context):
        from ...browser.urls import validate_url
        try:
            validate_url(arguments.url)
        except ValueError as exc:
            raise ToolPermanentError(str(exc), code="invalid_url") from exc
        mgr = require_manager(context)
        try:
            await mgr.ensure_running()
            tab = mgr.active_tab_id()
            if tab is None:
                tab = (await mgr.open_tab()).tab_id
        except Exception as exc:
            raise ToolPermanentError(f"Cannot start a browser tab: {exc}", code="browser_start_failed") from exc
        try:
            result = await mgr.navigate(tab, arguments.url)
        except Exception as exc:
            raise ToolPermanentError("Browser or tab became unavailable before navigation; submit a new Open URL request.", code="browser_navigation_unavailable") from exc
        if not result.ok:
            raise ToolPermanentError(result.message, code=result.error_code or 'navigation_failed')
        obs = result.observation
        if obs is None or not obs.url:
            raise ToolPermanentError("Navigation was issued but fresh page content could not be captured. Reopen or read the page again.", code="observation_failed")
        if arguments.read_full and obs.truncated_text:
            try:
                obs = await mgr.observe(tab, text_limit=50000)
            except Exception:
                # Preserve the verified navigation and available preview.
                pass
        fields = [e for e in obs.elements if e.visible and not e.disabled and e.role.value in ('input','textbox','combobox') and (e.input_type == 'search' or 'search' in ' '.join((e.name,e.aria_label,e.placeholder)).casefold())]
        return VisitOutput(observation=obs, search_fields=fields, search_field_found=bool(fields) if arguments.inspect_search else None, read_full=arguments.read_full)
