"""
Indeed job search scraper.

Indeed runs Cloudflare bot detection — both httpx (403) and headless Playwright
("Just a moment..." challenge) are blocked.

PRIMARY:  SerpAPI Indeed engine (engine=indeed) — same key as Google Jobs.
FALLBACK: Playwright with longer wait (may still be blocked depending on IP).

SerpAPI Indeed params:
  engine  : "indeed"
  q       : search query
  l       : location string
  sort    : "date" for newest first
  chips   : "date_posted:week" for recency
  api_key : user's SerpAPI key

Result fields: jobs_results[].{title, company_name, location, salary, link}
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from typing import NamedTuple
from urllib.parse import urlencode

import httpx

from app.worker.browser_headers import chrome_headers

logger = logging.getLogger(__name__)

# Country-specific Indeed subdomains
INDEED_DOMAINS = {
    "in": "https://in.indeed.com",
    "us": "https://www.indeed.com",
    "uk": "https://uk.indeed.com",
    "au": "https://au.indeed.com",
    "ca": "https://ca.indeed.com",
}
JOBS_PATH = "/jobs"


_INDIAN_CITIES = frozenset({
    "delhi", "mumbai", "bangalore", "bengaluru", "hyderabad", "chennai",
    "pune", "kolkata", "ahmedabad", "jaipur", "surat", "lucknow",
    "noida", "gurgaon", "gurugram", "india",
})

_US_HINTS = frozenset({
    "united states", "usa", "u.s.", "san francisco", "new york", "nyc",
    "seattle", "austin", "boston", "chicago", "los angeles", "atlanta",
    "denver", "dallas", "houston", "bay area", "california", "texas",
})

_UK_HINTS = frozenset({"united kingdom", "uk", "london", "manchester", "birmingham", "edinburgh"})
_AU_HINTS = frozenset({"australia", "sydney", "melbourne", "brisbane", "perth"})
_CA_HINTS = frozenset({"canada", "toronto", "vancouver", "montreal", "ottawa"})

# One synonym per role — same conservative expansion as linkedin_scraper
_QUERY_SYNONYMS: dict[str, str] = {
    "engineer":  "developer",
    "developer": "engineer",
    "backend":   "backend developer",
    "frontend":  "frontend developer",
    "fullstack": "full stack developer",
    "react":     "react developer",
    "python":    "python developer",
    "node":      "nodejs developer",
    "golang":    "go developer",
    "java":      "java developer",
    "devops":    "devops engineer",
    "ml":        "machine learning engineer",
    "data":      "data engineer",
}


# ── Result type ───────────────────────────────────────────────────────────────

class JobListing(NamedTuple):
    url: str
    title: str
    company: str
    location: str
    salary: str = ""
    description: str = ""
    score: float = 0.0


# ── Helpers ───────────────────────────────────────────────────────────────────

def _detect_domain(location: str | None) -> str:
    if not location:
        return INDEED_DOMAINS["in"]
    loc = location.lower()
    if any(city in loc for city in _INDIAN_CITIES):
        return INDEED_DOMAINS["in"]
    if any(h in loc for h in _UK_HINTS):
        return INDEED_DOMAINS["uk"]
    if any(h in loc for h in _AU_HINTS):
        return INDEED_DOMAINS["au"]
    if any(h in loc for h in _CA_HINTS):
        return INDEED_DOMAINS["ca"]
    if any(h in loc for h in _US_HINTS) or re.search(r",\s*[A-Z]{2}\b", location):
        return INDEED_DOMAINS["us"]
    return INDEED_DOMAINS["in"]   # default for this project


def build_url(
    keywords: list[str],
    location: str | None,
    start: int = 0,
    remote_only: bool = False,
    domain: str | None = None,
    search_days: int = 14,
) -> str:
    """Build the Indeed search URL for a given page offset."""
    base = domain or _detect_domain(location)
    params: dict[str, str] = {
        "q":      " ".join(keywords),
        "sort":   "date",
        "limit":  "25",
        "fromage": str(max(1, search_days)),
    }
    if location:
        params["l"] = location
    if start:
        params["start"] = str(start)
    if remote_only:
        params["remotejob"] = "1"
    return f"{base}{JOBS_PATH}?{urlencode(params)}"


def _build_query_combos(
    keywords: list[str],
    location: str | None,
    remote_only: bool,
    domain: str,
    search_days: int = 14,
) -> list[str]:
    """
    Build a prioritised list of Indeed search URLs — specific first, broad last.

    Combinator matrix:
      1. Each keyword individually + location (most specific)
      2. First two keywords combined  + location
      3. Each keyword individually, no location (broadest fallback)
    """
    combos: list[str] = []

    def _url(kws: list[str], loc: str | None) -> str:
        params: dict = {
            "q": " ".join(kws),
            "sort": "date",
            "limit": "25",
            "fromage": str(max(1, search_days)),
        }
        if loc:
            params["l"] = loc
        if remote_only:
            params["remotejob"] = "1"
        return f"{domain}{JOBS_PATH}?{urlencode(params)}"

    # 1. Each keyword alone + location
    for kw in keywords[:3]:
        combos.append(_url([kw], location))

    # 2. First two keywords combined + location
    if len(keywords) >= 2:
        combos.append(_url(keywords[:2], location))

    # 3. Synonym variant of first keyword + location
    for kw in keywords:
        if kw.lower() in _QUERY_SYNONYMS:
            alt = _QUERY_SYNONYMS[kw.lower()]
            rest = [k for k in keywords if k.lower() != kw.lower()]
            combos.append(_url([alt] + rest[:1], location))
            break

    # 4. Broadest: each keyword without location
    for kw in keywords[:2]:
        u = _url([kw], None)
        if u not in combos:
            combos.append(u)

    return combos


def _is_cloudflare_block(html: str) -> bool:
    """True when Indeed returned a Cloudflare/bot interstitial instead of job listings."""
    if not html:
        return True
    low = html.lower()
    return (
        "just a moment..." in low
        or "cf-browser-verification" in low
        or "attention required! | cloudflare" in low
        or "enable javascript and cookies to continue" in low
    )


async def _playwright_fetch_batch(
    urls: list[str],
    domain: str,
    max_results: int,
    timeout_ms: int = 35_000,
) -> list[dict]:
    """
    Reuse a single Chromium browser across Indeed combo URLs.
    Stops immediately if Cloudflare blocks the session.
    """
    from app.services.browser_limits import launch_chromium, scraping_browser_disabled
    if scraping_browser_disabled():
        logger.info("Skipping headless-browser scrape on a low-memory host")
        return []
    from playwright.async_api import async_playwright

    raw_jobs: list[dict] = []
    seen_urls: set[str] = set()

    async with async_playwright() as pw:
        browser = await launch_chromium(pw, 
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )
        ctx = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="en-IN" if "in.indeed" in domain else "en-US",
            viewport={"width": 1280, "height": 900},
            extra_http_headers={
                "Accept-Language":    "en-US,en;q=0.9",
                "Sec-CH-UA":          '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
                "Sec-CH-UA-Mobile":   "?0",
                "Sec-CH-UA-Platform": '"Windows"',
            },
        )
        await ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        )
        try:
            for combo_url in urls:
                if len(raw_jobs) >= max_results:
                    break
                page = await ctx.new_page()
                try:
                    logger.info("Indeed trying: %s", combo_url)
                    await page.goto(combo_url, wait_until="domcontentloaded", timeout=timeout_ms)
                    await page.wait_for_timeout(3500)
                    html = await page.content()
                except Exception as exc:
                    logger.warning("Indeed Playwright failed for %s: %s", combo_url, exc)
                    continue
                finally:
                    await page.close()

                if _is_cloudflare_block(html):
                    logger.warning("Indeed Cloudflare challenge on %s — stopping Playwright loop", combo_url)
                    break

                page_jobs = _parse_page(html, domain)
                logger.info("Indeed %s → %d jobs", combo_url, len(page_jobs))
                new_count = 0
                for job in page_jobs:
                    url = job.get("url", "").strip()
                    if not url or url in seen_urls:
                        continue
                    seen_urls.add(url)
                    raw_jobs.append(job)
                    new_count += 1
                if new_count == 0 and page_jobs:
                    break
        finally:
            await browser.close()

    return raw_jobs


def _score_job(
    job: dict,
    keywords: list[str],
    location: str | None,
    experience_levels: list[str],
    remote_preferred: bool,
) -> float:
    """Score using the shared infrastructure from google_jobs_scraper."""
    from app.worker.google_jobs_scraper import _extract_skills, _location_score
    from app.worker.job_filters import expand_keywords, level_matches_config

    score = 0.0
    title = job.get("title", "")
    combined = title.lower()   # description rarely available from Indeed

    # 1. Keyword match in title (0–40)
    expanded = expand_keywords([k.lower() for k in keywords])
    matched = sum(1 for kw in expanded if kw in combined)
    score += min(40.0, matched * 5.0)

    # 2. Location proximity (0/+15)
    if location:
        score += _location_score(job.get("location", ""), location)

    # 3. Remote preference (+10)
    if remote_preferred and "remote" in job.get("location", "").lower():
        score += 10.0

    # 4. Salary signal (+5 if salary present — shows transparency)
    if job.get("salary"):
        score += 5.0

    # 5. Level alignment (+10 if match, −15 if mismatch)
    if experience_levels and title:
        if level_matches_config(title, experience_levels):
            score += 10.0
        else:
            score -= 15.0

    return score


# ── JSON extraction helpers ───────────────────────────────────────────────────

def _extract_mosaic(html: str, base: str) -> list[dict]:
    """Indeed embeds job data in window.mosaic.providerData (most reliable path)."""
    m = re.search(
        r'window\.mosaic\.providerData\["mosaic-provider-jobcards"\]\s*=\s*',
        html,
    )
    if not m:
        return []
    try:
        data, _ = json.JSONDecoder().raw_decode(html[m.end():])
        results = (
            data.get("metaData", {})
            .get("mosaicProviderJobCardsModel", {})
            .get("results", [])
        )
        jobs = []
        for card in results:
            jk = card.get("jobkey") or card.get("jobKey", "")
            if not jk:
                continue
            # Salary extraction — Indeed provides it in salarySnippet or extractedSalary
            salary = ""
            snip = card.get("salarySnippet") or {}
            if isinstance(snip, dict):
                salary = snip.get("text", "")
            if not salary:
                extracted = card.get("extractedSalary") or {}
                if isinstance(extracted, dict):
                    lo = extracted.get("min", "")
                    hi = extracted.get("max", "")
                    typ = extracted.get("type", "")
                    if lo or hi:
                        salary = f"₹{lo}–₹{hi} {typ}".strip("– ")
            jobs.append({
                "url":      f"{base}/viewjob?jk={jk}",
                "title":    card.get("title", ""),
                "company":  card.get("company", ""),
                "location": card.get("formattedLocation", "") or card.get("location", ""),
                "salary":   salary,
            })
        return jobs
    except Exception as exc:
        logger.debug("Indeed mosaic extraction failed: %s", exc)
        return []


def _extract_next_data(html: str, base: str) -> list[dict]:
    """Try __NEXT_DATA__ JSON blob (newer Indeed pages)."""
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>([\s\S]+?)</script>', html)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
        results = (
            data.get("props", {})
            .get("pageProps", {})
            .get("jobResults", {})
            .get("results", [])
        )
        jobs = []
        for card in results:
            jk = card.get("jobKey", "")
            if not jk:
                continue
            company  = card.get("company", {})
            location = card.get("location", {})
            jobs.append({
                "url":      f"{base}/viewjob?jk={jk}",
                "title":    card.get("title", ""),
                "company":  company.get("name", "") if isinstance(company, dict) else str(company),
                "location": location.get("countryName", "") if isinstance(location, dict) else str(location),
                "salary":   "",
            })
        return jobs
    except Exception as exc:
        logger.debug("Indeed __NEXT_DATA__ extraction failed: %s", exc)
        return []


def _extract_links(html: str, base: str) -> list[dict]:
    """Last-resort: regex-extract /viewjob?jk=... hrefs from raw HTML."""
    jobs = []
    seen: set[str] = set()
    for m in re.finditer(r'/viewjob\?jk=([a-z0-9]+)', html, re.IGNORECASE):
        jk = m.group(1)
        if jk in seen:
            continue
        seen.add(jk)
        jobs.append({"url": f"{base}/viewjob?jk={jk}", "title": "", "company": "", "location": "", "salary": ""})
        if len(jobs) >= 25:
            break
    return jobs


def _parse_page(html: str, base: str) -> list[dict]:
    """Try all three extraction strategies in priority order."""
    jobs = _extract_mosaic(html, base)
    if not jobs:
        jobs = _extract_next_data(html, base)
    if not jobs:
        jobs = _extract_links(html, base)
    return jobs


def _serpapi_search(
    keywords: list[str],
    location: str | None,
    remote_only: bool,
    serpapi_key: str,
    max_results: int,
    domain: str = "https://www.indeed.com",
    search_days: int = 7,
) -> list[dict]:
    """
    Indeed via SerpAPI. SerpAPI has NO native Indeed engine — requesting
    engine=indeed always returns HTTP 400 (that's a SearchApi.io feature).
    Instead we X-Ray Google for Indeed job pages: site:<host>/viewjob <kw>.
    One search per keyword, capped at 3 to protect the free-tier quota.
    """
    from urllib.parse import urlparse

    host = urlparse(domain).netloc or "www.indeed.com"
    raw: list[dict] = []
    seen: set[str] = set()
    tbs_val = "qdr:d" if search_days <= 1 else "qdr:w" if search_days <= 7 else "qdr:m"

    for kw in keywords[:3]:
        if len(raw) >= max_results:
            break
        q = f"site:{host}/viewjob {kw}"
        if location:
            q += f" {location}"
        if remote_only:
            q += " remote"

        try:
            resp = httpx.get(
                "https://serpapi.com/search",
                params={
                    "engine": "google",
                    "q": q,
                    "num": "20",
                    "tbs": tbs_val,
                    "api_key": serpapi_key,
                },
                timeout=20.0,
            )
        except Exception as exc:
            logger.warning("SerpAPI Indeed X-Ray request failed: %s", exc)
            break

        if resp.status_code == 401:
            logger.warning("SerpAPI key invalid or quota exceeded for Indeed search")
            break
        if resp.status_code != 200:
            logger.warning("SerpAPI Indeed X-Ray returned HTTP %d", resp.status_code)
            break

        try:
            data = resp.json()
        except Exception:
            break

        for r in data.get("organic_results") or []:
            url = (r.get("link") or "").split("&utm_")[0]
            if not url or "/viewjob" not in url or url in seen:
                continue
            seen.add(url)
            # Google titles for viewjob pages: "Title - Company - Location | Indeed.com"
            title_raw = re.sub(r"\s*\|?\s*Indeed(\.com)?\s*$", "", r.get("title") or "").strip()
            parts = [p.strip() for p in title_raw.split(" - ")]
            raw.append({
                "url":         url,
                "title":       parts[0] if parts else title_raw,
                "company":     parts[1] if len(parts) >= 3 else "",
                "location":    parts[2] if len(parts) >= 3 else (location or ""),
                "salary":      "",
                "description": (r.get("snippet") or "")[:300],
            })

    return raw


# ── Public API ────────────────────────────────────────────────────────────────

def search_jobs(
    keywords: list[str],
    location: str | None = None,
    max_results: int = 50,
    remote_only: bool = False,
    experience_levels: list[str] | None = None,
    serpapi_key: str | None = None,
    search_days: int = 14,
    _delay: bool = True,
) -> list[JobListing]:
    """
    Search Indeed via SerpAPI X-Ray or Playwright (httpx gets 403 — Indeed requires real browser).

    Uses a combinator: tries keyword × location combinations in priority order,
    stopping as soon as max_results are collected.
    """
    if not keywords:
        return []

    if _delay:
        time.sleep(random.uniform(1.0, 2.0))

    domain   = _detect_domain(location)
    raw_jobs: list[dict] = []
    seen_urls: set[str]  = set()

    # ── Path 1: SerpAPI Indeed X-Ray (bypasses Cloudflare) ───────────────────
    if serpapi_key:
        logger.info("Indeed: using SerpAPI engine")
        serp_jobs = _serpapi_search(
            keywords, location, remote_only, serpapi_key, max_results,
            domain=domain, search_days=search_days,
        )
        for job in serp_jobs:
            if job["url"] not in seen_urls:
                seen_urls.add(job["url"])
                raw_jobs.append(job)
        logger.info("Indeed SerpAPI: %d jobs", len(raw_jobs))

    # ── Path 2: Playwright combinator (single browser session) ───────────────
    if len(raw_jobs) < max_results:
        combos = _build_query_combos(keywords, location, remote_only, domain, search_days=search_days)
        try:
            pw_jobs = asyncio.run(
                _playwright_fetch_batch(combos, domain, max_results - len(raw_jobs))
            )
            for job in pw_jobs:
                url = job.get("url", "").strip()
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    raw_jobs.append(job)
        except Exception as exc:
            logger.warning("Indeed Playwright batch error: %s", exc)

    if not raw_jobs:
        logger.info("Indeed: no results for keywords=%s location=%s", keywords, location)
        return []

    for job in raw_jobs:
        job["score"] = _score_job(
            job, keywords, location,
            list(experience_levels or []), bool(remote_only),
        )
    raw_jobs.sort(key=lambda j: j["score"], reverse=True)

    logger.info("Indeed: found=%d returned=%d", len(raw_jobs), min(len(raw_jobs), max_results))
    return [
        JobListing(
            url=job["url"],
            title=job.get("title", "Unknown Title"),
            company=job.get("company", ""),
            location=job.get("location", ""),
            salary=job.get("salary", ""),
            description=job.get("description", ""),
            score=job.get("score", 0.0),
        )
        for job in raw_jobs[:max_results]
        if job.get("url")
    ]
