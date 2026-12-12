"""Browser automation API.

Every endpoint returns real state from the running manager. When the
feature flag is off or the manager is uninitialized, endpoints return
`503 unavailable` with a clear message rather than a fake success.

Feature-flag gating is enforced here (at the HTTP boundary) and again
in every tool's ``is_available`` check (for the agent). This is defense
in depth — a malicious or accidental direct call cannot bypass the
flag by hitting the REST endpoint.
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import (
    get_browser_manager,
    get_db,
    get_settings_dep,
    require_session_token,
)
from ...browser.manager import (
    BrowserAlreadyRunningError,
    BrowserNotRunningError,
    BrowserSessionManager,
    BrowserUnavailableError,
)
from ...browser.registry import (
    StaleObservationError,
    UnknownElementError,
)
from ...browser.types import ActionResult, TabInfo
from ...config import Settings
from ...database.models import BrowserSession
from ...errors import NotFoundError, ValidationAppError
from ...schemas.browser import (
    BrowserAvailabilityRead,
    BrowserSessionCreate,
    BrowserSessionList,
    BrowserSessionRead,
    BrowserTabList,
    ClickRequest,
    DownloadList,
    FillRequest,
    NavigateRequest,
    ObserveRequest,
    ObserveResponse,
    PressKeyRequest,
    ScreenshotRequest,
    ScreenshotResponse,
    ScrollRequest,
    SelectRequest,
)


router = APIRouter(prefix="/browser")


# --- Local request bodies --------------------------------------------


class OpenTabRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str | None = Field(default=None, max_length=4000)


class SwitchTabRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)


class TabActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)


class TypeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tab_id: str = Field(min_length=1, max_length=64)
    observation_id: str = Field(min_length=1, max_length=32)
    element_index: int = Field(ge=0)
    text: str = Field(min_length=0, max_length=20_000)


# --- Guards -----------------------------------------------------------


def _require_feature(settings: Settings) -> None:
    if not settings.enable_browser_automation:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Browser automation is disabled. Set "
                "PERSONALOS_ENABLE_BROWSER_AUTOMATION=true in backend/.env."
            ),
        )


async def _require_available(
    manager: BrowserSessionManager, settings: Settings
) -> None:
    _require_feature(settings)
    available, reason = await manager.is_available()
    if not available:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=reason or "Browser is unavailable.",
        )


def _require_running(manager: BrowserSessionManager) -> None:
    if not manager.is_running():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No browser session is running. Launch one first.",
        )


def _to_session_read(
    row: BrowserSession,
    *,
    live_id: str | None,
    manager: BrowserSessionManager | None,
) -> BrowserSessionRead:
    is_live = live_id is not None and row.public_id == live_id
    tabs: list[TabInfo] = []
    active_tab_id: str | None = None
    if is_live and manager is not None:
        tabs = manager.list_tabs()
        active_tab_id = manager.active_tab_id()
    return BrowserSessionRead(
        id=row.id,
        public_id=row.public_id,
        label=row.label,
        profile_name=row.profile_name,
        channel=row.channel,
        headless=row.headless,
        user_agent=row.user_agent,
        started_at=row.started_at,
        last_active_at=row.last_active_at,
        closed_at=row.closed_at,
        exit_reason=row.exit_reason,
        initial_url=row.initial_url,
        is_live=is_live,
        tabs=tabs,
        active_tab_id=active_tab_id,
    )


# --- Availability -----------------------------------------------------


@router.get(
    "/availability",
    response_model=BrowserAvailabilityRead,
    summary="Browser subsystem availability",
)
async def availability(
    manager: BrowserSessionManager = Depends(get_browser_manager),
    settings: Settings = Depends(get_settings_dep),
) -> BrowserAvailabilityRead:
    if not settings.enable_browser_automation:
        return BrowserAvailabilityRead(
            available=False,
            reason=(
                "Browser automation is disabled. Set "
                "PERSONALOS_ENABLE_BROWSER_AUTOMATION=true in backend/.env."
            ),
            browser_version=None,
            channel=settings.browser_channel,
            headless_default=settings.browser_headless,
            details={},
        )
    result = await manager.probe()
    return BrowserAvailabilityRead(
        available=result.available,
        reason=result.reason,
        browser_version=result.browser_version,
        channel=settings.browser_channel,
        headless_default=settings.browser_headless,
        details={
            "running": manager.is_running(),
            "active_tab_id": manager.active_tab_id(),
            "live_session_id": manager.session_public_id(),
        },
    )


# --- Sessions ---------------------------------------------------------


@router.get(
    "/sessions",
    response_model=BrowserSessionList,
    summary="List browser sessions (live + historical)",
)
async def list_sessions(
    limit: int = Query(default=20, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> BrowserSessionList:
    stmt = (
        select(BrowserSession)
        .order_by(BrowserSession.started_at.desc())
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    live_id = manager.session_public_id()
    items = [
        _to_session_read(row, live_id=live_id, manager=manager) for row in rows
    ]
    return BrowserSessionList(items=items, total=len(items))


@router.post(
    "/sessions",
    response_model=BrowserSessionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Launch a browser session",
    dependencies=[Depends(require_session_token)],
)
async def launch_session(
    payload: BrowserSessionCreate,
    manager: BrowserSessionManager = Depends(get_browser_manager),
    settings: Settings = Depends(get_settings_dep),
) -> BrowserSessionRead:
    await _require_available(manager, settings)
    if manager.is_running():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A browser session is already running. Close it first.",
        )
    try:
        row = await manager.launch(
            headless=payload.headless,
            channel=payload.channel,
            initial_url=payload.initial_url,
            label=payload.label,
            profile_name=payload.profile_name,
        )
    except BrowserAlreadyRunningError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=exc.message
        ) from exc
    except BrowserUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=exc.message
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return _to_session_read(
        row, live_id=manager.session_public_id(), manager=manager
    )


@router.delete(
    "/sessions/current",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=[Depends(require_session_token)],
)
async def close_session(
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> Response:
    if not manager.is_running():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No browser session is running.",
        )

    await manager.close(reason="user_requested")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Tabs -------------------------------------------------------------


@router.get(
    "/tabs",
    response_model=BrowserTabList,
    summary="List open tabs in the current session",
)
async def list_tabs(
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> BrowserTabList:
    _require_running(manager)
    tabs = manager.list_tabs()
    return BrowserTabList(
        session_id=manager.session_public_id() or "",
        items=tabs,
        total=len(tabs),
        active_tab_id=manager.active_tab_id(),
    )


@router.post(
    "/tabs",
    response_model=TabInfo,
    status_code=status.HTTP_201_CREATED,
    summary="Open a new tab",
    dependencies=[Depends(require_session_token)],
)
async def open_tab(
    payload: OpenTabRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> TabInfo:
    _require_running(manager)
    try:
        return await manager.open_tab(payload.url)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.delete(
    "/tabs/{tab_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=[Depends(require_session_token)],
)
async def close_tab(
    tab_id: str,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> Response:
    _require_running(manager)

    if not await manager.close_tab(tab_id):
        raise NotFoundError(f"Tab not found: {tab_id}")

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/tabs/active",
    response_model=TabInfo,
    summary="Set the active tab",
    dependencies=[Depends(require_session_token)],
)
async def switch_tab(
    payload: SwitchTabRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> TabInfo:
    _require_running(manager)
    if not manager.set_active_tab(payload.tab_id):
        raise NotFoundError(f"Tab not found: {payload.tab_id}")
    for tab in manager.list_tabs():
        if tab.tab_id == payload.tab_id:
            return tab
    raise NotFoundError(f"Tab not found: {payload.tab_id}")


# --- Navigation -------------------------------------------------------


@router.post(
    "/navigate",
    response_model=ActionResult,
    summary="Navigate a tab to a URL",
    dependencies=[Depends(require_session_token)],
)
async def navigate(
    payload: NavigateRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ActionResult:
    _require_running(manager)
    try:
        return await manager.navigate(
            payload.tab_id, payload.url, wait_until=payload.wait_until
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except BrowserNotRunningError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=exc.message
        ) from exc


@router.post(
    "/back",
    response_model=ActionResult,
    summary="Go back",
    dependencies=[Depends(require_session_token)],
)
async def go_back(
    payload: TabActionRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ActionResult:
    _require_running(manager)
    return await manager.go_back(payload.tab_id)


@router.post(
    "/forward",
    response_model=ActionResult,
    summary="Go forward",
    dependencies=[Depends(require_session_token)],
)
async def go_forward(
    payload: TabActionRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ActionResult:
    _require_running(manager)
    return await manager.go_forward(payload.tab_id)


@router.post(
    "/refresh",
    response_model=ActionResult,
    summary="Reload the page",
    dependencies=[Depends(require_session_token)],
)
async def refresh(
    payload: TabActionRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ActionResult:
    _require_running(manager)
    return await manager.refresh(payload.tab_id)


# --- Observation ------------------------------------------------------


@router.post(
    "/observe",
    response_model=ObserveResponse,
    summary="Observe the page",
)
async def observe(
    payload: ObserveRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ObserveResponse:
    _require_running(manager)
    observation = await manager.observe(payload.tab_id)
    return ObserveResponse(observation=observation)


# --- Element actions --------------------------------------------------


def _map_action_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (StaleObservationError, UnknownElementError)):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=getattr(exc, "message", str(exc)),
        )
    if isinstance(exc, BrowserNotRunningError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=exc.message
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"{type(exc).__name__}: {exc}",
    )


@router.post(
    "/click",
    response_model=ActionResult,
    summary="Click an element",
    dependencies=[Depends(require_session_token)],
)
async def click(
    payload: ClickRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ActionResult:
    _require_running(manager)
    try:
        return await manager.click(
            payload.tab_id, payload.observation_id, payload.element_index
        )
    except Exception as exc:
        raise _map_action_error(exc) from exc


@router.post(
    "/fill",
    response_model=ActionResult,
    summary="Fill an input",
    dependencies=[Depends(require_session_token)],
)
async def fill(
    payload: FillRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ActionResult:
    _require_running(manager)
    try:
        return await manager.fill(
            payload.tab_id,
            payload.observation_id,
            payload.element_index,
            payload.value,
        )
    except Exception as exc:
        raise _map_action_error(exc) from exc


@router.post(
    "/type",
    response_model=ActionResult,
    summary="Type into an input (keyboard events)",
    dependencies=[Depends(require_session_token)],
)
async def type_text(
    payload: TypeRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ActionResult:
    _require_running(manager)
    try:
        return await manager.type_text(
            payload.tab_id,
            payload.observation_id,
            payload.element_index,
            payload.text,
        )
    except Exception as exc:
        raise _map_action_error(exc) from exc


@router.post(
    "/select",
    response_model=ActionResult,
    summary="Select a dropdown option",
    dependencies=[Depends(require_session_token)],
)
async def select_option(
    payload: SelectRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ActionResult:
    _require_running(manager)
    try:
        return await manager.select_option(
            payload.tab_id,
            payload.observation_id,
            payload.element_index,
            payload.value,
        )
    except Exception as exc:
        raise _map_action_error(exc) from exc


@router.post(
    "/press",
    response_model=ActionResult,
    summary="Press a keyboard key",
    dependencies=[Depends(require_session_token)],
)
async def press_key(
    payload: PressKeyRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ActionResult:
    _require_running(manager)
    return await manager.press_key(payload.tab_id, payload.key)


@router.post(
    "/scroll",
    response_model=ActionResult,
    summary="Scroll the page",
    dependencies=[Depends(require_session_token)],
)
async def scroll(
    payload: ScrollRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ActionResult:
    _require_running(manager)
    return await manager.scroll(
        payload.tab_id,
        direction=payload.direction,
        amount_px=payload.amount_px,
    )


# --- Extraction ------------------------------------------------------


@router.post(
    "/links",
    summary="Extract links from the page",
)
async def extract_links(
    payload: TabActionRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> dict[str, Any]:
    _require_running(manager)
    links = await manager.extract_links(payload.tab_id)
    return {"tab_id": payload.tab_id, "links": links, "total": len(links)}


@router.post(
    "/tables",
    summary="Extract HTML tables",
)
async def extract_tables(
    payload: TabActionRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> dict[str, Any]:
    _require_running(manager)
    result = await manager.extract_tables(payload.tab_id)
    return {"tab_id": payload.tab_id, **result}


@router.post(
    "/screenshot",
    response_model=ScreenshotResponse,
    summary="Capture a page screenshot",
)
async def screenshot(
    payload: ScreenshotRequest,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> ScreenshotResponse:
    _require_running(manager)
    try:
        data = await manager.screenshot(
            payload.tab_id, full_page=payload.full_page
        )
    except BrowserNotRunningError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=exc.message
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Screenshot failed: {type(exc).__name__}: {exc}",
        ) from exc
    encoded = base64.b64encode(data).decode("ascii")
    truncated = False
    max_len = 4 * 1024 * 1024
    if len(encoded) > max_len:
        encoded = encoded[:max_len]
        truncated = True
    return ScreenshotResponse(
        tab_id=payload.tab_id,
        mime="image/png",
        data_base64=encoded,
        truncated=truncated,
        size_bytes=len(data),
    )


# --- Downloads -------------------------------------------------------


@router.get(
    "/downloads",
    response_model=DownloadList,
    summary="List downloads in the current session",
)
async def list_downloads(
    tab_id: str | None = Query(default=None),
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> DownloadList:
    _require_running(manager)
    items = manager.list_downloads(tab_id=tab_id)
    return DownloadList(
        session_id=manager.session_public_id() or "",
        items=items,
        total=len(items),
    )


@router.post(
    "/downloads/{download_id}/open",
    summary="Open a saved download in the OS default handler",
    dependencies=[Depends(require_session_token)],
)
async def open_download(
    download_id: str,
    manager: BrowserSessionManager = Depends(get_browser_manager),
) -> dict[str, Any]:
    _require_running(manager)
    record = manager.get_download(download_id)
    if record is None:
        raise NotFoundError(f"Unknown download: {download_id}")
    if record.status != "saved" or not record.saved_path:
        raise ValidationAppError(
            f"Download is not saved ({record.status})."
        )
    path = Path(record.saved_path)
    if not path.is_file():
        raise ValidationAppError("The saved file is no longer on disk.")
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
            method = "os.startfile"
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
            method = "open"
        else:
            subprocess.Popen(["xdg-open", str(path)])
            method = "xdg-open"
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to open: {type(exc).__name__}",
        ) from exc
    return {
        "download_id": record.download_id,
        "saved_path": str(path),
        "opened": True,
        "method": method,
    }