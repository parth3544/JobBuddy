"""
Internshala job & internship scraper.

URL PATTERNS (path-based, no query params — verified working):
  Jobs:        /jobs/{kw}-jobs[-in-{city}]/[salary-{lpa}/]          ✅
  Internships: /internships/{kw}-internship[-in-{city}]/             ✅
  Fresher:     /fresher-jobs/{kw}-jobs[-in-{city}]/[salary-{lpa}/]  ✅
  WFH jobs:    /work-from-home-jobs/{kw}-jobs/                       ✅
  WFH intern:  /internships/work-from-home-{kw}-internship/          ✅
  (NOT)        /work-from-home-internships/{kw}-internship/          ❌ 404

Card HTML structure (verified from live page):
  <div class="... individual_internship ..." data-href="/job/detail/...">
    <h2 class="job-internship-name">
      <a class="job-title-href" href="...">Title</a>
    </h2>
    <p class="company-name">Company Name</p>
    <p class="... locations"><span><a>City</a></span></p>
  </div>

Detail page enrichment (opt-in, enrich=True):
  Fetches each job's detail page in parallel to extract full description,
  skills required, duration, and apply-by date. Top-scored cards are enriched
  first; results are re-scored after enrichment — same two-phase pattern used
  by the Google Jobs scraper.

We use BeautifulSoup (already in requirements) because it handles Internshala's
messy HTML reliably — the manual HTMLParser returned 0 results on live pages.
"""
from __future__ import annotations

import logging
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import NamedTuple
from urllib.parse import urljoin

import httpx

from app.worker.browser_headers import chrome_headers

logger = logging.getLogger(__name__)

BASE = "https://internshala.com"

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
]

_REMOTE_TERMS = frozenset({
    "work from home", "wfh", "remote", "anywhere", "virtual",
})


class JobListing(NamedTuple):
    url: str
    title: str
    company: str
    location: str
    salary: str = ""
    description: str = ""    # card snippet; full text when enrich=True
    posted_at: str = ""      # "2 days ago", "Posted recently"
    duration: str = ""       # internship-specific: "6 Months"
    apply_by: str = ""       # "15 Jun' 25"
    remote: bool = False
    score: float = 0.0


# ─── URL building ─────────────────────────────────────────────────────────────

def _slug(text: str) -> str:
    """'Web Development' → 'web-development', 'C++' → 'cpp', 'C#' → 'c-sharp'"""
    text = text.lower().strip()
    text = text.replace("c++", "cpp").replace("c#", "c sharp").replace(".net", "dotnet")
    text = re.sub(r"[^a-z0-9\s]", "", text)
    return re.sub(r"\s+", "-", text).strip("-")


def _salary_tier(salary_min: int | None, salary_currency: str = "USD") -> int | None:
    """
    Map salary_min → Internshala salary-{lpa} path segment.
    Internshala uses LPA (Lakhs Per Annum): ₹1L = ₹1,00,000/yr.
    Valid tiers confirmed on site: 1–10, 12, 15, 20.
    """
    if not salary_min:
        return None
    inr = salary_min * 83 if salary_currency.upper() == "USD" else salary_min
    lpa = inr / 100_000
    for t in [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20]:
        if t > lpa:
            return max(t - 1, 1) if t > 1 else None
    return 20


def build_urls(
    keywords: list[str],
    location: str | None,
    job_types: list[str],
    remote_only: bool,
    salary_min: int | None,
    salary_currency: str,
) -> list[tuple[str, str]]:
    """
    Return (url, label) pairs for every keyword × job-type combination.
    Only includes URL patterns verified to return 200 on live Internshala.
    """
    tier = _salary_tier(salary_min, salary_currency)
    salary_seg = f"salary-{tier}/" if tier else ""

    want_jobs    = not job_types or any(t in job_types for t in ("full-time", "contract", "part-time"))
    want_intern  = not job_types or "internship" in job_types
    want_fresher = not job_types or "entry" in job_types or not job_types

    city = _slug(location) if location else None
    urls: list[tuple[str, str]] = []

    for kw in keywords:
        slug = _slug(kw)
        loc = f"-in-{city}" if city else ""

        if not remote_only:
            if want_jobs:
                urls.append((f"{BASE}/jobs/{slug}-jobs{loc}/{salary_seg}", f"jobs:{kw}"))
            if want_intern:
                urls.append((f"{BASE}/internships/{slug}-internship{loc}/", f"intern:{kw}"))
            if want_fresher:
                urls.append((f"{BASE}/fresher-jobs/{slug}-jobs{loc}/{salary_seg}", f"fresher:{kw}"))

        if remote_only or not location:
            if want_jobs:
                urls.append((f"{BASE}/work-from-home-jobs/{slug}-jobs/", f"wfh-jobs:{kw}"))
            if want_intern:
                # Verified: /internships/work-from-home-{kw}-internship/ ✅
                # NOT:      /work-from-home-internships/{kw}-internship/  ❌ 404
                urls.append((f"{BASE}/internships/work-from-home-{slug}-internship/", f"wfh-intern:{kw}"))

    seen: set[str] = set()
    return [(u, l) for u, l in urls if not (u in seen or seen.add(u))]  # type: ignore[func-returns-value]


# ─── HTTP helpers ─────────────────────────────────────────────────────────────

def _get_with_retry(
    client: httpx.Client,
    url: str,
    headers: dict,
    max_retries: int = 3,
) -> httpx.Response | None:
    """
    GET with exponential backoff on transient failures (429, 5xx, transport errors).
    Returns None after exhausting retries rather than raising, so one bad URL
    doesn't abort the rest of the search.
    """
    delay = 2.0
    for attempt in range(max_retries):
        try:
            resp = client.get(url, headers=headers)
            if resp.status_code in (429, 500, 502, 503):
                if attempt < max_retries - 1:
                    sleep = delay * (2 ** attempt) + random.uniform(0.5, 1.5)
                    logger.warning(
                        "HTTP %d for %s — retry %d in %.1fs",
                        resp.status_code, url, attempt + 1, sleep,
                    )
                    time.sleep(sleep)
                    continue
                logger.warning(
                    "HTTP %d for %s after %d retries — giving up",
                    resp.status_code, url, max_retries,
                )
                return None
            return resp
        except httpx.TransportError as exc:
            if attempt < max_retries - 1:
                sleep = delay * (2 ** attempt) + random.uniform(0.5, 1.0)
                logger.warning("Transport error for %s: %s — retry %d in %.1fs", url, exc, attempt + 1, sleep)
                time.sleep(sleep)
            else:
                logger.warning("Transport error for %s after %d retries: %s", url, max_retries, exc)
                return None
    return None


# ─── Card extraction ──────────────────────────────────────────────────────────

def _clean_salary_text(raw: str) -> str:
    """Clean concatenated salary spans and strip trailing nav/badge text."""
    s = re.sub(r"\s+", " ", raw).strip()
    s = re.split(r"(?:Work from Home|Internship in\b|full[- ]?time\b|part[- ]?time\b)", s, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    dup_m = re.match(r"^((?:₹|Rs\.?|\$)\s*[\d,.]+\s*[-–]\s*[\d,.]+)\s*(.+)$", s)
    if dup_m:
        first_part, rest = dup_m.group(1).strip(), dup_m.group(2).strip()
        if rest.startswith(first_part[:6]) or "₹" in rest or "$" in rest:
            s = rest
    return s


def _parse_cards(html: str) -> list[dict]:
    """
    Extract job listings from an Internshala listing page.

    Each card is a <div class="... individual_internship ..."> with:
      data-href        → job detail URL (most reliable)
      .job-title-href  → title <a>
      p.company-name   → company text
      p.locations      → location text (inside <span><a>City</a></span>)
      freshness text   → "Posted recently", "2 days ago" etc.
    """
    from bs4 import BeautifulSoup   # lazy — only needed in the worker, not the API
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[dict] = []

    for card in soup.find_all(
        "div",
        class_=lambda c: c and ("individual_internship" in c or "individual_jobs" in c),
    ):
        # URL: prefer data-href on the card div (avoids parsing inner links)
        data_href = card.get("data-href", "")
        if not data_href:
            a = card.find("a", class_="job-title-href") or card.find("a", class_="job-title")
            data_href = a.get("href", "") if a else ""
        if not data_href:
            continue
        url = urljoin(BASE, data_href).split("?")[0]

        # Title
        title_el = (
            card.find("a", class_="job-title-href")
            or card.find("a", class_="job-title")
            or card.find("h2", class_="job-internship-name")
        )
        title = title_el.get_text(strip=True) if title_el else ""

        # Company
        company_el = (
            card.find("p", class_="company-name")
            or card.find(class_=lambda c: c and "company" in c.lower() and "name" in c.lower())
        )
        if company_el:
            # First line only — avoids "Actively hiring" suffixes appended to the name
            company = company_el.get_text(separator="\n", strip=True).splitlines()[0].strip()
        else:
            company = ""
        company = company[:200]

        # Location
        loc_el = card.find("p", class_=lambda c: c and "locations" in c)
        if loc_el:
            loc_a = loc_el.find("a")
            location = loc_a.get_text(strip=True) if loc_a else loc_el.get_text(strip=True)
        else:
            location = ""

        # Stipend/salary
        stipend = ""
        stipend_el = (
            card.find(class_="stipend-ctc-new")
            or card.find(class_="ic-16-money")
            or card.find("span", string=lambda s: s and ("₹" in s or "lpa" in s.lower() or "stipend" in s.lower()))
        )
        if stipend_el:
            stipend = _clean_salary_text(stipend_el.get_text(" ", strip=True))

        # Freshness — Internshala uses class names and plain text for age signals
        posted_at = ""
        for cls in ("status-inactive", "posted_at", "status-text", "ic-16-clock"):
            fresh_el = card.find(class_=cls)
            if fresh_el:
                posted_at = fresh_el.get_text(strip=True)
                break
        if not posted_at:
            card_text = card.get_text(" ", strip=True)
            m = re.search(
                r'(\d+\s+(?:hour|day|week)s?\s+ago|posted\s+recently|just\s+now|actively\s+hiring)',
                card_text,
                re.IGNORECASE,
            )
            if m:
                posted_at = m.group(0)

        if url and title:
            jobs.append({
                "url":         url,
                "title":       title,
                "company":     company,
                "location":    location,
                "salary":      stipend,
                "posted_at":   posted_at,
                "description": "",
                "duration":    "",
                "apply_by":    "",
            })

    return jobs


# ─── Detail page enrichment ───────────────────────────────────────────────────

def _fetch_detail(url: str, client: httpx.Client, headers: dict) -> dict:
    """
    Fetch an Internshala detail page and extract structured fields.

    Returns a partial dict (only populated keys). Empty dict on failure —
    the listing keeps its original card data.

    Extracted fields: description, duration, apply_by, salary (more precise
    than the card snippet). Skills are appended to description as a suffix.
    """
    from bs4 import BeautifulSoup

    try:
        resp = _get_with_retry(client, url, headers)
        if resp is None or resp.status_code != 200:
            return {}
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception as exc:
        logger.debug("Detail fetch failed for %s: %s", url, exc)
        return {}

    result: dict = {}

    # Description — Internshala wraps it in different containers per listing type
    for sel in (
        ".about_company_text_info",
        ".internship_details",
        "#about_internship",
        ".job-description",
        ".internship_details_main",
        "#about_job",
    ):
        el = soup.select_one(sel)
        if el:
            text = el.get_text(separator=" ", strip=True)
            if len(text) > 50:
                result["description"] = text[:3000]
                break

    # Skills — chip/tag elements under "Skill(s) required" section
    skills: list[str] = []
    for sel in (
        ".round_tabs.skills .round_tab",
        ".skills_tags .round_tab",
        ".js-tagged-text",
        "[class*='skill_tag']",
        "[class*='skill-tag']",
    ):
        els = soup.select(sel)
        if els:
            skills = [e.get_text(strip=True) for e in els if e.get_text(strip=True)]
            break

    if not skills:
        # Heading-then-sibling fallback — catches non-standard layouts
        for heading in soup.find_all(string=re.compile(r'skill', re.IGNORECASE)):
            parent = heading.parent
            if parent:
                sib = parent.find_next_sibling()
                if sib:
                    chips = sib.find_all(class_=re.compile(r'tag|chip|round', re.IGNORECASE))
                    if chips:
                        skills = [c.get_text(strip=True) for c in chips]
                        break

    if skills:
        result["description"] = (result.get("description") or "") + "\nSkills: " + ", ".join(skills)

    # Duration and Apply By — extracted from plain text since Internshala renders
    # these in JS-injected elements that don't have stable class names across versions
    page_text = soup.get_text(" ")

    dur_m = re.search(r'Duration\s*[:\-]?\s*([^<\n]{3,30})', page_text, re.IGNORECASE)
    if dur_m:
        result["duration"] = dur_m.group(1).strip()

    apply_m = re.search(r'Apply\s+[Bb]y\s*[:\-]?\s*([^<\n]{3,20})', page_text, re.IGNORECASE)
    if apply_m:
        result["apply_by"] = apply_m.group(1).strip()

    # Salary / stipend — Internshala uses different class names for jobs vs internships
    for sel in (
        ".stipend",
        ".salary",
        ".salary_container",
        ".ctc-heading",
        ".ctc-container",
        "[class*='stipend']",
        "[class*='salary-heading']",
        "[class*='salary_container']",
        "[class*='ctc']",
    ):
        el = soup.select_one(sel)
        if el:
            text = _clean_salary_text(el.get_text(" ", strip=True))
            if text and 2 < len(text) < 100:
                result["salary"] = text
                break

    # Plain-text fallback: look for ₹ symbols or "LPA" / "per month" patterns
    if not result.get("salary"):
        pay_m = re.search(
            r'(₹[\d,]+(?:\s*[-–]\s*₹[\d,]+)?(?:\s*(?:LPA|lpa|per\s+month|p\.m\.|CTC|ctc))?'
            r'|\d+(?:\.\d+)?\s*(?:LPA|lpa)\b)',
            page_text,
        )
        if pay_m:
            result["salary"] = pay_m.group(0).strip()

    return result


def _enrich_batch(
    raw: list[dict],
    client: httpx.Client,
    headers: dict,
    max_enrich: int = 15,
) -> None:
    """
    Fetch full detail pages for the top-scored candidates in parallel.
    Mutates raw dicts in place. Failures leave original card data intact.
    Capped at max_enrich to bound total latency (~30s wall-clock).
    """
    candidates = sorted(raw, key=lambda j: j.get("_score", 0.0), reverse=True)[:max_enrich]

    def _fetch_one(job: dict) -> None:
        detail = _fetch_detail(job["url"], client, headers)
        for key, val in detail.items():
            if val:
                job[key] = val

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(_fetch_one, job): job for job in candidates}
        try:
            for future in as_completed(futures, timeout=30):
                try:
                    future.result()
                except Exception as exc:
                    logger.debug("Enrichment worker failed: %s", exc)
        except TimeoutError:
            logger.warning("Internshala enrichment timed out; some details may be missing")


# ─── Scoring ──────────────────────────────────────────────────────────────────

def _detect_remote(job: dict) -> bool:
    text = " ".join([
        job.get("title") or "",
        job.get("location") or "",
        job.get("description") or "",
    ]).lower()
    return any(t in text for t in _REMOTE_TERMS)


def _score_job(
    job: dict,
    keywords: list[str],
    job_types: list[str],
    location: str | None = None,
    remote_preferred: bool = False,
) -> float:
    """
    Internshala-aware relevance score.

    Components:
      title keyword match     (0–40)   — same weights as Google scraper
      description skill match (0–20)   — tech skill overlap via precompiled patterns
      internship type bonus   (+20)    — listing is an internship AND user wants one
      remote match            (+10)    — listing is remote AND user prefers remote
      location match          (0/+15)  — city-level + metro-cluster (google scraper data)
      freshness               (−10/+15)

    Lazy-imports from google_jobs_scraper to reuse precompiled skill patterns
    and city cluster data without duplicating ~200 lines.
    """
    from app.worker.google_jobs_scraper import (
        _extract_skills,
        _location_score,
        _freshness_score,
    )

    title       = (job.get("title") or "").lower()
    description = (job.get("description") or "").lower()
    url         = (job.get("url") or "").lower()
    score       = 0.0

    # 1. Title keyword match
    kw_lower = [k.lower() for k in keywords]
    title_hits = sum(1 for k in kw_lower if k in title)
    score += min(title_hits * 15.0, 40.0)

    # 2. Skill overlap in description
    user_skills = _extract_skills(" ".join(keywords))
    if user_skills and description:
        desc_skills = _extract_skills(description)
        score += min(len(user_skills & desc_skills) * 5.0, 20.0)

    # 3. Internship type alignment — Internshala users searching "PHP internship"
    #    should strongly prefer internship listings over senior PHP roles
    wants_intern = not job_types or "internship" in job_types
    is_intern = "/internship/" in url or "intern" in title
    if wants_intern and is_intern:
        score += 20.0

    # 4. Remote preference
    if remote_preferred and _detect_remote(job):
        score += 10.0

    # 5. Location (city-level + metro-cluster via google scraper's _CITY_CLUSTERS)
    score += _location_score(job.get("location") or "", location)

    # 6. Freshness
    score += _freshness_score(job.get("posted_at") or "")

    return score


# ─── Public API ───────────────────────────────────────────────────────────────

def search_jobs(
    keywords: list[str],
    location: str | None = None,
    job_types: list[str] | None = None,
    remote_only: bool = False,
    salary_min: int | None = None,
    salary_currency: str = "USD",
    experience_levels: list[str] | None = None,
    max_results: int = 25,
    enrich: bool = False,
    start_page: int = 1,
    _delay: bool = True,
) -> list[JobListing]:
    """
    Search Internshala by building correct path-based URLs for each
    keyword × job-type combination and parsing the results with BeautifulSoup.

    When enrich=True:
      1. Cards are collected and given an initial score.
      2. Top 15 candidates are enriched in parallel (detail page fetch).
      3. All jobs are re-scored with enriched descriptions before ranking.
    When enrich=False (default):
      Descriptions are card snippets only (~0–1 sentence). Scores are still
      computed and results are sorted by relevance.
    """
    if not keywords:
        return []

    if _delay:
        time.sleep(random.uniform(1.5, 3.0))

    headers = chrome_headers(referer=BASE)

    url_list = build_urls(
        keywords=keywords,
        location=location,
        job_types=job_types or [],
        remote_only=remote_only,
        salary_min=salary_min,
        salary_currency=salary_currency,
    )
    if start_page > 1:
        url_list = [
            (f"{u.rstrip('/')}/page-{start_page}/", label)
            for u, label in url_list
        ]

    raw: list[dict] = []
    seen_urls: set[str] = set()
    jt = job_types or []

    try:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            for url, label in url_list:
                if len(raw) >= max_results * 3:   # over-collect before scoring
                    break
                if _delay and url != url_list[0][0]:
                    time.sleep(random.uniform(0.8, 1.8))

                resp = _get_with_retry(client, url, headers)
                if resp is None:
                    continue
                if resp.status_code == 404:
                    logger.debug("Internshala 404: %s", url)
                    continue
                if resp.status_code != 200:
                    logger.warning("Internshala unexpected HTTP %d for %s", resp.status_code, url)
                    continue

                try:
                    cards = _parse_cards(resp.text)
                except Exception as exc:
                    logger.warning("Card parsing failed for %s: %s", url, exc)
                    continue

                new = 0
                for job in cards:
                    if job["url"] not in seen_urls:
                        seen_urls.add(job["url"])
                        raw.append(job)
                        new += 1

                logger.info("Internshala %s: %d cards (%d new)", label, len(cards), new)

            # ── Level filter — drop jobs with an explicit seniority mismatch ──
            if experience_levels:
                from app.worker.job_filters import level_matches_config
                before = len(raw)
                raw = [
                    j for j in raw
                    if level_matches_config(j.get("title", ""), experience_levels)
                ]
                dropped = before - len(raw)
                if dropped:
                    logger.info("Internshala level filter: dropped %d/%d jobs (want %s)", dropped, before, experience_levels)

            # ── Initial score — determines which candidates get enriched ──────
            for job in raw:
                job["_score"] = _score_job(job, keywords, jt, location, remote_only)

            # ── Optional detail enrichment ─────────────────────────────────────
            if enrich and raw:
                _enrich_batch(raw, client, headers)
                logger.info(
                    "Internshala enrichment complete for top %d/%d candidates",
                    min(15, len(raw)), len(raw),
                )
                for job in raw:
                    job["_score"] = _score_job(job, keywords, jt, location, remote_only)

    except Exception as exc:
        logger.error("Internshala search failed: %s", exc)

    # ── Sort by score → build typed results ───────────────────────────────────
    sorted_raw = sorted(raw, key=lambda j: j.get("_score", 0.0), reverse=True)
    results: list[JobListing] = []
    for job in sorted_raw:
        if len(results) >= max_results:
            logger.debug("Internshala: hit max_results cap at %d", max_results)
            break
        sc = job.get("_score", 0.0)
        logger.debug(
            "Internshala KEEP score=%.1f: %r @ %r loc=%r",
            sc, job["title"], job["company"], job["location"],
        )
        desc = job.get("description") or ""
        results.append(JobListing(
            url=job["url"],
            title=job["title"],
            company=job["company"],
            location=job["location"],
            salary=job.get("salary") or "",
            description=desc if enrich else desc[:300],
            posted_at=job.get("posted_at") or "",
            duration=job.get("duration") or "",
            apply_by=job.get("apply_by") or "",
            remote=_detect_remote(job),
            score=sc,
        ))

    if sorted_raw:
        top = sorted_raw[0]
        bot = sorted_raw[-1]
        logger.info(
            "Internshala summary: raw=%d returned=%d "
            "top='%s @ %s' (%.1f) bottom='%s @ %s' (%.1f)",
            len(raw), len(results),
            top["title"], top["company"], top.get("_score", 0.0),
            bot["title"], bot["company"], bot.get("_score", 0.0),
        )
    else:
        logger.info("Internshala: no results found")
    return results
