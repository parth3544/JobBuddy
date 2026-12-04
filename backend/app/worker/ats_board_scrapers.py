"""
Official Public ATS JSON API Connectors — Greenhouse, Lever, and Ashby.

Why use these instead of Playwright/HTML scraping?
  - Zero CAPTCHAs, zero cookies, zero headless browser overhead.
  - Returns 100% structured JSON (title, url, location, description) directly
    from the ATS vendor's public job-board API.
"""
from __future__ import annotations

import html as _html
import logging
import re
from urllib.parse import urlencode, urlparse, urlunparse, parse_qsl

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

_GH_RE = re.compile(r"^(?:boards|job-boards)\.greenhouse\.io$")
_LEVER_RE = re.compile(r"^jobs\.lever\.co$")
_ASHBY_RE = re.compile(r"^jobs\.ashbyhq\.com$")
_SR_RE = re.compile(r"^jobs\.smartrecruiters\.com$")
_WD_RE = re.compile(r"^([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com$")


def build_search_param_urls(career_url: str, keywords: list[str]) -> list[str]:
    """
    Generate candidate URLs with internal search query parameters appended
    for career pages that require a search term to render job results.
    """
    if not keywords:
        return []
    primary_kw = keywords[0].strip()
    if not primary_kw:
        return []
    parsed = urlparse(career_url.strip())
    existing_qs = dict(parse_qsl(parsed.query))
    candidates: list[str] = []
    for param in ("q", "search", "keywords", "query"):
        if param in existing_qs:
            continue
        qs = urlencode({**existing_qs, param: primary_kw})
        candidates.append(urlunparse(parsed._replace(query=qs)))
    return candidates


def _extract_board_slug(url: str) -> tuple[str, str] | None:
    """Return (vendor, slug) or None if not a known ATS board."""
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return None
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        return None
    slug = parts[0]
    if _GH_RE.match(host):
        return ("greenhouse", slug)
    if _LEVER_RE.match(host):
        return ("lever", slug)
    if _ASHBY_RE.match(host):
        return ("ashby", slug)
    if _SR_RE.match(host):
        return ("smartrecruiters", slug)
    wd = _WD_RE.match(host)
    if wd:
        tenant, wd_num = wd.group(1), wd.group(2)
        site = parts[-1] if len(parts) >= 2 and len(parts[0]) <= 5 else parts[0]
        return ("workday", f"{tenant}|{wd_num}|{site}")
    return None


def _matches_keywords(text: str, keywords: list[str]) -> bool:
    if not keywords:
        return True
    low = text.lower()
    for kw in keywords:
        tokens = [t for t in re.findall(r"[a-z0-9+#.]+", kw.lower()) if len(t) >= 2]
        if tokens and any(tok in low for tok in tokens):
            return True
    return False


def try_fetch_ats_board_jobs(career_url: str, keywords: list[str]) -> list[dict] | None:
    """
    If `career_url` is a Greenhouse, Lever, or Ashby board, fetch jobs via
    their official public JSON API. Returns None if not a supported ATS URL.
    """
    board = _extract_board_slug(career_url)
    if not board:
        return None
    vendor, slug = board

    try:
        if vendor == "greenhouse":
            api_url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
            resp = httpx.get(api_url, timeout=12.0, follow_redirects=True)
            resp.raise_for_status()
            raw = resp.json().get("jobs", [])
            items = [
                {
                    "title": j.get("title", ""),
                    "company": slug.replace("-", " ").title(),
                    "url": j.get("absolute_url", ""),
                    "location": (j.get("location") or {}).get("name", ""),
                    "description": BeautifulSoup(_html.unescape(j.get("content") or ""), "lxml").get_text(" ", strip=True)[:8000],
                    "from_ats": True,
                }
                for j in raw
            ]
        elif vendor == "lever":
            api_url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
            resp = httpx.get(api_url, timeout=12.0, follow_redirects=True)
            resp.raise_for_status()
            raw = resp.json()
            items = [
                {
                    "title": j.get("text", ""),
                    "company": slug.replace("-", " ").title(),
                    "url": j.get("hostedUrl", ""),
                    "location": (j.get("categories") or {}).get("location", ""),
                    "description": (j.get("descriptionPlain") or "")[:8000],
                    "from_ats": True,
                }
                for j in (raw if isinstance(raw, list) else [])
            ]
        elif vendor == "smartrecruiters":
            q_param = keywords[0] if keywords else ""
            api_url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
            resp = httpx.get(api_url, params={"q": q_param, "limit": 50}, timeout=12.0, follow_redirects=True)
            resp.raise_for_status()
            raw = resp.json().get("content", [])
            items = [
                {
                    "title": j.get("name", ""),
                    "url": f"https://jobs.smartrecruiters.com/{slug}/{j.get('id', '')}",
                    "location": (j.get("location") or {}).get("city", ""),
                    "description": (j.get("department") or {}).get("label", ""),
                    "from_ats": True,
                }
                for j in raw
                if j.get("id")
            ]
        elif vendor == "workday":
            tenant, wd_num, site = slug.split("|", 2)
            api_url = f"https://{tenant}.{wd_num}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
            q_param = keywords[0] if keywords else ""
            resp = httpx.post(
                api_url,
                json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": q_param},
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=12.0,
            )
            resp.raise_for_status()
            raw = resp.json().get("jobPostings", [])
            items = [
                {
                    "title": j.get("title", ""),
                    "url": f"https://{tenant}.{wd_num}.myworkdayjobs.com/{site}{j.get('externalPath', '')}",
                    "location": j.get("locationsText", ""),
                    "description": "",
                    "from_ats": True,
                }
                for j in raw
                if j.get("externalPath")
            ]
        else:  # ashby
            api_url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
            resp = httpx.get(api_url, timeout=12.0, follow_redirects=True)
            resp.raise_for_status()
            raw = resp.json().get("jobs", [])
            items = [
                {
                    "title": j.get("title", ""),
                    "company": slug.replace("-", " ").title(),
                    "url": j.get("jobUrl") or j.get("applyUrl", ""),
                    "location": j.get("location", ""),
                    "description": (j.get("descriptionPlain") or "")[:8000],
                    "from_ats": True,
                }
                for j in raw
            ]
    except Exception as exc:
        logger.warning("Public ATS JSON API failed for %s (%s): %s", vendor, slug, exc)
        return None

    from app.worker.job_enricher import _extract_experience

    matched = [
        it
        for it in items
        if it["url"] and it["title"] and _matches_keywords(f"{it['title']} {it['description'][:400]}", keywords)
    ]
    for it in matched:
        if it.get("description") and not it.get("experience"):
            it["experience"] = _extract_experience(it["description"])
    return matched
