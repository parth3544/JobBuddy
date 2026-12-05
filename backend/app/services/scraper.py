"""
Smart web scraper: static pages via httpx, JS-rendered pages via Playwright.

Strategy
--------
1. Fetch with httpx (fast, zero overhead).
2. Inspect the response: if the visible text is suspiciously thin or the HTML
   contains SPA bootstrap markers, re-fetch with headless Chromium via Playwright.
3. Parse with BeautifulSoup (html.parser backend) for clean text and form fields.

Used by
-------
- scan_career_pages_task  — discover job URLs on any company careers page
- POST /jobs/analyze-ats  — pre-analyze an external ATS form before the
                            extension fills it (extension calls this after
                            opening the external apply tab)
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup, Tag

logger = logging.getLogger(__name__)


def _playwright_disabled() -> bool:
    """Skip headless Chromium (~150-300 MB RAM) on 512 MB free-tier hosts like Render."""
    return (
        os.environ.get("LOW_MEMORY_MODE", "").lower() in ("1", "true", "yes")
        or os.environ.get("RENDER", "").lower() in ("1", "true", "yes")
    )

# ── JS-detection heuristics ──────────────────────────────────────────────────

_JS_MARKERS = (
    "Please enable JavaScript",
    "<div id=\"root\"></div>",
    "<div id=\"app\"></div>",
    "window.__reactFiber",
    "window.__NEXT_DATA__",
    "__nuxt",
    "ng-version=",           # Angular
    "data-reactroot",
    "ember-application",
)

_MIN_VISIBLE_CHARS = 400    # below this → treat as JS-rendered

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}


def _is_js_rendered(html: str, visible_text: str) -> bool:
    if len(visible_text.strip()) < _MIN_VISIBLE_CHARS:
        return True
    return any(m in html for m in _JS_MARKERS)


# ── Playwright concurrency cap ────────────────────────────────────────────────
# Each Playwright launch starts a full Chromium process (~150 MB RAM).
# At 1000 JS-rendered pages per cycle, without a cap this OOMs the worker.
# 4 concurrent browsers × 1 tab each = safe ceiling for a 2GB worker container.

import threading as _threading

_PLAYWRIGHT_SEMAPHORE = _threading.Semaphore(4)   # max concurrent browser instances


# ── Playwright async helper ───────────────────────────────────────────────────

async def _playwright_fetch(url: str, timeout_ms: int = 30_000) -> str:
    """Render a URL in headless Chromium and return the final page HTML."""
    from playwright.async_api import async_playwright
    from app.services.browser_limits import launch_chromium

    async with async_playwright() as pw:
        browser = await launch_chromium(pw, headless=True)
        ctx = await browser.new_context(
            user_agent=_HEADERS["User-Agent"],
            locale="en-US",
        )
        page = await ctx.new_page()
        try:
            await page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            html = await page.content()
        finally:
            await browser.close()
    return html


# ── Public API ────────────────────────────────────────────────────────────────

class ScrapeResult:
    __slots__ = ("url", "html", "visible_text", "used_playwright", "ok")

    def __init__(
        self,
        url: str,
        html: str,
        visible_text: str,
        used_playwright: bool,
        ok: bool,
    ) -> None:
        self.url = url
        self.html = html
        self.visible_text = visible_text
        self.used_playwright = used_playwright
        self.ok = ok


def fetch_page(url: str) -> ScrapeResult:
    """
    Fetch a page, using Playwright as a fallback for JS-heavy SPAs.
    Synchronous entry point (safe to call from Celery tasks).
    """
    html = ""
    ok = False

    # ── Attempt 1: httpx (fast) ───────────────────────────────────────────────
    try:
        with httpx.Client(timeout=20.0, follow_redirects=True) as client:
            resp = client.get(url, headers=_HEADERS)
            resp.raise_for_status()
            from app.worker.job_enricher import _looks_binary
            if _looks_binary(resp.text):
                logger.warning("httpx fetch returned binary body for %s — using Playwright", url)
            else:
                html = resp.text
                ok = True
    except Exception as exc:
        logger.warning("httpx fetch failed for %s: %s", url, exc)

    soup = BeautifulSoup(html, "html.parser") if html else None
    visible = _visible_text(soup) if soup else ""

    if ok and not _is_js_rendered(html, visible):
        return ScrapeResult(url, html, visible, used_playwright=False, ok=True)

    if _playwright_disabled():
        logger.debug("scraper: skipping Playwright in low-memory mode for %s", url)
        return ScrapeResult(url, html, visible, used_playwright=False, ok=ok)

    # ── Attempt 2: Playwright (concurrency-capped) ───────────────────────────
    logger.info("scraper: falling back to Playwright for %s", url)
    acquired = _PLAYWRIGHT_SEMAPHORE.acquire(timeout=120)   # wait up to 2 min for a slot
    if not acquired:
        logger.warning("scraper: Playwright semaphore timeout for %s — returning httpx result", url)
        return ScrapeResult(url, html, visible, used_playwright=False, ok=ok)
    try:
        html = asyncio.run(_playwright_fetch(url))
        soup = BeautifulSoup(html, "html.parser")
        visible = _visible_text(soup)
        return ScrapeResult(url, html, visible, used_playwright=True, ok=True)
    except Exception as exc:
        logger.error("scraper: Playwright fetch failed for %s: %s", url, exc)
        return ScrapeResult(url, html, visible, used_playwright=False, ok=ok)
    finally:
        _PLAYWRIGHT_SEMAPHORE.release()


async def fetch_page_async(url: str) -> ScrapeResult:
    """Async variant for use inside FastAPI request handlers."""
    html = ""
    ok = False

    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(url, headers=_HEADERS)
            resp.raise_for_status()
            from app.worker.job_enricher import _looks_binary
            if _looks_binary(resp.text):
                logger.warning("scraper async: binary body for %s — using Playwright", url)
            else:
                html = resp.text
                ok = True
    except Exception as exc:
        logger.warning("scraper async: httpx failed for %s: %s", url, exc)

    soup = BeautifulSoup(html, "html.parser") if html else None
    visible = _visible_text(soup) if soup else ""

    if ok and not _is_js_rendered(html, visible):
        return ScrapeResult(url, html, visible, used_playwright=False, ok=True)

    if _playwright_disabled():
        logger.debug("scraper async: skipping Playwright in low-memory mode for %s", url)
        return ScrapeResult(url, html, visible, used_playwright=False, ok=ok)

    logger.info("scraper async: falling back to Playwright for %s", url)
    await asyncio.to_thread(_PLAYWRIGHT_SEMAPHORE.acquire)
    try:
        html = await _playwright_fetch(url)
        soup = BeautifulSoup(html, "html.parser")
        visible = _visible_text(soup)
        return ScrapeResult(url, html, visible, used_playwright=True, ok=True)
    except Exception as exc:
        logger.error("scraper async: Playwright failed for %s: %s", url, exc)
        return ScrapeResult(url, html, visible, used_playwright=False, ok=ok)
    finally:
        _PLAYWRIGHT_SEMAPHORE.release()


# ── Text utilities ────────────────────────────────────────────────────────────

def _visible_text(soup: BeautifulSoup) -> str:
    for dead in soup(["script", "style", "noscript", "meta", "link", "svg", "img"]):
        dead.decompose()
    return re.sub(r"\s+", " ", soup.get_text(separator=" ")).strip()


# ── Form field extractor ──────────────────────────────────────────────────────

def extract_form_fields(html: str) -> list[dict]:
    """
    Parse all interactive form fields from HTML.

    Returns a list of dicts compatible with the extension's FormField type:
      { label, name, type, options, required, placeholder }

    Handles: text inputs, textareas, selects (dropdowns), radio groups,
             checkboxes, date/number inputs.
    """
    soup = BeautifulSoup(html, "html.parser")
    fields: list[dict] = []

    def _label_for(el: Tag) -> str:
        """Resolve human-readable label for a form element."""
        aria = el.get("aria-label", "")
        if aria:
            return str(aria).strip()

        el_id = el.get("id")
        if el_id:
            lbl = soup.find("label", {"for": el_id})
            if lbl:
                return lbl.get_text(strip=True)

        # Walk up to find a wrapping <label> or ATS question container (e.g. Lever's
        # <li class="application-question"><div class="application-label">...</div><div class="application-field"><input></div></li>)
        parent = el.parent
        for _ in range(6):
            if parent is None:
                break
            if isinstance(parent, Tag):
                if parent.name == "label":
                    parts = [
                        s.strip() for s in parent.strings
                        if s.strip() and s.strip() not in (
                            el.get("value", ""), el.get("placeholder", "")
                        )
                    ]
                    text = " ".join(parts).rstrip("*✱ ").strip()
                    if text:
                        return text
                if parent.name in ("li", "div", "tr", "fieldset", "section"):
                    q_lbl = parent.select_one(
                        ".application-label, .question-label, .field-label, legend"
                    )
                    if q_lbl and q_lbl is not el:
                        text = q_lbl.get_text(" ", strip=True).rstrip("*✱ ").strip()
                        if text:
                            return text
                    # Also handle <div class="field"><label>Question</label><input></div>
                    if any(
                        cls in (parent.get("class") or [])
                        for cls in ("application-question", "custom-question", "field", "form-group", "question")
                    ):
                        direct_lbl = parent.find("label")
                        if direct_lbl:
                            text = direct_lbl.get_text(" ", strip=True).rstrip("*✱ ").strip()
                            if text:
                                return text
            parent = parent.parent

        # aria-labelledby (may contain multiple space-separated IDs)
        labelledby = el.get("aria-labelledby", "")
        if labelledby:
            parts = []
            for ref_id in str(labelledby).split():
                ref = soup.find(id=ref_id)
                if ref and ref.get_text(strip=True):
                    parts.append(ref.get_text(strip=True))
            if parts:
                return " ".join(parts)

        return el.get("placeholder", "") or el.get("name", "") or ""

    def _group_label_for(first_el: Tag, group: list[Tag]) -> str:
        """Resolve question label for a radio/checkbox group, preferring fieldset > legend."""
        if len(group) > 1 or first_el.find_parent("fieldset"):
            fs = first_el.find_parent("fieldset")
            if fs:
                legend = fs.find("legend")
                if legend and legend.get_text(strip=True):
                    return legend.get_text(" ", strip=True)
        return _label_for(first_el)

    def _choice_label(el: Tag) -> str:
        """Resolve option label for radio/checkbox, preferring visible label over opaque value."""
        el_id = el.get("id")
        if el_id:
            lbl = soup.find("label", {"for": el_id})
            if lbl and lbl.get_text(strip=True):
                return lbl.get_text(" ", strip=True)
        parent = el.parent
        for _ in range(4):
            if parent is None:
                break
            if isinstance(parent, Tag) and parent.name == "label":
                parts = [s.strip() for s in parent.strings if s.strip()]
                text = " ".join(parts)
                if text:
                    return text
            parent = parent.parent
        aria = el.get("aria-label", "")
        if aria:
            return str(aria).strip()
        return str(el.get("value", "") or "").strip()

    seen_radio_names: set[str] = set()
    seen_checkbox_names: set[str] = set()

    for el in soup.find_all(["input", "select", "textarea"]):
        if not isinstance(el, Tag):
            continue

        el_type = (el.get("type") or "text").lower()

        # Skip non-interactive / file inputs (extension handles file uploads)
        if el_type in ("hidden", "submit", "button", "reset", "image", "file",
                        "search", "color", "range"):
            continue

        label = _label_for(el)
        if not label:
            continue

        is_req = el.has_attr("required") or el.get("aria-required") == "true"
        field: dict = {
            "label": label,
            "name": el.get("name", ""),
            "type": el_type,
            "required": is_req,
            "placeholder": el.get("placeholder", ""),
            "options": [],
        }

        if el.name == "select":
            field["type"] = "dropdown"
            field["options"] = [
                opt.get_text(strip=True)
                for opt in el.find_all("option")
                if opt.get_text(strip=True)
                and not opt.has_attr("disabled")
                and opt.get("value", "__") != ""
                and not re.match(r"^(select|choose|pick|--)", opt.get_text(strip=True), re.I)
            ]

        elif el_type == "radio":
            name = el.get("name", "")
            if name in seen_radio_names:
                continue
            if name:
                seen_radio_names.add(name)
            group_radios = (
                soup.find_all("input", {"type": "radio", "name": name})
                if name else [el]
            )
            field["label"] = _group_label_for(el, group_radios)
            field["type"] = "radio"
            field["required"] = any(
                r.has_attr("required") or r.get("aria-required") == "true"
                for r in group_radios
            )
            field["options"] = [
                lbl for lbl in (_choice_label(r) for r in group_radios) if lbl
            ]

        elif el_type == "checkbox":
            name = el.get("name", "")
            if name and name in seen_checkbox_names:
                continue
            if name:
                seen_checkbox_names.add(name)
            group_boxes = (
                soup.find_all("input", {"type": "checkbox", "name": name})
                if name else [el]
            )
            field["label"] = _group_label_for(el, group_boxes)
            field["type"] = "checkbox"
            field["required"] = any(
                c.has_attr("required") or c.get("aria-required") == "true"
                for c in group_boxes
            )
            field["options"] = [
                lbl for lbl in (_choice_label(c) for c in group_boxes) if lbl
            ] or ["true"]

        elif el.name == "textarea":
            field["type"] = "textarea"

        elif el_type == "date":
            field["type"] = "date"

        elif el_type == "number":
            field["type"] = "number"

        fields.append(field)

    # ARIA radio groups and listboxes (Google Forms / React-Select / custom ATS)
    for group in soup.find_all(attrs={"role": "radiogroup"}):
        if not isinstance(group, Tag):
            continue
        label = _label_for(group)
        if not label:
            continue
        options = [
            (r.get("data-value") or r.get("aria-label") or r.get_text(" ", strip=True)).strip()
            for r in group.find_all(attrs={"role": "radio"})
        ]
        options = [o for o in options if o]
        if options:
            fields.append({
                "label": label,
                "name": "",
                "type": "radio",
                "required": group.get("aria-required") == "true",
                "placeholder": "",
                "options": options,
            })

    for box in soup.find_all(attrs={"role": "listbox"}):
        if not isinstance(box, Tag) or box.find_parent("select"):
            continue
        label = _label_for(box)
        if not label:
            continue
        options = [
            (o.get("data-value") or o.get_text(" ", strip=True)).strip()
            for o in box.find_all(attrs={"role": "option"})
        ]
        options = [
            o for o in options
            if o and not re.match(r"^(select|choose|pick|--)", o, re.I)
        ]
        fields.append({
            "label": label,
            "name": "",
            "type": "dropdown",
            "required": box.get("aria-required") == "true",
            "placeholder": "",
            "options": options,
        })

    # Deduplicate by (label, type) — same question rendered multiple times
    seen: set[str] = set()
    unique: list[dict] = []
    for f in fields:
        key = f"{f['label'].lower()}|{f['type']}"
        if key not in seen:
            seen.add(key)
            unique.append(f)

    return unique
