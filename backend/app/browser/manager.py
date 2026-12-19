"""Browser session manager.

Owns the Playwright lifecycle, the persistent context, the tab registry,
the observation registry, and the download manager. Provides high-level
methods that combine Playwright operations with **re-observation** and
**registry invalidation**, so callers (tools, API, agent) get consistent
state after every action.

Key invariants:

- **Single context per process.** Phase 5 supports one persistent
  browser context. ``launch`` refuses to run twice.
- **Audit rows are not session state.** ``BrowserSession`` rows in the
  database are append-only audit records. Live state (tabs, active tab,
  current observations) is entirely in-memory.
- **Orphan reconciliation on startup.** Any ``BrowserSession`` row with
  ``closed_at IS NULL`` at ``start()`` is transitioned to closed with
  ``exit_reason="application_restart"``. This is how the UI knows a
  previous session cannot be resumed.
- **Fail-fast on missing browser binary.** ``probe()`` attempts a
  headless launch once; failure is cached and returned with a
  remediation hint. ``launch()`` calls ``probe()`` first and refuses to
  proceed if the browser is missing.
- **Every state-changing action invalidates the observation registry**
  and produces a fresh observation on success. Stale element references
  therefore cannot be used after a navigation, a click that triggered a
  DOM change, or a re-observe.
- **URL schemes are validated here.** ``http`` and ``https`` are the
  only accepted schemes for ``navigate``.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from .urls import validate_url as _validate_url

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..database.models import BrowserSession
from . import operations as ops
from .downloads import DownloadManager
from .observer import build_locator, observe_page
from .registry import (
    ObservationRegistry,
    StaleObservationError,
    UnknownElementError,
)
from .types import (
    ActionResult,
    DownloadRecord,
    PageObservation,
    TabInfo,
    TabState,
)


logger = logging.getLogger(__name__)


try:  # pragma: no cover - import-time feature probe
    from playwright.async_api import (
        BrowserContext,
        Download,
        Error as PlaywrightError,
        Page,
        Playwright,
        TimeoutError as PlaywrightTimeoutError,
        async_playwright,
    )
    _PLAYWRIGHT_AVAILABLE = True
except ImportError:  # pragma: no cover - graceful degradation
    BrowserContext = object  # type: ignore[assignment]
    Download = object  # type: ignore[assignment]
    Page = object  # type: ignore[assignment]
    Playwright = object  # type: ignore[assignment]
    PlaywrightError = Exception  # type: ignore[assignment]
    PlaywrightTimeoutError = Exception  # type: ignore[assignment]
    async_playwright = None  # type: ignore[assignment]
    _PLAYWRIGHT_AVAILABLE = False


class BrowserUnavailableError(Exception):
    code = "browser_unavailable"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class BrowserNotRunningError(Exception):
    code = "browser_not_running"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class BrowserAlreadyRunningError(Exception):
    code = "browser_already_running"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class _ProbeResult:
    available: bool
    reason: str | None
    browser_version: str | None


class BrowserSessionManager:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.registry = ObservationRegistry()
        self.downloads = DownloadManager(settings=settings)

        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._pages: dict[str, Page] = {}
        self._tabs: dict[str, TabInfo] = {}
        self._active_tab_id: str | None = None
        self._next_tab_index = 0

        self._session_row_id: int | None = None
        self._session_public_id: str | None = None
        self._last_activity_bump: datetime | None = None

        self._probe: _ProbeResult | None = None
        self._lock = asyncio.Lock()
        self._ensure_lock = asyncio.Lock()
        self._context_closed = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Called once at application startup.

        Does **not** launch the browser; only reconciles orphan session
        rows. The browser is launched lazily via :meth:`launch`.
        """
        try:
            count = await self._reconcile_orphans()
            if count:
                logger.info(
                    "browser.orphans_reconciled",
                    extra={"count": count},
                )
        except Exception:
            logger.exception("browser.reconcile_failed")

    async def stop(self) -> None:
        """Called once at application shutdown."""
        try:
            await self.close(reason="application_shutdown")
        except Exception:
            logger.exception("browser.close_failed_on_shutdown")

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    async def probe(self) -> _ProbeResult:
        """One-time lightweight launch to verify Playwright + binary."""
        if self._probe is not None and self._probe.available:
            return self._probe

        if not _PLAYWRIGHT_AVAILABLE:
            self._probe = _ProbeResult(
                available=False,
                reason=(
                    "Playwright is not installed. Run "
                    "`pip install -r backend/requirements.txt`."
                ),
                browser_version=None,
            )
            return self._probe

        try:
            async with async_playwright() as playwright:  # type: ignore[misc]
                browser = await playwright.chromium.launch(
                    headless=True,
                    channel=self.settings.browser_channel or None,
                )
                try:
                    version = browser.version
                finally:
                    await browser.close()
            self._probe = _ProbeResult(
                available=True, reason=None, browser_version=version
            )
        except PlaywrightError as exc:
            message = str(exc)
            if (
                "Executable doesn't exist" in message
                or "playwright install" in message
                or "Host system is missing dependencies" in message
            ):
                reason = (
                    "Browser binary is not installed. Run "
                    "`python -m playwright install chromium`."
                )
            elif "channel" in message.lower() or "chrome" in message.lower() or "msedge" in message.lower():
                reason = (
                    f"Requested browser channel '{self.settings.browser_channel}' "
                    f"is not installed. Either install it or leave "
                    f"PERSONALOS_BROWSER_CHANNEL empty to use bundled Chromium."
                )
            else:
                reason = f"Playwright launch failed: {message[:300]}"
            self._probe = _ProbeResult(
                available=False, reason=reason, browser_version=None
            )
        except Exception as exc:
            self._probe = _ProbeResult(
                available=False,
                reason=f"Unexpected error probing browser: {type(exc).__name__}: {exc}",
                browser_version=None,
            )
        return self._probe

    async def is_available(self) -> tuple[bool, str | None]:
        result = await self.probe()
        return result.available, result.reason

    def browser_version(self) -> str | None:
        return self._probe.browser_version if self._probe is not None else None

    # ------------------------------------------------------------------
    # Launch / close
    # ------------------------------------------------------------------

    async def launch(
        self,
        *,
        headless: bool | None = None,
        channel: str | None = None,
        initial_url: str | None = None,
        label: str | None = None,
        profile_name: str = "default",
    ) -> BrowserSession:
        if initial_url is not None:
            _validate_url(initial_url)
        async with self._lock:
            if self._context is not None and not self.is_running():
                await self._close_locked(reason="browser_disconnected")
            if self._context is not None:
                raise BrowserAlreadyRunningError(
                    "A browser session is already running. Close it first."
                )

            probe = await self.probe()
            if not probe.available:
                raise BrowserUnavailableError(probe.reason or "Browser unavailable.")

            if initial_url is not None:
                _validate_url(initial_url)

            effective_channel = channel or self.settings.browser_channel or None
            effective_headless = (
                headless if headless is not None else self.settings.browser_headless
            )

            profile_dir = self.settings.browser_profiles_dir / profile_name
            try:
                profile_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise BrowserUnavailableError(
                    f"Cannot create profile directory: {exc}"
                ) from exc

            try:
                self._playwright = await async_playwright().start()  # type: ignore[misc]
                self._context = await self._playwright.chromium.launch_persistent_context(
                    user_data_dir=str(profile_dir),
                    headless=effective_headless,
                    channel=effective_channel,
                    accept_downloads=True,
                    args=[],
                )
            except PlaywrightError as exc:
                await self._safe_stop_playwright()
                raise BrowserUnavailableError(
                    f"Failed to launch browser: {str(exc)[:300]}"
                ) from exc

            # Attach context-level handlers.
            self._context_closed = False
            current_context = self._context
            self._context.on("close", lambda *_: self._mark_context_closed(current_context))
            self._context.on("page", self._on_new_page)

            # Register existing pages (usually one about:blank).
            for page in list(self._context.pages):
                self._register_page(page)

            # Create audit row.
            user_agent = None
            try:
                user_agent = await self._context.pages[0].evaluate("navigator.userAgent") if self._context.pages else None
            except Exception:
                user_agent = None

            self._session_public_id = uuid.uuid4().hex
            row = BrowserSession(
                public_id=self._session_public_id,
                label=label,
                profile_name=profile_name,
                channel=effective_channel,
                headless=effective_headless,
                user_agent=user_agent,
                started_at=datetime.now(timezone.utc),
                last_active_at=datetime.now(timezone.utc),
                closed_at=None,
                exit_reason=None,
                initial_url=initial_url,
            )
            try:
                async with self.session_factory() as session:
                    session.add(row)
                    await session.commit()
                    await session.refresh(row)
                self._session_row_id = row.id
            except Exception:
                await self._close_locked(reason="launch_audit_failed")
                raise

            logger.info(
                "browser.launched",
                extra={
                    "public_id": self._session_public_id,
                    "channel": effective_channel,
                    "headless": effective_headless,
                    "profile": profile_name,
                },
            )

            if initial_url is not None:
                tab_id = self._active_tab_id
                if tab_id is not None:
                    try:
                        await self.navigate(tab_id, initial_url)
                    except Exception:
                        logger.exception("browser.initial_navigate_failed")

            return row

    async def close(self, *, reason: str = "user_requested") -> None:
        async with self._lock:
            await self._close_locked(reason=reason)

    async def _close_locked(self, *, reason: str) -> None:
        if self._context is None and self._playwright is None:
            return

        public_id = self._session_public_id
        row_id = self._session_row_id

        context = self._context
        self._context = None
        if context is not None:
            try:
                await context.close()
            except Exception:
                logger.exception("browser.context_close_failed")

        await self._safe_stop_playwright()

        self._pages.clear()
        self._tabs.clear()
        self._active_tab_id = None
        self.registry = ObservationRegistry()
        self.downloads.clear()
        self._session_public_id = None
        self._session_row_id = None
        self._last_activity_bump = None

        if row_id is not None:
            try:
                async with self.session_factory() as session:
                    row = await session.get(BrowserSession, row_id)
                    if row is not None:
                        row.closed_at = datetime.now(timezone.utc)
                        row.exit_reason = reason
                        await session.commit()
            except Exception:
                logger.exception("browser.audit_close_failed")

        logger.info(
            "browser.closed",
            extra={"public_id": public_id, "reason": reason},
        )

    def _mark_context_closed(self, context) -> None:
        if context is self._context:
            self._context_closed = True
            for page in list(self._pages.values()):
                self._unregister_page(page)

    def is_running(self) -> bool:
        if self._context is None or self._context_closed:
            return False
        try:
            browser = self._context.browser
            return browser is None or bool(browser.is_connected())
        except Exception:
            return False

    async def ensure_running(self) -> None:
        """Only explicit new navigation may restart a closed browser."""
        async with self._ensure_lock:
            if not self.is_running():
                try:
                    await self.launch()
                except BrowserAlreadyRunningError:
                    if not self.is_running():
                        raise

    def session_public_id(self) -> str | None:
        return self._session_public_id if self.is_running() else None

    def active_tab_id(self) -> str | None:
        self.list_tabs()
        return self._active_tab_id if self.is_running() else None

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------

    def list_tabs(self) -> list[TabInfo]:
        if not self.is_running():
            return []
        for tid, page in list(self._pages.items()):
            if page.is_closed():
                self._unregister_page(page)
            else:
                url = _safe_url(page)
                if self._tabs[tid].url != url:
                    self._tabs[tid].title = ""
                    self._tabs[tid].last_observation_id = None
                    self.registry.invalidate_tab(tid)
                self._tabs[tid].url = url
        return list(self._tabs.values())

    async def refresh_tabs(self) -> list[TabInfo]:
        tabs = self.list_tabs()
        async def refresh(info):
            try:
                info.title = (await asyncio.wait_for(self.get_page(info.tab_id).title(), 2.0))[:500]
            except Exception:
                pass
        await asyncio.gather(*(refresh(tab) for tab in tabs))
        return self.list_tabs()

    async def sync_active_tab(self) -> str | None:
        """Prefer the uniquely focused tab in the dedicated browser.

        When the browser is backgrounded, keep the last managed active tab;
        never claim to read another application's browser window.
        """
        tabs = self.list_tabs()
        async def focused(info):
            try:
                return info.tab_id if await asyncio.wait_for(
                    self.get_page(info.tab_id).evaluate(
                        "document.visibilityState === 'visible' && document.hasFocus()"
                    ), 1.0
                ) else None
            except Exception:
                return None
        matches = [tid for tid in await asyncio.gather(*(focused(t) for t in tabs)) if tid]
        if len(matches) == 1:
            self.set_active_tab(matches[0])
        return self.active_tab_id()

    def get_page(self, tab_id: str) -> Page:
        if not self.is_running():
            raise BrowserNotRunningError("Browser closed. Open a URL to start a new session.")
        self.list_tabs()
        page = self._pages.get(tab_id)
        if page is None:
            raise BrowserNotRunningError(f"Tab {tab_id} is closed or unknown.")
        return page

    async def open_tab(self, url: str | None = None) -> TabInfo:
        if not self.is_running():
            raise BrowserNotRunningError("Browser is not running.")
        if url is not None:
            _validate_url(url)
        page = await self._context.new_page()
        tab_id = self._register_page(page)
        # ``_on_new_page`` may have already registered the page if the
        # context event fired first; ``_register_page`` is idempotent and
        # returns the existing tab_id if the page is already tracked.
        if url is not None:
            result = await self.navigate(tab_id, url)
            if not result.ok:
                raise BrowserUnavailableError(result.message)
        return self._tabs[tab_id]

    async def close_tab(self, tab_id: str) -> bool:
        page = self._pages.get(tab_id)
        if page is None:
            return False
        try:
            await page.close()
        except Exception:
            logger.exception("browser.close_tab_failed")
        self._unregister_page(page)
        return True

    def set_active_tab(self, tab_id: str) -> bool:
        self.list_tabs()
        if not self.is_running() or tab_id not in self._tabs:
            return False
        for tid, info in self._tabs.items():
            info.is_active = tid == tab_id
        self._active_tab_id = tab_id
        return True

    # ------------------------------------------------------------------
    # Observation
    # ------------------------------------------------------------------

    async def observe(self, tab_id: str, *, text_limit: int | None = None) -> PageObservation:
        page = self.get_page(tab_id)
        try:
            observation = await observe_page(page, tab_id=tab_id, settings=self.settings, text_limit=text_limit)
        except Exception:
            self.registry.invalidate_tab(tab_id)
            raise
        self.registry.record(tab_id, observation.observation_id, observation.elements)
        info = self._tabs.get(tab_id)
        if info is not None:
            info.url = observation.url
            info.title = observation.title
            info.last_observation_id = observation.observation_id
            info.state = TabState.READY
        await self._bump_activity()
        return observation

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    async def navigate(
        self,
        tab_id: str,
        url: str,
        *,
        wait_until: str | None = None,
    ) -> ActionResult:
        _validate_url(url)
        page = self.get_page(tab_id)
        self.registry.invalidate_tab(tab_id)
        self._tabs[tab_id].state = TabState.NAVIGATING
        try:
            await ops.navigate(
                page,
                url,
                timeout_ms=_nav_timeout(self.settings),
                wait_until=wait_until or "domcontentloaded",
            )
        except PlaywrightTimeoutError as exc:
            if tab_id in self._tabs:
                self._tabs[tab_id].state = TabState.ERROR
            return _fail("navigate", "timeout", "The page did not load in time. Check the address and connection.", tab_id)
        except PlaywrightError as exc:
            if tab_id in self._tabs:
                self._tabs[tab_id].state = TabState.ERROR
            if not self.is_running() or page.is_closed() or "has been closed" in str(exc).lower():
                self._unregister_page(page)
                return _fail("navigate", "browser_closed", "The browser or tab closed during navigation. Submit a new Open URL task to reconnect.", tab_id)
            return _fail("navigate", "navigation_error", str(exc)[:500], tab_id)

        return await self._observe_after_action(
            tab_id, "navigate", f"Navigated to {url}"
        )

    async def go_back(self, tab_id: str) -> ActionResult:
        page = self.get_page(tab_id)
        try:
            await ops.go_back(page, timeout_ms=_nav_timeout(self.settings))
        except PlaywrightError as exc:
            return _fail("back", "navigation_error", str(exc), tab_id)
        return await self._observe_after_action(tab_id, "back", "Went back")

    async def go_forward(self, tab_id: str) -> ActionResult:
        page = self.get_page(tab_id)
        try:
            await ops.go_forward(page, timeout_ms=_nav_timeout(self.settings))
        except PlaywrightError as exc:
            return _fail("forward", "navigation_error", str(exc), tab_id)
        return await self._observe_after_action(tab_id, "forward", "Went forward")

    async def refresh(self, tab_id: str) -> ActionResult:
        page = self.get_page(tab_id)
        try:
            await ops.refresh(page, timeout_ms=_nav_timeout(self.settings))
        except PlaywrightError as exc:
            return _fail("refresh", "navigation_error", str(exc), tab_id)
        return await self._observe_after_action(tab_id, "refresh", "Refreshed")

    async def click(
        self,
        tab_id: str,
        observation_id: str,
        element_index: int,
    ) -> ActionResult:
        try:
            descriptor = self.registry.resolve(tab_id, observation_id, element_index)
        except StaleObservationError as exc:
            return _fail("click", exc.code, exc.message, tab_id)
        except UnknownElementError as exc:
            return _fail("click", exc.code, exc.message, tab_id)

        page = self.get_page(tab_id)
        locator = build_locator(page, descriptor)
        try:
            await ops.click_element(
                page, locator, timeout_ms=_action_timeout(self.settings)
            )
        except PlaywrightTimeoutError as exc:
            return _fail("click", "timeout", str(exc), tab_id)
        except PlaywrightError as exc:
            return _fail("click", "click_failed", str(exc), tab_id)

        return await self._observe_after_action(tab_id, "click", "Clicked element")

    async def fill(
        self,
        tab_id: str,
        observation_id: str,
        element_index: int,
        value: str,
    ) -> ActionResult:
        try:
            descriptor = self.registry.resolve(tab_id, observation_id, element_index)
        except (StaleObservationError, UnknownElementError) as exc:
            return _fail("fill", exc.code, exc.message, tab_id)

        page = self.get_page(tab_id)
        locator = build_locator(page, descriptor)
        try:
            await ops.fill_element(
                page, locator, value, timeout_ms=_action_timeout(self.settings)
            )
        except PlaywrightTimeoutError as exc:
            return _fail("fill", "timeout", str(exc), tab_id)
        except PlaywrightError as exc:
            return _fail("fill", "fill_failed", str(exc), tab_id)

        return await self._observe_after_action(tab_id, "fill", "Filled element")

    async def type_text(
        self,
        tab_id: str,
        observation_id: str,
        element_index: int,
        text: str,
    ) -> ActionResult:
        try:
            descriptor = self.registry.resolve(tab_id, observation_id, element_index)
        except (StaleObservationError, UnknownElementError) as exc:
            return _fail("type", exc.code, exc.message, tab_id)

        page = self.get_page(tab_id)
        locator = build_locator(page, descriptor)
        try:
            await ops.type_element(
                page, locator, text, timeout_ms=_action_timeout(self.settings)
            )
        except PlaywrightTimeoutError as exc:
            return _fail("type", "timeout", str(exc), tab_id)
        except PlaywrightError as exc:
            return _fail("type", "type_failed", str(exc), tab_id)

        return await self._observe_after_action(tab_id, "type", "Typed text")

    async def select_option(
        self,
        tab_id: str,
        observation_id: str,
        element_index: int,
        value: str,
    ) -> ActionResult:
        try:
            descriptor = self.registry.resolve(tab_id, observation_id, element_index)
        except (StaleObservationError, UnknownElementError) as exc:
            return _fail("select", exc.code, exc.message, tab_id)

        page = self.get_page(tab_id)
        locator = build_locator(page, descriptor)
        try:
            await ops.select_option(
                page, locator, value, timeout_ms=_action_timeout(self.settings)
            )
        except PlaywrightTimeoutError as exc:
            return _fail("select", "timeout", str(exc), tab_id)
        except PlaywrightError as exc:
            return _fail("select", "select_failed", str(exc), tab_id)

        return await self._observe_after_action(tab_id, "select", "Selected option")

    async def press_key(self, tab_id: str, key: str) -> ActionResult:
        page = self.get_page(tab_id)
        try:
            await ops.press_key(page, key)
        except PlaywrightError as exc:
            return _fail("press_key", "press_failed", str(exc), tab_id)
        return await self._observe_after_action(
            tab_id, "press_key", f"Pressed {key}"
        )

    async def scroll(
        self,
        tab_id: str,
        *,
        direction: str,
        amount_px: int,
    ) -> ActionResult:
        if direction not in ("up", "down"):
            return _fail("scroll", "invalid_direction", f"Unknown direction '{direction}'", tab_id)
        page = self.get_page(tab_id)
        try:
            await ops.scroll_by(page, direction=direction, amount_px=amount_px)
        except PlaywrightError as exc:
            return _fail("scroll", "scroll_failed", str(exc), tab_id)
        return await self._observe_after_action(
            tab_id, "scroll", f"Scrolled {direction} by {amount_px}px"
        )

    # ------------------------------------------------------------------
    # Read-only operations (no state change → no re-observation)
    # ------------------------------------------------------------------

    async def read_visible_text(self, tab_id: str) -> str:
        observation = await self.observe(tab_id)
        return observation.visible_text

    async def extract_links(self, tab_id: str) -> list[dict[str, Any]]:
        observation = await self.observe(tab_id)
        links: list[dict[str, Any]] = []
        for element in observation.elements:
            if element.role.value == "link" and element.href:
                links.append(
                    {
                        "text": element.name,
                        "href": element.href,
                        "index": element.index,
                    }
                )
        return links

    async def extract_tables(self, tab_id: str) -> dict[str, Any]:
        page = self.get_page(tab_id)
        result = await ops.extract_tables(page)
        await self._bump_activity()
        return result

    async def screenshot(self, tab_id: str, *, full_page: bool = False) -> bytes:
        page = self.get_page(tab_id)
        data = await ops.screenshot_bytes(page, full_page=full_page)
        await self._bump_activity()
        return data

    # ------------------------------------------------------------------
    # Downloads
    # ------------------------------------------------------------------

    def list_downloads(self, tab_id: str | None = None) -> list[DownloadRecord]:
        return self.downloads.list_records(tab_id=tab_id)

    def get_download(self, download_id: str) -> DownloadRecord | None:
        return self.downloads.get(download_id)

    # ------------------------------------------------------------------
    # Handler wiring
    # ------------------------------------------------------------------

    def _on_new_page(self, page: Page) -> None:
        try:
            self._register_page(page)
        except Exception:
            logger.exception("browser.new_page_handler_failed")

    def _on_download(self, download: Download) -> None:
        # Playwright calls this synchronously; hand off to an async task.
        try:
            asyncio.create_task(self._handle_download(download))
        except Exception:
            logger.exception("browser.download_handler_failed")

    async def _handle_download(self, download: Download) -> None:
        tab_id: str | None = None
        try:
            page = getattr(download, "page", None)
        except Exception:
            page = None
        if page is not None:
            for tid, p in self._pages.items():
                if p is page:
                    tab_id = tid
                    break
        try:
            await self.downloads.handle(
                download,
                session_id=self._session_public_id or "",
                tab_id=tab_id,
            )
        except Exception:
            logger.exception("browser.download_handle_failed")

    async def _on_dialog(self, dialog) -> None:
        try:
            logger.info(
                "browser.dialog_dismissed",
                extra={
                    "type": getattr(dialog, "type", "unknown"),
                    "message": str(getattr(dialog, "message", ""))[:200],
                },
            )
            await dialog.dismiss()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _register_page(self, page: Page) -> str:
        for tid, existing in self._pages.items():
            if existing is page:
                return tid
        tab_id = f"tab_{self._next_tab_index}"
        self._next_tab_index += 1
        self._pages[tab_id] = page
        self._tabs[tab_id] = TabInfo(
            tab_id=tab_id,
            url=_safe_url(page),
            title="",
            state=TabState.READY,
            is_active=True,
            created_at=datetime.now(timezone.utc),
        )
        for tid, info in self._tabs.items():
            info.is_active = tid == tab_id
        self._active_tab_id = tab_id
        try:
            page.on("dialog", self._on_dialog)
            page.on("download", self._on_download)
            page.on("close", lambda *_: self._unregister_page(page))
        except Exception:
            logger.exception("browser.attach_dialog_handler_failed")
        return tab_id

    def _unregister_page(self, page: Page) -> None:
        tab_id: str | None = None
        for tid, existing in self._pages.items():
            if existing is page:
                tab_id = tid
                break
        if tab_id is None:
            return
        self._pages.pop(tab_id, None)
        self._tabs.pop(tab_id, None)
        self.registry.forget_tab(tab_id)
        if self._active_tab_id == tab_id:
            self._active_tab_id = next(iter(self._tabs.keys()), None)
            if self._active_tab_id is not None:
                self._tabs[self._active_tab_id].is_active = True

    async def _observe_after_action(
        self, tab_id: str, action: str, message: str
    ) -> ActionResult:
        # A state-changing action always invalidates the current
        # observation and produces a fresh one.
        self.registry.invalidate_tab(tab_id)
        try:
            observation = await self.observe(tab_id)
        except Exception as exc:
            return ActionResult(
                ok=True,
                action=action,
                message=(
                    f"{message}. The action succeeded, but re-observation "
                    f"failed ({type(exc).__name__}). Re-observe before the "
                    f"next action."
                ),
                tab_id=tab_id,
                observation=None,
                error_code=None,
            )
        return ActionResult(
            ok=True,
            action=action,
            message=message,
            tab_id=tab_id,
            observation=observation,
        )

    async def _safe_stop_playwright(self) -> None:
        playwright = self._playwright
        self._playwright = None
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception:
                logger.exception("browser.playwright_stop_failed")

    async def _bump_activity(self) -> None:
        if self._session_row_id is None:
            return
        now = datetime.now(timezone.utc)
        if self._last_activity_bump is not None:
            delta = (now - self._last_activity_bump).total_seconds()
            if delta < 5:
                return
        try:
            async with self.session_factory() as session:
                row = await session.get(BrowserSession, self._session_row_id)
                if row is not None:
                    row.last_active_at = now
                    await session.commit()
            self._last_activity_bump = now
        except Exception:
            logger.exception("browser.activity_bump_failed")

    async def _reconcile_orphans(self) -> int:
        try:
            async with self.session_factory() as session:
                stmt = select(BrowserSession).where(BrowserSession.closed_at.is_(None))
                rows = list((await session.execute(stmt)).scalars().all())
                if not rows:
                    return 0
                now = datetime.now(timezone.utc)
                for row in rows:
                    row.closed_at = now
                    row.exit_reason = "application_restart"
                await session.commit()
                return len(rows)
        except Exception:
            logger.exception("browser.reconcile_failed")
            return 0


# --- Helpers ----------------------------------------------------------


def _nav_timeout(settings: Settings) -> int:
    return int(settings.browser_navigation_timeout_seconds * 1000)


def _action_timeout(settings: Settings) -> int:
    return int(settings.browser_action_timeout_seconds * 1000)


def _safe_url(page: Page) -> str:
    try:
        return page.url or ""
    except Exception:
        return ""


def _fail(action: str, code: str, message: str, tab_id: str | None) -> ActionResult:
    return ActionResult(
        ok=False,
        action=action,
        tab_id=tab_id,
        message=message[:1000],
        error_code=code,
        observation=None,
    )