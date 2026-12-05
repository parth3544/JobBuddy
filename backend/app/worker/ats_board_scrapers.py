"""
Official Public ATS JSON API Connectors — Greenhouse, Lever, Ashby, SmartRecruiters, Workday.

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


def _company_name(career_url: str, slug: str) -> str:
    """Catalog name when we know the board ("Hevo Data", not "Hevodata")."""
    from app.worker.career_page_catalog import CATALOG

    key = career_url.strip().rstrip("/").lower()
    for e in CATALOG:
        if e.url.rstrip("/").lower() == key:
            return e.company
    return slug.split("|")[0].replace("-", " ").replace("_", " ").title()


def _iso(value) -> str | None:
    """Normalize an ATS timestamp (ISO string or epoch ms) to ISO-8601 UTC."""
    from datetime import datetime, timezone

    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat()
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


_WD_POSTED_RE = re.compile(r"posted\s+(today|yesterday|(\d+)\+?\s+days?\s+ago)", re.I)


def _workday_posted(text: str | None) -> str | None:
    """'Posted 3 Days Ago' -> ISO date. '30+ Days Ago' maps to 30 days."""
    from datetime import datetime, timedelta, timezone

    m = _WD_POSTED_RE.search(text or "")
    if not m:
        return None
    word = m.group(1).lower()
    days = 0 if word == "today" else 1 if word == "yesterday" else int(m.group(2))
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def try_fetch_ats_board_jobs(career_url: str, keywords: list[str], start_page: int = 1) -> list[dict] | None:
    """
    If `career_url` is a Greenhouse, Lever, Ashby, SmartRecruiters or Workday
    board, fetch jobs via the vendor's public JSON API. Returns None if not a
    supported ATS URL. Each job carries `posted_at` (ISO) when the API gives one.
    """
    board = _extract_board_slug(career_url)
    if not board:
        return None
    vendor, slug = board
    company = _company_name(career_url, slug)
    search_terms = [k for k in keywords if k.strip()][:3] or [""]

    try:
        if vendor == "greenhouse":
            api_url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
            resp = httpx.get(api_url, timeout=12.0, follow_redirects=True)
            resp.raise_for_status()
            raw = resp.json().get("jobs", [])
            items = [
                {
                    "title": j.get("title", ""),
                    "company": company,
                    # Greenhouse's embeddable application page, not absolute_url:
                    # many companies point absolute_url (and even the hosted board
                    # page) at their marketing site — cookie banners, 403s, no form.
                    # The embed page never redirects and always carries the form
                    # (verified live: Databricks 18 fields, Rubrik 23).
                    "url": (
                        f"https://boards.greenhouse.io/embed/job_app?for={slug}&token={j['id']}"
                        if j.get("id") else j.get("absolute_url", "")
                    ),
                    "location": (j.get("location") or {}).get("name", ""),
                    "description": BeautifulSoup(_html.unescape(j.get("content") or ""), "lxml").get_text(" ", strip=True)[:8000],
                    "posted_at": _iso(j.get("first_published") or j.get("updated_at")),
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
                    "company": company,
                    # The /apply page holds the form; the posting page only has a button.
                    "url": j.get("applyUrl") or (f"{j['hostedUrl'].rstrip('/')}/apply" if j.get("hostedUrl") else ""),
                    "location": ", ".join(
                        x for x in ((j.get("categories") or {}).get("allLocations") or [(j.get("categories") or {}).get("location", "")]) if x
                    ),
                    "description": (j.get("descriptionPlain") or "")[:8000],
                    "posted_at": _iso(j.get("createdAt")),
                    "from_ats": True,
                }
                for j in (raw if isinstance(raw, list) else [])
            ]
        elif vendor == "smartrecruiters":
            # SmartRecruiters searches server-side: one query per keyword, paginated via offset.
            api_url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
            items, seen_ids = [], set()
            sr_offset = max(0, start_page - 1) * 100
            for term in search_terms:
                params = {"limit": 100, "offset": sr_offset, **({"q": term} if term else {})}  # q="" returns nothing
                resp = httpx.get(api_url, params=params, timeout=12.0, follow_redirects=True)
                resp.raise_for_status()
                for j in resp.json().get("content", []):
                    if not j.get("id") or j["id"] in seen_ids:
                        continue
                    seen_ids.add(j["id"])
                    loc = j.get("location") or {}
                    items.append({
                        "title": j.get("name", ""),
                        "company": company,
                        # The API's company identifier is case-exact; a wrong case
                        # redirects the posting link to smartrecruiters.com.
                        "url": f"https://jobs.smartrecruiters.com/{(j.get('company') or {}).get('identifier') or slug}/{j['id']}",
                        "location": ", ".join(x for x in (loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()) if x)
                        + (" (Remote)" if loc.get("remote") else ""),
                        "description": " ".join(
                            x for x in ((j.get("department") or {}).get("label"), (j.get("function") or {}).get("label")) if x
                        ),
                        "posted_at": _iso(j.get("releasedDate")),
                        "from_ats": True,
                    })
        elif vendor == "workday":
            # Workday searches server-side: POST each keyword as searchText, paginated via offset.
            tenant, wd_num, site = slug.split("|", 2)
            api_url = f"https://{tenant}.{wd_num}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
            items, seen_paths = [], set()
            base_offset = max(0, start_page - 1) * 40
            for term in search_terms:
                for offset in (base_offset, base_offset + 20):
                    resp = httpx.post(
                        api_url,
                        json={"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": term},
                        headers={"Content-Type": "application/json", "Accept": "application/json"},
                        timeout=12.0,
                    )
                    resp.raise_for_status()
                    raw = resp.json().get("jobPostings", [])
                    for j in raw:
                        path = j.get("externalPath")
                        if not path or path in seen_paths:
                            continue
                        seen_paths.add(path)
                        items.append({
                            "title": j.get("title", ""),
                            "company": company,
                            "url": f"https://{tenant}.{wd_num}.myworkdayjobs.com/{site}{path}",
                            "location": j.get("locationsText", ""),
                            "description": " ".join(j.get("bulletFields") or []),
                            "posted_at": _workday_posted(j.get("postedOn")),
                            "from_ats": True,
                        })
                    if len(raw) < 20:
                        break
        else:  # ashby
            api_url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
            resp = httpx.get(api_url, timeout=12.0, follow_redirects=True)
            resp.raise_for_status()
            raw = resp.json().get("jobs", [])
            items = [
                {
                    "title": j.get("title", ""),
                    "company": company,
                    # applyUrl is the page with the application form (jobUrl is a JS
                    # page whose HTML has no form, so autofill found nothing).
                    "url": j.get("applyUrl") or j.get("jobUrl", ""),
                    "location": " / ".join(
                        x for x in [j.get("location", "")] + [s.get("location", "") for s in (j.get("secondaryLocations") or [])] if x
                    ),
                    "description": (j.get("descriptionPlain") or "")[:8000],
                    "posted_at": _iso(j.get("publishedAt")),
                    "from_ats": True,
                }
                for j in raw
            ]
    except Exception as exc:
        logger.warning("Public ATS JSON API failed for %s (%s): %s", vendor, slug, exc)
        return None

    from app.worker.job_enricher import _extract_experience

    matched = [it for it in items if it["url"] and it["title"] and _passes_prefilter(it, keywords)]
    del items  # big boards return 800+ jobs with full descriptions; free them now

    # Keep the newest MAX_JOBS_PER_BOARD matches: the scan holds every board's
    # results at once, and on a 512 MB host 800-job boards ran it out of memory.
    matched.sort(key=lambda it: it.get("posted_at") or "", reverse=True)
    matched = matched[:MAX_JOBS_PER_BOARD]
    for it in matched:
        it["description"] = (it.get("description") or "")[:MAX_DESCRIPTION_CHARS]
        if it["description"] and not it.get("experience"):
            it["experience"] = _extract_experience(it["description"])
    return matched


MAX_JOBS_PER_BOARD = 60
MAX_DESCRIPTION_CHARS = 5000


def _passes_prefilter(item: dict, keywords: list[str]) -> bool:
    """
    The scan's own keyword rule, applied early: the title matches the expanded
    keywords, or a multi-word keyword phrase appears near the top of the
    description. The old "any word of any keyword" test let 431 of Databricks'
    858 jobs through for "software engineer".
    """
    kws = [k for k in keywords if k.strip()]
    if not kws:
        return True
    from app.worker.job_filters import expand_keywords, title_matches_keywords

    expanded = expand_keywords([k.lower() for k in kws])
    if title_matches_keywords(item.get("title") or "", expanded):
        return True
    desc = (item.get("description") or "")[:1500].lower()
    return any(p in desc for p in expanded if " " in p)
