"""Page observation and locator construction.

The observer is the **only** place where the application executes
JavaScript inside the browser. ``OBSERVE_JS`` is a module-level
constant: no user-supplied or model-supplied text is interpolated into
it. Arguments are passed as a plain JSON object via Playwright's
``evaluate(fn, arg)`` mechanism.

The locator builder converts an :class:`ElementDescriptor` into a live
Playwright ``Locator``. Because it is recomputed on every action, a
locator reflects the *current* DOM, not a stale handle.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from playwright.async_api import Page

from ..config import Settings
from .types import ElementDescriptor, ElementInfo, ElementRole, PageObservation


logger = logging.getLogger(__name__)


# --- Fixed observation JS ---------------------------------------------

OBSERVE_JS = """
(arg) => {
  const MAX_ELEMENTS = (arg && arg.max_elements) || 400;
  const MAX_TEXT = (arg && arg.max_text) || 5000;
  const MAX_LABEL = 200;

  const out = {
    url: "",
    title: "",
    visible_text: "",
    elements: [],
    errors: [],
    truncated_elements: false,
    truncated_text: false
  };

  try { out.url = window.location.href || ""; } catch (e) { out.errors.push("url:" + e); }
  try { out.title = document.title || ""; } catch (e) { out.errors.push("title:" + e); }

  try {
    const b = document.body;
    if (b) {
      const t = b.innerText || "";
      if (t.length > MAX_TEXT) {
        out.visible_text = t.slice(0, MAX_TEXT);
        out.truncated_text = true;
      } else {
        out.visible_text = t;
      }
    }
  } catch (e) { out.errors.push("text:" + e); }

  const seen = new Set();

  function isVisible(el) {
    if (!el || !el.getBoundingClientRect) return false;
    try {
      const s = window.getComputedStyle(el);
      if (!s) return false;
      if (s.visibility === "hidden") return false;
      if (s.display === "none") return false;
      if (s.opacity === "0") return false;
      const r = el.getBoundingClientRect();
      return r.width >= 1 && r.height >= 1;
    } catch (e) {
      return false;
    }
  }

  function textOf(el) {
    if (!el) return "";
    try {
      const v = el.value;
      if (typeof v === "string" && v.length > 0) return v;
      const i = el.innerText;
      if (typeof i === "string" && i.length > 0) return i;
      const a = el.getAttribute && el.getAttribute("aria-label");
      if (a) return a;
      const p = el.getAttribute && el.getAttribute("placeholder");
      if (p) return p;
      const t = el.textContent;
      return typeof t === "string" ? t : "";
    } catch (e) {
      return "";
    }
  }

  function collect(selector, roleHint) {
    if (out.elements.length >= MAX_ELEMENTS) {
      out.truncated_elements = true;
      return;
    }
    let nodes;
    try { nodes = document.querySelectorAll(selector); }
    catch (e) { return; }
    for (let i = 0; i < nodes.length; i++) {
      if (out.elements.length >= MAX_ELEMENTS) {
        out.truncated_elements = true;
        return;
      }
      const el = nodes[i];
      if (seen.has(el)) continue;
      seen.add(el);
      if (!isVisible(el)) continue;
      try {
        const r = el.getBoundingClientRect();
        const tag = (el.tagName || "").toLowerCase();
        const name = textOf(el).trim().slice(0, MAX_LABEL);
        const ariaLabel = ((el.getAttribute && el.getAttribute("aria-label")) || "").slice(0, MAX_LABEL);
        const placeholder = ((el.getAttribute && el.getAttribute("placeholder")) || "").slice(0, MAX_LABEL);
        const inputType = tag === "input" ? (el.getAttribute("type") || "text") : null;
        const href = tag === "a" ? (el.getAttribute("href") || null) : null;
        const disabled = !!el.disabled ||
          (el.getAttribute && el.getAttribute("aria-disabled") === "true");
        const checked = tag === "input" &&
          (el.type === "checkbox" || el.type === "radio") ? !!el.checked : false;
        out.elements.push({
          tag: tag,
          role_hint: roleHint,
          name: name,
          aria_label: ariaLabel,
          placeholder: placeholder,
          input_type: inputType,
          href: href,
          disabled: disabled,
          checked: checked,
          visible: true,
          box: {
            x: Math.round(r.x),
            y: Math.round(r.y),
            w: Math.round(r.width),
            h: Math.round(r.height)
          }
        });
      } catch (e) { /* skip individual element errors */ }
    }
  }

  collect("a[href]", "link");
  collect("button", "button");
  collect("[role='button']", "button");
  collect("input:not([type='hidden'])", "input");
  collect("textarea", "textbox");
  collect("select", "combobox");
  collect("[contenteditable='true']", "textbox");
  collect("[role='tab']", "tab");
  collect("[role='menuitem']", "menuitem");
  collect("[role='option']", "option");
  collect("[role='checkbox']", "checkbox");
  collect("[role='radio']", "radio");

  return out;
}
"""


# --- Observation entry point ------------------------------------------


async def observe_page(
    page: Page,
    *,
    tab_id: str,
    settings: Settings,
    text_limit: int | None = None,
) -> PageObservation:
    """Run the fixed observation JS and parse the result.

    Raise on failed capture: a fabricated empty observation is not evidence.
    """
    observation_id = uuid.uuid4().hex[:12]
    captured_at = datetime.now(timezone.utc)

    try:
        raw = await page.evaluate(
            OBSERVE_JS,
            {
                "max_elements": settings.browser_max_observation_elements,
                "max_text": min(50_000, max(200, text_limit or settings.browser_max_observation_text_chars)),
            },
        )
    except Exception as exc:
        logger.warning("browser.observe_failed", extra={"error": type(exc).__name__})
        raise RuntimeError("Unable to observe the page. It may be closed or navigating; retry when ready.") from exc

    if not isinstance(raw, dict) or not raw.get("url") or raw.get("errors"):
        raise RuntimeError("Page observation incomplete; no fresh result is available.")
    url = str(raw["url"])[:4000]
    title = str(raw.get("title") or "")[:500]
    visible_text = str(raw.get("visible_text") or "")
    truncated_text = bool(raw.get("truncated_text"))
    truncated_elements = bool(raw.get("truncated_elements"))

    elements_raw = raw.get("elements") or []
    elements: list[ElementInfo] = []
    occurrence_counts: dict[tuple[str, str], int] = {}

    for index, entry in enumerate(elements_raw):
        try:
            role = _role_from_hint(str(entry.get("role_hint") or "other"))
            tag = str(entry.get("tag") or "")[:32] or "unknown"
            name = str(entry.get("name") or "")[:200]
            key = (role.value, name)
            occurrence = occurrence_counts.get(key, 0)
            occurrence_counts[key] = occurrence + 1

            box_raw = entry.get("box") or {}
            box = {
                "x": int(box_raw.get("x", 0)),
                "y": int(box_raw.get("y", 0)),
                "w": int(box_raw.get("w", 0)),
                "h": int(box_raw.get("h", 0)),
            }

            elements.append(
                ElementInfo(
                    index=index,
                    occurrence=occurrence,
                    role=role,
                    tag=tag,
                    name=name,
                    aria_label=str(entry.get("aria_label") or "")[:200],
                    placeholder=str(entry.get("placeholder") or "")[:200],
                    input_type=(
                        str(entry.get("input_type"))[:32]
                        if entry.get("input_type") else None
                    ),
                    href=(
                        str(entry.get("href"))[:2000]
                        if entry.get("href") else None
                    ),
                    disabled=bool(entry.get("disabled")),
                    checked=bool(entry.get("checked")),
                    visible=True,
                    box=box,
                )
            )
        except Exception:
            continue

    return PageObservation(
        observation_id=observation_id,
        tab_id=tab_id,
        url=url,
        title=title,
        visible_text=visible_text,
        elements=elements,
        captured_at=captured_at,
        truncated_elements=truncated_elements,
        truncated_text=truncated_text,
    )


def _role_from_hint(hint: str) -> ElementRole:
    try:
        return ElementRole(hint)
    except ValueError:
        return ElementRole.OTHER


# --- Locator construction ---------------------------------------------


def to_descriptor(element: ElementInfo) -> ElementDescriptor:
    return ElementDescriptor(
        role=element.role,
        tag=element.tag,
        name=element.name,
        input_type=element.input_type,
        occurrence=element.occurrence,
        href=element.href,
    )


def build_locator(page: Page, descriptor: ElementDescriptor):
    """Return a Playwright locator for ``descriptor``.

    The locator is a "synthesized best match" based on the element's
    role, accessible name, and occurrence ordinal. It is intentionally
    conservative: when an element is ambiguous, we return the locator
    with the correct ``nth()``; the caller then relies on Playwright's
    ``click``/``fill`` actionability checks to fail fast if the DOM
    changed.

    This function never executes JavaScript. It only constructs
    Playwright locators, which are resolved by Playwright itself.
    """
    role = descriptor.role
    name = descriptor.name
    tag = descriptor.tag
    occ = descriptor.occurrence

    if role == ElementRole.LINK and name:
        return page.get_by_role("link", name=name, exact=True).nth(occ)
    if role == ElementRole.BUTTON and name:
        return page.get_by_role("button", name=name, exact=True).nth(occ)
    if role == ElementRole.INPUT:
        if descriptor.input_type == "checkbox":
            if name:
                return page.get_by_role("checkbox", name=name).nth(occ)
            return page.locator("input[type='checkbox']").nth(occ)
        if descriptor.input_type == "radio":
            if name:
                return page.get_by_role("radio", name=name).nth(occ)
            return page.locator("input[type='radio']").nth(occ)
        if name:
            return page.get_by_label(name).nth(occ)
        return page.locator("input:not([type='hidden'])").nth(occ)
    if role == ElementRole.TEXTBOX:
        if name:
            return page.get_by_role("textbox", name=name).nth(occ)
        return page.locator("textarea, [contenteditable='true']").nth(occ)
    if role == ElementRole.COMBOBOX:
        if name:
            return page.get_by_role("combobox", name=name).nth(occ)
        return page.locator("select").nth(occ)
    if role == ElementRole.CHECKBOX:
        if name:
            return page.get_by_role("checkbox", name=name).nth(occ)
        return page.locator("input[type='checkbox']").nth(occ)
    if role == ElementRole.RADIO:
        if name:
            return page.get_by_role("radio", name=name).nth(occ)
        return page.locator("input[type='radio']").nth(occ)
    if role in (ElementRole.TAB, ElementRole.MENUITEM, ElementRole.OPTION):
        if name:
            return page.get_by_role(role.value, name=name).nth(occ)
        return page.locator(f"[role='{role.value}']").nth(occ)
    if name:
        return page.get_by_text(name, exact=True).nth(occ)
    if tag:
        return page.locator(tag).nth(occ)
    raise ValueError("Element descriptor has no usable selector")