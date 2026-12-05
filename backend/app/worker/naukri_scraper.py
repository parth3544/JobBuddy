"""
Naukri.com job scraper.

Portal: https://www.naukri.com

Naukri is India's largest job board. The page is heavily JS-rendered — httpx
gets a minimal HTML shell with no job cards. Playwright is required.

QUERY COMBINATOR:
  Naukri URL pattern:
    https://www.naukri.com/{keyword-slug}-jobs[/{location-slug}][?experience=N]

  We try a matrix of combinations and stop early when enough jobs are found:
    1. Each keyword slug + location slug (specific)
    2. Each keyword slug, no location  (broader)
    3. Naukri search API fallback      (?k=keyword&l=location)

  This matches human search behaviour: specific → broad.

EXPERIENCE MAPPING:
  Naukri uses ?experience=N (years) in the URL.
  We map config levels:
    intern → 0–1 years
    entry/junior → 0–3 years
    mid → 2–5 years
    senior/lead → 5+ years

AUTH: Not required for public job search.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from typing import NamedTuple
from urllib.parse import urlencode

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

_BASE = "https://www.naukri.com"

# Naukri experience level ranges (years) mapped from config levels
_EXP_MAP: dict[str, tuple[int, int]] = {
    "intern":  (0, 1),
    "entry":   (0, 3),
    "junior":  (0, 3),
    "mid":     (2, 5),
    "senior":  (5, 10),
    "lead":    (8, 20),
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


# ── Slug / URL helpers ────────────────────────────────────────────────────────

def _slug(text: str) -> str:
    """Convert text to Naukri-style URL slug: lowercase, hyphens, no special chars."""
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')


def _build_query_combos(
    keywords: list[str],
    location: str | None,
    experience_levels: list[str] | None,
    search_days: int = 7,
) -> list[str]:
    """
    Build a prioritised list of Naukri URLs to try — specific first, broad last.

    Naukri primary URL format:
      /python-developer-jobs-in-bangalore  (keyword + location slug)
      /python-developer-jobs               (keyword only)

    Naukri search URL format (fallback):
      /jobs-listings?k=python+developer&l=Bangalore&experience=3
    """
    combos: list[str] = []
    loc_slug = _slug(location) if location else None

    # Experience param: use the midpoint of the first matched level
    exp_param = ""
    for lvl in (experience_levels or []):
        if lvl in _EXP_MAP:
            lo, hi = _EXP_MAP[lvl]
            exp_param = str((lo + hi) // 2)
            break

    def _with_exp(url: str) -> str:
        if exp_param:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}experience={exp_param}"
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}jobAge={search_days}"

    # 1. Each keyword with location (most specific, Naukri SEO-friendly URL)
    for kw in keywords[:3]:
        slug = _slug(kw)
        if loc_slug:
            combos.append(_with_exp(f"{_BASE}/{slug}-jobs-in-{loc_slug}"))
        combos.append(_with_exp(f"{_BASE}/{slug}-jobs"))

    # 2. Multi-word combined slug (e.g. "python-developer-backend-engineer-jobs")
    if len(keywords) >= 2:
        combined_slug = _slug(" ".join(keywords[:2]))
        if loc_slug:
            combos.append(_with_exp(f"{_BASE}/{combined_slug}-jobs-in-{loc_slug}"))
        combos.append(_with_exp(f"{_BASE}/{combined_slug}-jobs"))

    # 3. Naukri search-listing API (different URL format, good fallback)
    search_params: dict = {"k": " ".join(keywords[:2]), "sort": "1", "jobAge": str(search_days)}
    if location:
        search_params["l"] = location
    if exp_param:
        search_params["experience"] = exp_param
    combos.append(f"{_BASE}/jobs-listings?{urlencode(search_params)}")

    return combos


# ── HTML card extractor ───────────────────────────────────────────────────────

def _extract_cards(html: str) -> list[dict]:
    """
    Parse Naukri rendered HTML.

    Naukri card structure (confirmed from live page):
      <article class="jobTuple ...">
        <a class="title ..." href="https://www.naukri.com/job-listings-...">Title</a>
        <a class="subTitle ..." href="...">Company Name</a>
        <li class="location ...">City</li>
        <li class="experience ...">X–Y Yrs</li>
        <li class="salary ...">₹X–₹Y LPA / Not disclosed</li>
        <div class="job-description ...">Short description snippet</div>
      </article>
    """
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[dict] = []
    seen: set[str] = set()

    # Strategy 1: article.jobTuple (classic layout)
    for card in soup.find_all("article", class_=lambda c: c and "jobTuple" in c):
        _parse_naukri_card(card, soup, jobs, seen)

    # Strategy 2: modern Naukri SRP wrappers (.srp-jobtuple-wrapper, .cust-job-tuple, div[class*="jobTuple"])
    if not jobs:
        for card in soup.find_all(
            ["div", "article"],
            class_=lambda c: c and any(
                k in c for k in ("srp-jobtuple-wrapper", "cust-job-tuple", "jobTuple")
            ),
        ):
            _parse_naukri_card(card, soup, jobs, seen)

    # Strategy 3: any element with data-job-id (API-driven pages)
    if not jobs:
        for card in soup.find_all(attrs={"data-job-id": True}):
            job_id = card.get("data-job-id", "")
            url = f"{_BASE}/job-listings-{job_id}" if job_id else ""
            title_el = card.find(class_=lambda c: c and "title" in c)
            co_el    = card.find(class_=lambda c: c and ("subTitle" in c or "company" in c))
            loc_el   = card.find(class_=lambda c: c and "location" in c)
            sal_el   = card.find(class_=lambda c: c and "salary" in c)
            title    = title_el.get_text(strip=True) if title_el else ""
            if title and url and url not in seen:
                seen.add(url)
                jobs.append({
                    "url": url, "title": title,
                    "company": co_el.get_text(strip=True) if co_el else "",
                    "location": loc_el.get_text(strip=True) if loc_el else "",
                    "salary": sal_el.get_text(strip=True) if sal_el else "",
                    "description": "",
                })

    return jobs


def _parse_naukri_card(card, soup, jobs: list[dict], seen: set[str]) -> None:
    """Extract one job from a Naukri card element."""
    # Title + URL: the .title anchor
    title_a = card.find("a", class_=lambda c: c and "title" in c)
    if not title_a:
        # Try generic heading links
        title_a = card.find("a", href=re.compile(r"naukri\.com/job-listings"))
    if not title_a:
        return

    url   = title_a.get("href", "").split("?")[0]
    title = title_a.get_text(strip=True)
    if not url or not title or url in seen:
        return
    # Ensure absolute URL
    if not url.startswith("http"):
        url = f"{_BASE}{url}"
    seen.add(url)

    # Company
    co_a = card.find(
        ["a", "span"],
        class_=lambda c: c and any(k in c for k in ("subTitle", "comp-name", "compName")),
    )
    company = co_a.get_text(strip=True) if co_a else ""
    if not company:
        co_el = card.find(class_=lambda c: c and "company" in c.lower())
        company = co_el.get_text(strip=True) if co_el else ""

    # Location (can be a list item or span)
    loc_el = (
        card.find(["li", "span"], class_=lambda c: c and any(k in c for k in ("locWdth", "location", "loc")))
    )
    location = loc_el.get_text(strip=True) if loc_el else ""

    # Experience range (e.g. "0 - 7 Yrs", "2 - 5 Years") — separate from salary
    exp_el = (
        card.find(["li", "span"], class_=lambda c: c and any(k in c for k in ("expwdth", "experience", "exp")))
    )
    experience = exp_el.get_text(strip=True) if exp_el else ""
    # Fallback: match "X - Y Yrs" or "X Yrs" in card text
    if not experience:
        card_text_raw = card.get_text(" ")
        exp_m = re.search(r'\b(\d+)\s*[-–]\s*(\d+)\s*(?:Yrs?|Years?)\b', card_text_raw, re.I)
        if not exp_m:
            exp_m = re.search(r'\b(\d+)\s*(?:\+|plus)?\s*(?:Yrs?|Years?)\b', card_text_raw, re.I)
        if exp_m:
            experience = exp_m.group(0).strip()

    # Salary — ONLY real salary patterns (₹ amounts), not experience ranges or "Not Disclosed"
    sal_el = (
        card.find("li",   class_=lambda c: c and "salary" in c) or
        card.find("span", class_=lambda c: c and "salary" in c)
    )
    salary = ""
    if sal_el:
        raw = sal_el.get_text(strip=True)
        _SALARY_BLOCKLIST = re.compile(
            r'^(not\s+disclosed|na|n\.a|confidential|\d+\s*[-–]\s*\d+\s*(yrs?|years?)|'
            r'\d+\s*(yrs?|years?))$',
            re.I,
        )
        if not _SALARY_BLOCKLIST.match(raw):
            salary = raw
    # Regex fallback — only match explicit ₹ amounts or LPA patterns
    if not salary:
        card_text = card.get_text(" ")
        pay_m = re.search(r'₹\s*[\d,.]+\s*[-–]\s*₹?\s*[\d,.]+\s*(?:LPA|PA|lakh)', card_text, re.I)
        if pay_m:
            salary = pay_m.group(0).strip()

    # Short description snippet
    desc_el = card.find(class_=lambda c: c and "job-description" in c)
    description = desc_el.get_text(" ", strip=True)[:300] if desc_el else ""

    jobs.append({
        "url": url, "title": title, "company": company,
        "location": location, "salary": salary, "description": description,
        "experience": experience,
    })


# ── Playwright fetch + enrichment ─────────────────────────────────────────────

def _parse_detail_salary(html: str) -> tuple[str, str]:
    """Extract salary and description from a Naukri job detail page."""
    soup = BeautifulSoup(html, "html.parser")

    salary = ""
    # Naukri detail selectors (confirmed from live pages)
    for sel in [
        ".salary",
        "[class*='salary']",
        "[class*='pay-info']",
        "[class*='package']",
        "li.salary",
        "span.salary",
    ]:
        el = soup.select_one(sel)
        if el:
            raw = el.get_text(strip=True)
            if raw and raw.lower() not in ("not disclosed", "salary not disclosed", ""):
                salary = raw
                break
    if not salary:
        text = soup.get_text(" ")
        pay_m = re.search(r'₹\s*[\d,.]+\s*[-–]\s*₹?\s*[\d,.]+\s*(?:LPA|PA|lakh)', text, re.I)
        if pay_m:
            salary = pay_m.group(0).strip()

    # Description
    desc = ""
    for sel in ["[class*='job-desc']", ".dang-inner-html", "[class*='description']", "article"]:
        el = soup.select_one(sel)
        if el:
            desc = el.get_text(" ", strip=True)[:500]
            if desc:
                break

    return salary, desc


def _is_naukri_blocked(html: str) -> bool:
    if not html:
        return True
    low = html.lower()
    return (
        "access denied" in low
        or "just a moment..." in low
        or "cf-browser-verification" in low
        or ("captcha" in low and "jobtuple" not in low and "data-job-id" not in low)
    )


async def _playwright_search_combos(
    combos: list[str],
    max_results: int,
    timeout_ms: int = 35_000,
    enrich: bool = True,
) -> list[dict]:
    """
    Search Naukri combos and enrich missing salaries in ONE browser session.
    Avoids launching Chromium twice per combo URL.
    """
    from app.services.browser_limits import launch_chromium, scraping_browser_disabled
    if scraping_browser_disabled():
        logger.info("Skipping headless-browser scrape on a low-memory host")
        return []
    from playwright.async_api import async_playwright

    raw_jobs: list[dict] = []
    seen_urls: set[str] = set()
    need_enrich: list[str] = []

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
            locale="en-IN",
            viewport={"width": 1280, "height": 900},
            extra_http_headers={
                "Accept-Language":    "en-IN,en;q=0.9,hi;q=0.8",
                "Sec-CH-UA":          '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
                "Sec-CH-UA-Mobile":   "?0",
                "Sec-CH-UA-Platform": '"Windows"',
            },
        )
        await ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        )

        try:
            for combo_url in combos:
                if len(raw_jobs) >= max_results:
                    break
                logger.info("Naukri trying: %s", combo_url)
                search_html = ""
                page = await ctx.new_page()
                try:
                    await page.goto(combo_url, wait_until="domcontentloaded", timeout=timeout_ms)
                    await page.wait_for_timeout(2500)
                    await page.evaluate("window.scrollBy(0, 600)")
                    await page.wait_for_timeout(800)
                    search_html = await page.content()
                except Exception as exc:
                    logger.warning("Naukri Playwright search failed for %s: %s", combo_url, exc)
                    continue
                finally:
                    await page.close()

                if _is_naukri_blocked(search_html):
                    logger.warning("Naukri bot block detected on %s — stopping session", combo_url)
                    break

                cards = _extract_cards(search_html)
                logger.info("Naukri %s → %d cards", combo_url, len(cards))

                new = 0
                for job in cards:
                    if job["url"] not in seen_urls:
                        seen_urls.add(job["url"])
                        raw_jobs.append(job)
                        new += 1
                        if not job.get("salary") and len(need_enrich) < 8:
                            need_enrich.append(job["url"])

                if new == 0 and cards:
                    break
                # First combo is location-specific; if it already yields a healthy batch,
                # skip broad location-less fallbacks so results stay fast and local.
                if len(raw_jobs) >= min(15, max_results):
                    break

            # Enrich missing-salary detail pages in the same authenticated browser context
            if enrich and need_enrich:
                enriched: dict[str, tuple[str, str]] = {}
                for job_url in need_enrich[:5]:
                    dpage = await ctx.new_page()
                    try:
                        await dpage.goto(job_url, wait_until="domcontentloaded", timeout=20_000)
                        await dpage.wait_for_timeout(2000)
                        detail_html = await dpage.content()
                        salary, desc = _parse_detail_salary(detail_html)
                        enriched[job_url] = (salary, desc)
                    except Exception as exc:
                        logger.debug("Naukri detail fetch failed for %s: %s", job_url, exc)
                    finally:
                        await dpage.close()

                for job in raw_jobs:
                    if job["url"] in enriched:
                        sal, desc = enriched[job["url"]]
                        if sal and not job.get("salary"):
                            job["salary"] = sal
                        if desc and not job.get("description"):
                            job["description"] = desc
        finally:
            await browser.close()

    return raw_jobs


# ── Scoring ───────────────────────────────────────────────────────────────────

def _score_job(
    job: dict,
    keywords: list[str],
    location: str | None,
    experience_levels: list[str],
    remote_preferred: bool,
) -> float:
    from app.worker.google_jobs_scraper import _location_score
    from app.worker.job_filters import expand_keywords, level_matches_config, experience_to_level, detect_level

    combined = f"{job.get('title','')} {job.get('description','')}".lower()
    expanded = expand_keywords([k.lower() for k in keywords])
    score    = min(40.0, sum(1 for kw in expanded if kw in combined) * 4.0)

    if location:
        score += _location_score(job.get("location", ""), location)
    if remote_preferred and "remote" in job.get("location", "").lower():
        score += 10.0
    if job.get("salary"):
        score += 5.0

    if experience_levels:
        # Prefer experience-range level if available (more reliable than title parsing)
        exp_str = job.get("experience", "")
        inferred = experience_to_level(exp_str) if exp_str else detect_level(job.get("title", ""))
        if inferred != "other":
            from app.worker.job_filters import _allowed_levels
            allowed: set[str] = _allowed_levels(experience_levels)
            if inferred in allowed:
                score += 10.0
            else:
                score -= 15.0

    return score


# ── Public API ────────────────────────────────────────────────────────────────

def search_jobs(
    keywords: list[str],
    location: str | None = None,
    max_results: int = 50,
    experience_levels: list[str] | None = None,
    remote_preferred: bool = False,
    search_days: int = 7,
    enrich: bool = True,
    start_page: int = 1,
    _delay: bool = True,
) -> list[JobListing]:
    """
    Search Naukri via Playwright (httpx gets an empty JS shell).

    Uses a combinator: tries keyword × location combinations in priority order,
    stopping as soon as max_results are collected.

    Args:
        keywords:          Search terms.
        location:          City/region (preferably an Indian city).
        max_results:       Hard cap on results.
        experience_levels: For URL experience param + score adjustment.
        remote_preferred:  Boost remote results.
        _delay:            Set False in tests.
    """
    if not keywords:
        return []

    if _delay:
        time.sleep(random.uniform(1.0, 2.5))

    combos    = _build_query_combos(keywords, location, experience_levels, search_days=search_days)
    if start_page > 1:
        paged_combos: list[str] = []
        for u in combos:
            if "/jobs-listings" in u:
                paged_combos.append(f"{u}{'&' if '?' in u else '?'}pageNo={start_page}")
            elif "?" in u:
                base_u, qs = u.split("?", 1)
                paged_combos.append(f"{base_u}-{start_page}?{qs}")
            else:
                paged_combos.append(f"{u}-{start_page}")
        combos = paged_combos
    try:
        raw_jobs = asyncio.run(_playwright_search_combos(combos, max_results, enrich=enrich))
    except Exception as exc:
        logger.warning("Naukri Playwright session error: %s", exc)
        raw_jobs = []

    if not raw_jobs:
        logger.info("Naukri: no results for keywords=%s location=%s", keywords, location)
        return []

    for job in raw_jobs:
        job["_score"] = _score_job(
            job, keywords, location,
            list(experience_levels or []), remote_preferred,
        )
    raw_jobs.sort(key=lambda j: j["_score"], reverse=True)

    results = [
        JobListing(
            url=j["url"], title=j["title"], company=j["company"],
            location=j["location"], salary=j["salary"],
            description=j["description"], score=j["_score"],
            experience=j.get("experience", ""),
        )
        for j in raw_jobs[:max_results]
    ]
    logger.info("Naukri: returning %d jobs (tried %d combos)", len(results), len(combos))
    return results
