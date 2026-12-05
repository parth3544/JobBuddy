"""
LinkedIn job search scraper.

IMPORTANT — READ BEFORE USING:
  This scraper hits LinkedIn's public guest job search pages.
  LinkedIn has no official public job search API. This approach:
    - Works without credentials (guest/public results only)
    - Is subject to rate limiting (429 responses)
    - May break if LinkedIn changes their HTML structure
    - Should be used with reasonable delays (built in below)

  For production at scale: use a paid job data provider
  (e.g. JSearch on RapidAPI, Apify LinkedIn Actor, or Adzuna).

RATE LIMITING STRATEGY:
  - 1.5–3.5 second random delay between pages
  - 25 results per page, up to 4 pages per query (100 results max)
  - On 429: raise RateLimitError (Celery task retries with 10min backoff)
  - On any other failure: log + return partial results already collected

ENRICHMENT (enrich=True):
  For the top 20 results, resolves LinkedIn job URLs to canonical ATS URLs
  (Greenhouse / Lever / Ashby) and fetches full job descriptions in parallel.
  Reuses google_jobs_scraper's ATS fetchers so there is no duplicate code.

RANKING:
  Reuses google_jobs_scraper's scoring infrastructure (_extract_skills,
  _location_score, _freshness_score) so LinkedIn results are ranked on the
  same scale as Google Jobs and Internshala results.
"""
from __future__ import annotations

import logging
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import NamedTuple

import httpx
from bs4 import BeautifulSoup

from app.worker.browser_headers import chrome_headers

logger = logging.getLogger(__name__)

LINKEDIN_GUEST_API = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"

# LinkedIn experience level codes for f_E param
EXP_LEVEL_MAP: dict[str, str] = {
    "internship": "1",
    "entry":      "2",
    "junior":     "2",
    "mid":        "3",
    "associate":  "3",
    "senior":     "4",
    "lead":       "5",
    "director":   "5",
    "exec":       "6",
}

# LinkedIn work-type codes for f_WT param
_WT_REMOTE  = "2"
_WT_HYBRID  = "3"
_WT_ON_SITE = "1"

# User-Agent list kept for reference; actual headers come from browser_headers.chrome_headers()
USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
]

# Synonym table — single-word AND multi-word phrases.
# Used both for direct lookup and word-level substitution inside multi-word keywords.
_QUERY_SYNONYMS: dict[str, str] = {
    # Role noun alternation
    "engineer":           "developer",
    "developer":          "engineer",
    # Common prefixes / shorthand
    "backend":            "backend developer",
    "frontend":           "frontend developer",
    "fullstack":          "full stack developer",
    "full stack":         "full stack engineer",
    "full-stack":         "full stack developer",
    # Language / framework shortcuts
    "react":              "react developer",
    "vue":                "vue developer",
    "angular":            "angular developer",
    "python":             "python developer",
    "node":               "nodejs developer",
    "nodejs":             "node developer",
    "golang":             "go developer",
    "go":                 "golang developer",
    "java":               "java developer",
    "kotlin":             "android developer",
    "android":            "android developer",
    "ios":                "ios developer",
    "swift":              "ios developer",
    "flutter":            "flutter developer",
    "devops":             "devops engineer",
    "sre":                "site reliability engineer",
    # AI / ML / GenAI — high-value expansion
    "ai":                 "AI engineer",
    "ml":                 "machine learning engineer",
    "llm":                "LLM engineer",
    "generative ai":      "generative AI developer",
    "gen ai":             "generative AI engineer",
    "machine learning":   "ML engineer",
    "deep learning":      "AI researcher",
    "nlp":                "NLP engineer",
    "data science":       "data scientist",
    "data":               "data engineer",
    # Cloud / infra
    "cloud":              "cloud engineer",
    "aws":                "AWS cloud engineer",
    "azure":              "Azure developer",
    "gcp":                "GCP engineer",
    "kubernetes":         "platform engineer",
    "k8s":                "infrastructure engineer",
    "terraform":          "infrastructure engineer",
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


class RateLimitError(Exception):
    """LinkedIn returned 429 — Celery task should retry with backoff."""


# ── HTML parser ───────────────────────────────────────────────────────────────

def _parse_cards(html: str) -> list[dict]:
    """
    Parse LinkedIn guest API HTML into job card dicts using BeautifulSoup.

    The old HTMLParser approach had a whitespace bug: LinkedIn sends
      <h4 class="...subtitle">\\n  <a href="...">Google</a>\\n</h4>
    The whitespace text node between <h4> and <a> cleared _capture before the
    company name text was reached, so company and salary were consistently empty.

    BeautifulSoup's .get_text() traverses the whole subtree including nested
    <a> tags, so nested elements and whitespace are handled correctly.
    """
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[dict] = []
    seen_urls: set[str] = set()

    containers = soup.find_all("li")
    if not any(li.find("a", href=re.compile(r"/jobs/view/")) for li in containers):
        containers = soup.find_all(
            "div",
            class_=lambda c: c and any(k in c for k in ("base-card", "job-search-card")),
        )

    for li in containers:
        # Each card has a full-link anchor or direct /jobs/view/ anchor
        a = (
            li.find("a", class_=lambda c: c and "base-card__full-link" in c)
            or li.find("a", href=re.compile(r"/jobs/view/"))
        )
        if not a:
            continue
        href = a.get("href", "")
        url = href.split("?")[0] if href else ""
        if url.startswith("/"):
            url = f"https://www.linkedin.com{url}"
        if not url or "linkedin.com/jobs/view/" not in url or url in seen_urls:
            continue
        seen_urls.add(url)

        # Title — <h3> with class containing "title"
        title = ""
        title_el = li.find(
            lambda t: t.name in ("h3", "span") and
            any(x in (t.get("class") or []) for x in
                ("base-search-card__title", "search-card__title"))
        )
        if title_el:
            title = title_el.get_text(strip=True)

        # Company — <h4> with class containing "subtitle"; may have nested <a>
        company = ""
        company_el = li.find(
            lambda t: t.name == "h4" and
            any(x in (t.get("class") or []) for x in
                ("base-search-card__subtitle", "search-card__subtitle"))
        )
        if company_el:
            company = company_el.get_text(strip=True)

        # Location
        location = ""
        loc_el = li.find(
            lambda t: t.name == "span" and
            any(x in (t.get("class") or []) for x in
                ("job-search-card__location", "search-card__location"))
        )
        if loc_el:
            location = loc_el.get_text(strip=True)

        # Salary — LinkedIn shows it when available; multiple possible containers
        salary = ""
        for salary_cls in (
            "job-search-card__salary-info",
            "job-salary",
            "salary",
            "compensation",
        ):
            sal_el = li.find(lambda t: salary_cls in " ".join(t.get("class") or []))
            if sal_el:
                text = sal_el.get_text(strip=True)
                if text:
                    salary = text
                    break
        # Plain-text fallback: look for ₹ / $ / LPA / stipend patterns in the card
        if not salary:
            card_text = li.get_text(" ", strip=True)
            pay_m = re.search(
                r'([$₹€£]\s*[\d,]+(?:\s*[-–]\s*[$₹€£]?\s*[\d,]+)?\s*(?:LPA|K|M|per\s+(?:month|year|annum))?'
                r'|\d+(?:\.\d+)?\s*(?:LPA|lpa)\b'
                r'|(?:Stipend|Salary)[:\s]+[$₹€£]?\s*[\d,]+)',
                card_text,
            )
            if pay_m:
                salary = pay_m.group(0).strip()

        if title:
            jobs.append({
                "url":      url,
                "title":    title,
                "company":  company,
                "location": location,
                "salary":   salary,
            })

    return jobs


# ── Helpers ───────────────────────────────────────────────────────────────────

def _build_queries(keywords: list[str]) -> list[str]:
    """
    Build up to 5 search queries from the user's keyword list.

    Strategy (in priority order):
      1. Each keyword as-is (exact role title searches)
      2. Full-phrase synonym lookup ("generative ai" → "generative AI developer")
      3. Word-level synonym substitution ("python developer" → "python engineer")
      4. Combined keyword fallback ("python developer backend engineer")
    """
    seen: set[str] = set()
    queries: list[str] = []

    def _add(q: str) -> None:
        q = q.strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            queries.append(q)

    # 1. Each keyword individually (most targeted)
    for kw in keywords[:5]:
        _add(kw)

    # 2. Full-phrase synonym lookup (e.g., "generative ai" → "generative AI developer")
    for kw in keywords[:3]:
        alt = _QUERY_SYNONYMS.get(kw.lower().strip())
        if alt:
            _add(alt)

    # 3. Word-level synonym substitution within multi-word keywords
    #    e.g., "python developer" → "python engineer"; "backend engineer" → "backend developer"
    for kw in keywords[:3]:
        words = kw.lower().split()
        for i, word in enumerate(words):
            if word in _QUERY_SYNONYMS:
                syn_words = _QUERY_SYNONYMS[word].split()
                new_phrase = " ".join(words[:i] + syn_words + words[i + 1:])
                _add(new_phrase)
                break  # one substitution per keyword

    # 4. Combined fallback
    if len(keywords) >= 2:
        _add(" ".join(kw.strip() for kw in keywords[:2]))

    return queries[:5]  # cap at 5 — LinkedIn rate-limits aggressively


def _fetch_page(
    client: httpx.Client,
    query: str,
    location: str,
    exp_codes: str,
    remote_only: bool,
    start: int,
    headers: dict,
    search_days: int = 7,
    _delay: bool = True,
) -> str | None:
    """Fetch one page of LinkedIn guest results. Returns raw HTML or None."""
    params: dict[str, str] = {
        "keywords": query,
        "location": location,
        "f_TPR":    f"r{search_days * 86400}",  # e.g. 7 days = r604800
        "count":    "25",
        "start":    str(start),
    }
    if exp_codes:
        params["f_E"] = exp_codes
    if remote_only:
        params["f_WT"] = _WT_REMOTE

    for attempt in range(3):
        try:
            resp = client.get(LINKEDIN_GUEST_API, params=params, headers=headers)
            if resp.status_code == 429:
                raise RateLimitError("LinkedIn rate limit hit — will retry with backoff")
            if resp.status_code in (500, 502, 503, 504) and attempt < 2:
                if _delay:
                    time.sleep(1.5 * (attempt + 1) + random.uniform(0.2, 0.8))
                continue
            final_url = str(getattr(resp, "url", "") or "").lower()
            if "/authwall" in final_url or "/login" in final_url:
                logger.warning("LinkedIn redirected to authwall/login for query=%r", query)
                return None
            if resp.status_code != 200:
                logger.warning(
                    "LinkedIn guest API returned HTTP %d (query=%r start=%d)",
                    resp.status_code, query, start,
                )
                return None
            return resp.text
        except RateLimitError:
            raise
        except httpx.TransportError as exc:
            if attempt < 2:
                if _delay:
                    time.sleep(1.5 * (attempt + 1))
                continue
            logger.warning("LinkedIn page transport error at start=%d: %s", start, exc)
            return None
        except Exception as exc:
            logger.warning("LinkedIn page fetch error at start=%d: %s", start, exc)
            return None
    return None


def _enrich_batch(jobs: list[dict], top_n: int = 20) -> None:
    """
    Resolve ATS URLs and fetch descriptions for the top N jobs, in-place.
    Reuses google_jobs_scraper's ATS fetchers — no duplicate code.
    """
    from app.worker.google_jobs_scraper import (
        _resolve_ats_url,
        _fetch_greenhouse_description,
        _fetch_lever_description,
        _fetch_ashby_description,
    )

    def _fetch(job: dict) -> None:
        url = job.get("url", "")
        resolved = _resolve_ats_url(url) or url
        if resolved != url:
            job["apply_url"] = resolved

        desc = ""
        if "greenhouse.io" in resolved:
            desc = _fetch_greenhouse_description(resolved)
        elif "lever.co" in resolved:
            desc = _fetch_lever_description(resolved)
        elif "ashbyhq.com" in resolved:
            desc = _fetch_ashby_description(resolved)
        if desc:
            job["description"] = desc

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(_fetch, job): job for job in jobs[:top_n]}
        try:
            for future in as_completed(futures, timeout=25):
                try:
                    future.result()
                except Exception as exc:
                    logger.debug("ATS enrichment failed for one job: %s", exc)
        except TimeoutError:
            logger.warning("LinkedIn enrichment timed out; some descriptions may be missing")


def _score_job(
    job: dict,
    keywords: list[str],
    location: str | None,
    experience_levels: list[str],
    remote_preferred: bool,
) -> float:
    """
    Score a LinkedIn job using the shared infrastructure from google_jobs_scraper.
    Same scale as Google Jobs and Internshala so cross-platform ranking is consistent.
    """
    from app.worker.google_jobs_scraper import _extract_skills, _location_score
    from app.worker.job_filters import expand_keywords, level_matches_config

    score = 0.0
    title = job.get("title", "")
    description = job.get("description", "")
    combined = f"{title} {description}".lower()

    # 1. Keyword match in title + description (0–40)
    expanded = expand_keywords([k.lower() for k in keywords])
    matched = sum(1 for kw in expanded if kw in combined)
    score += min(40.0, matched * 4.0)

    # 2. Skill overlap — only meaningful when description was enriched (0–20)
    if description:
        job_skills = _extract_skills(description)
        want_skills = _extract_skills(" ".join(keywords))
        score += min(20.0, len(job_skills & want_skills) * 5.0)

    # 3. Location proximity (0/+15)
    if location:
        score += _location_score(job.get("location", ""), location)

    # 4. Remote preference (+10)
    if remote_preferred and "remote" in job.get("location", "").lower():
        score += 10.0

    # 5. Level alignment (+10 if match, −15 if mismatch)
    if experience_levels and title:
        if level_matches_config(title, experience_levels):
            score += 10.0
        else:
            score -= 15.0

    return score


# ── Public API ────────────────────────────────────────────────────────────────

def search_jobs(
    keywords: list[str],
    location: str | None = None,
    experience_levels: list[str] | None = None,
    remote_only: bool = False,
    max_results: int = 100,
    search_days: int = 7,
    enrich: bool = False,
    start_page: int = 1,
    _delay: bool = True,
) -> list[JobListing]:
    """
    Scrape LinkedIn public job search with pagination, dedup, and ranking.

    Args:
        keywords:          Search terms.
        location:          City/region string or None for anywhere.
        experience_levels: Subset of ["entry","mid","senior","lead","intern"].
        remote_only:       Set LinkedIn f_WT=2 (Remote) filter.
        max_results:       Hard cap; fetches up to 4 pages × 25 = 100 per query.
        search_days:       How many days back to search (default 7).
        enrich:            Resolve ATS URLs + fetch descriptions for top 20 results.
        _delay:            Set False in tests to skip the polite sleep.

    Returns:
        JobListings sorted by score, descending. Empty list on total failure.

    Raises:
        RateLimitError: When LinkedIn returns 429 — Celery retries with backoff.
    """
    if not keywords:
        return []

    exp_codes = ",".join(
        EXP_LEVEL_MAP[e] for e in (experience_levels or []) if e in EXP_LEVEL_MAP
    )
    queries = _build_queries(keywords)
    raw_jobs: list[dict] = []
    seen_urls: set[str] = set()

    page_offset = max(0, start_page - 1)
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        for query in queries:
            pages_needed = min(4, (max_results - len(raw_jobs) + 24) // 25)

            for page in range(pages_needed):
                if len(raw_jobs) >= max_results:
                    break

                if _delay:
                    time.sleep(random.uniform(1.5, 3.5))

                headers = chrome_headers(referer="https://www.linkedin.com/")

                html = _fetch_page(
                    client, query, location or "", exp_codes,
                    remote_only, (page_offset + page) * 25, headers,
                    search_days=search_days,
                    _delay=_delay,
                )
                if not html:
                    break

                cards = _parse_cards(html)

                new_count = 0
                for job in cards:
                    url = job.get("url", "")
                    if not url or url in seen_urls:
                        continue
                    seen_urls.add(url)
                    raw_jobs.append(job)
                    new_count += 1

                logger.debug(
                    "LinkedIn query=%r page=%d: %d cards / %d new / %d total (sample company=%r salary=%r)",
                    query, page, len(cards), new_count, len(raw_jobs),
                    cards[0].get("company") if cards else "",
                    cards[0].get("salary") if cards else "",
                )

                # Fewer than 25 results → no more pages for this query
                if len(cards) < 25:
                    break

    if not raw_jobs:
        logger.info("LinkedIn search: no results for keywords=%s location=%s", keywords, location)
        return []

    # Optional: resolve ATS URLs + fetch descriptions for top candidates
    if enrich:
        _enrich_batch(raw_jobs, top_n=min(20, len(raw_jobs)))

    # Score every job, sort descending
    for job in raw_jobs:
        job["score"] = _score_job(
            job, keywords, location,
            list(experience_levels or []), bool(remote_only),
        )
    raw_jobs.sort(key=lambda j: j["score"], reverse=True)

    logger.info(
        "LinkedIn search: found=%d returned=%d (enrich=%s)",
        len(raw_jobs), min(len(raw_jobs), max_results), enrich,
    )
    return [
        JobListing(
            url=job["url"],
            title=job.get("title", "Unknown Title"),
            company=job.get("company", "Unknown Company"),
            location=job.get("location", ""),
            salary=job.get("salary", ""),
            description=job.get("description", ""),
            score=job.get("score", 0.0),
        )
        for job in raw_jobs[:max_results]
    ]
