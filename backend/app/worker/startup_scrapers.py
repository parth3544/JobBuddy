"""
Startup & remote tech job board scrapers:
  - Y Combinator (Work at a Startup: https://www.workatastartup.com)
  - RemoteOK (public JSON feed: https://remoteok.com/api)
  - Himalayas (public JSON API: https://himalayas.app/jobs/api)

All three return normalized JobListing tuples compatible with _queue_listings().
"""
from __future__ import annotations

import logging
import re
from typing import NamedTuple

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html;q=0.9",
}

_HTML_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


class JobListing(NamedTuple):
    url: str
    title: str
    company: str
    location: str
    salary: str = ""
    description: str = ""
    score: float = 0.0
    experience: str = ""


def _matches_keywords(text: str, keywords: list[str]) -> bool:
    if not keywords:
        return True
    low = text.lower()
    for kw in keywords:
        tokens = [t for t in re.findall(r"[a-z0-9+#.]+", kw.lower()) if len(t) >= 2]
        if tokens and any(tok in low for tok in tokens):
            return True
    return False


def _location_matches(job_loc: str, cfg_location: str | None, remote_only: bool) -> bool:
    jl = (job_loc or "").lower()
    if remote_only:
        return not jl or "remote" in jl or "worldwide" in jl or "anywhere" in jl
    if not cfg_location:
        return True
    cl = cfg_location.lower().strip()
    city = cl.split(",")[0].strip()
    if "remote" in jl or "worldwide" in jl or "anywhere" in jl:
        return True
    if city and len(city) >= 3 and city in jl:
        return True
    # Allow India-wide matches when user configured an Indian city
    indian_cities = {"gurugram", "gurgaon", "delhi", "new delhi", "noida", "bengaluru", "bangalore", "mumbai", "pune", "hyderabad", "chennai"}
    if any(c in cl for c in indian_cities) and "india" in jl:
        return True
    return False


def search_remoteok(
    keywords: list[str],
    location: str | None = None,
    remote_only: bool = False,
    max_results: int = 30,
) -> list[JobListing]:
    """Fetch public RemoteOK JSON feed and filter by keywords."""
    try:
        resp = httpx.get("https://remoteok.com/api", headers=_HEADERS, timeout=12.0, follow_redirects=True)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.warning("RemoteOK fetch failed: %s", exc)
        return []

    results: list[JobListing] = []
    for item in data:
        if not isinstance(item, dict) or not item.get("position"):
            continue
        title = str(item.get("position", "")).strip()
        company = str(item.get("company", "")).strip()
        job_loc = str(item.get("location") or "Remote").strip()
        tags = " ".join(str(t) for t in (item.get("tags") or []))
        desc = BeautifulSoup(str(item.get("description") or ""), "lxml").get_text(" ", strip=True)
        if not _matches_keywords(f"{title} {tags} {desc[:400]}", keywords):
            continue
        if not _location_matches(job_loc, location, remote_only):
            continue
        url = str(item.get("url") or item.get("apply_url") or "").strip()
        if url.startswith("/"):
            url = f"https://remoteok.com{url}"
        if not url:
            continue
        sal_min = item.get("salary_min")
        sal_max = item.get("salary_max")
        salary = f"${sal_min:,}-${sal_max:,}" if sal_min and sal_max else ""
        results.append(
            JobListing(
                url=url,
                title=title,
                company=company,
                location=job_loc or "Remote",
                salary=salary,
                description=desc[:1500],
            )
        )
        if len(results) >= max_results:
            break
    return results


def search_himalayas(
    keywords: list[str],
    location: str | None = None,
    remote_only: bool = False,
    max_results: int = 30,
) -> list[JobListing]:
    """Fetch public Himalayas JSON API and filter by keywords & location."""
    try:
        resp = httpx.get(
            "https://himalayas.app/jobs/api",
            params={"limit": min(50, max_results * 2)},
            headers=_HEADERS,
            timeout=12.0,
            follow_redirects=True,
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        logger.warning("Himalayas fetch failed: %s", exc)
        return []

    jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
    results: list[JobListing] = []
    for item in jobs:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", "")).strip()
        company = str(item.get("companyName", "")).strip()
        locs = item.get("locationRestrictions") or []
        job_loc = ", ".join(str(x) for x in locs) if isinstance(locs, list) and locs else "Remote"
        cats = " ".join(str(c) for c in (item.get("categories") or []))
        desc = BeautifulSoup(str(item.get("description") or item.get("excerpt") or ""), "lxml").get_text(" ", strip=True)
        if not title or not _matches_keywords(f"{title} {cats} {desc[:400]}", keywords):
            continue
        if not _location_matches(job_loc, location, remote_only):
            continue
        url = str(item.get("applicationLink") or item.get("guid") or "").strip()
        if not url:
            continue
        sal_min = item.get("minSalary")
        sal_max = item.get("maxSalary")
        cur = item.get("currency") or "USD"
        salary = f"{cur} {sal_min:,}-{sal_max:,}" if sal_min and sal_max else ""
        results.append(
            JobListing(
                url=url,
                title=title,
                company=company,
                location=job_loc,
                salary=salary,
                description=desc[:1500],
            )
        )
        if len(results) >= max_results:
            break
    return results


def search_ycombinator(
    keywords: list[str],
    location: str | None = None,
    remote_only: bool = False,
    max_results: int = 30,
) -> list[JobListing]:
    """
    Search Y Combinator's Work at a Startup public job directory.
    Falls back cleanly to empty list if page structure changes or blocks.
    """
    try:
        resp = httpx.get(
            "https://www.workatastartup.com/jobs",
            headers=_HTML_HEADERS,
            timeout=15.0,
            follow_redirects=True,
        )
        resp.raise_for_status()
        html = resp.text
    except Exception as exc:
        logger.warning("Y Combinator fetch failed: %s", exc)
        return []

    import json as _json

    soup = BeautifulSoup(html, "lxml")
    results: list[JobListing] = []
    seen: set[str] = set()

    # Primary: Inertia.js data-page JSON payload (props.jobs)
    dp_el = soup.select_one("[data-page]")
    if dp_el and dp_el.get("data-page"):
        try:
            dp = _json.loads(str(dp_el.get("data-page")))
            yc_jobs = (dp.get("props") or {}).get("jobs") or []
            for item in yc_jobs:
                if not isinstance(item, dict):
                    continue
                jid = item.get("id")
                title = str(item.get("title") or "").strip()
                if not jid or not title:
                    continue
                url = f"https://www.workatastartup.com/jobs/{jid}"
                if url in seen:
                    continue
                company = str(item.get("companyName") or "").strip()
                job_loc = str(item.get("location") or ("Remote" if remote_only else "")).strip()
                salary = str(item.get("salary") or "").strip()
                role_type = str(item.get("roleType") or "").strip()
                one_liner = str(item.get("companyOneLiner") or "").strip()
                desc = " — ".join(p for p in (role_type, one_liner) if p)
                if not _matches_keywords(f"{title} {role_type} {one_liner}", keywords):
                    continue
                if location and not _location_matches(job_loc, location, remote_only):
                    continue
                seen.add(url)
                results.append(
                    JobListing(
                        url=url,
                        title=title[:200],
                        company=company[:120],
                        location=job_loc,
                        salary=salary,
                        description=desc[:500],
                    )
                )
                if len(results) >= max_results:
                    return results
        except Exception as exc:
            logger.debug("Y Combinator data-page parse error: %s", exc)

    for link in soup.select('a[href*="/jobs/"]'):
        href = (link.get("href") or "").strip()
        if not href or href in ("/jobs", "/jobs/"):
            continue
        url = href if href.startswith("http") else f"https://www.workatastartup.com{href}"
        if url in seen:
            continue
        title = link.get_text(" ", strip=True)
        if not title or len(title) < 3:
            continue
        card = link.find_parent(["div", "li", "section"])
        card_text = card.get_text(" | ", strip=True) if card else title
        if not _matches_keywords(f"{title} {card_text}", keywords):
            continue

        seen.add(url)
        # Try extracting company/location from sibling spans if present
        company = ""
        job_loc = "Remote" if remote_only else (location or "")
        if card:
            comp_el = card.select_one('[class*="company"], strong, h3, h4')
            if comp_el and comp_el.get_text(strip=True) != title:
                company = comp_el.get_text(strip=True)[:120]
        if location and not _location_matches(card_text, location, remote_only):
            continue

        results.append(
            JobListing(
                url=url,
                title=title[:200],
                company=company,
                location=job_loc,
                description=card_text[:500],
            )
        )
        if len(results) >= max_results:
            break
    return results
