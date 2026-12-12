"""High-level Playwright helpers.

Every function takes a live ``Page`` and performs exactly one
user-visible action. They are **pure Playwright calls** — no policy, no
re-observation, no database. Those concerns live in
:mod:`app.browser.manager`.

The single fixed-JavaScript constant in this module,
:data:`EXTRACT_TABLES_JS`, is executed via ``page.evaluate(fn)`` with no
interpolated input. It is the second and final JS constant in the
codebase (the first is ``OBSERVE_JS`` in :mod:`app.browser.observer`).
Together they satisfy the invariant: **no arbitrary JS execution**.
"""

from __future__ import annotations

import logging
from typing import Any

from playwright.async_api import Page


logger = logging.getLogger(__name__)


# Fixed JS: bounded table extraction. No interpolation.
EXTRACT_TABLES_JS = """
() => {
  const MAX_TABLES = 20;
  const MAX_ROWS = 200;
  const MAX_CELLS = 30;
  const MAX_CELL_LEN = 500;

  const tables = [];
  const nodes = document.querySelectorAll("table");
  for (let i = 0; i < nodes.length && tables.length < MAX_TABLES; i++) {
    const t = nodes[i];
    const rows = [];
    let headers = null;
    const trs = t.querySelectorAll("tr");
    for (let r = 0; r < trs.length && rows.length < MAX_ROWS; r++) {
      const cells = [];
      const tds = trs[r].querySelectorAll("td,th");
      for (let c = 0; c < tds.length && c < MAX_CELLS; c++) {
        cells.push((tds[c].innerText || "").trim().slice(0, MAX_CELL_LEN));
      }
      if (cells.length === 0) continue;
      if (headers === null && trs[r].querySelector("th")) {
        headers = cells;
      } else {
        rows.push(cells);
      }
    }
    tables.push({
      index: i,
      headers: headers,
      rows: rows,
      row_count: rows.length,
    });
  }
  return {
    tables: tables,
    total: nodes.length,
    truncated: nodes.length > MAX_TABLES,
  };
}
"""


# --- Navigation --------------------------------------------------------


async def navigate(
    page: Page,
    url: str,
    *,
    timeout_ms: int,
    wait_until: str = "domcontentloaded",
) -> None:
    await page.goto(url, timeout=timeout_ms, wait_until=wait_until)  # type: ignore[arg-type]


async def go_back(page: Page, *, timeout_ms: int) -> None:
    # Playwright returns ``None`` if there is no history entry.
    await page.go_back(timeout=timeout_ms, wait_until="domcontentloaded")


async def go_forward(page: Page, *, timeout_ms: int) -> None:
    await page.go_forward(timeout=timeout_ms, wait_until="domcontentloaded")


async def refresh(page: Page, *, timeout_ms: int) -> None:
    await page.reload(timeout=timeout_ms, wait_until="domcontentloaded")


# --- Element actions --------------------------------------------------


async def click_element(
    page: Page,
    locator,  # Playwright Locator; typed loosely to keep this file framework-thin
    *,
    timeout_ms: int,
) -> None:
    await locator.click(timeout=timeout_ms)


async def fill_element(
    page: Page,
    locator,
    value: str,
    *,
    timeout_ms: int,
) -> None:
    # ``fill`` clears the field then types the value, but does so via the
    # DOM, bypassing keyboard events. Some React/SPA inputs need keyboard
    # events to update state; the caller can use ``type_element`` instead.
    await locator.fill(value, timeout=timeout_ms)


async def type_element(
    page: Page,
    locator,
    text: str,
    *,
    timeout_ms: int,
) -> None:
    # Gradual typing with keyboard events — mimics real user input.
    await locator.click(timeout=timeout_ms)
    await locator.press("Control+A")
    await locator.press("Delete")
    await locator.type(text, delay=20, timeout=timeout_ms)


async def select_option(
    page: Page,
    locator,
    value: str,
    *,
    timeout_ms: int,
) -> None:
    try:
        await locator.select_option(value=value, timeout=timeout_ms)
    except Exception:
        # Some ``<select>`` elements are populated dynamically and match
        # by label rather than value; try the label as a fallback.
        await locator.select_option(label=value, timeout=timeout_ms)


async def press_key(page: Page, key: str) -> None:
    # ``key`` is a Playwright key name (e.g. "Enter", "Tab", "Escape").
    await page.keyboard.press(key)


async def scroll_by(
    page: Page,
    *,
    direction: str,
    amount_px: int,
) -> None:
    dy = amount_px if direction == "down" else -amount_px
    # ``mouse.wheel`` is a Playwright API, not JS. The scroll happens at
    # the current pointer position, which defaults to (0, 0) — for the
    # common case of "scroll the page", this is the visible viewport.
    await page.mouse.wheel(0, dy)


# --- Extraction -------------------------------------------------------


async def screenshot_bytes(page: Page, *, full_page: bool = False) -> bytes:
    data = await page.screenshot(full_page=full_page, type="png")
    return data


async def extract_tables(page: Page) -> dict[str, Any]:
    try:
        result = await page.evaluate(EXTRACT_TABLES_JS)
    except Exception as exc:
        logger.info("browser.extract_tables_failed", extra={"error": type(exc).__name__})
        return {"tables": [], "total": 0, "truncated": False}
    if not isinstance(result, dict):
        return {"tables": [], "total": 0, "truncated": False}
    return result