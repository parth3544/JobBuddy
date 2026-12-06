"""
Wellfound (formerly AngelList Talent) job scraper.

Portal: https://wellfound.com

TWO PATHS — tried in order:

  1. httpx public scrape (no auth needed):
       URL: /role/l/{role-slug}/{location-slug}
       Works from residential IPs (home, VPN). DataDome blocks datacenter IPs.
       Extracts jobs from __NEXT_DATA__ JSON or BS4 card HTML.

  2. Authenticated httpx using session credentials (optional, works from anywhere):
       Pass either:
         a) Cookie string  — full value of the Cookie: header from DevTools Network tab
            (easiest: any wellfound.com request → Request Headers → Cookie → copy)
         b) Bearer token   — Authorization header value (starts with "Bearer eyJ...")
            (Network tab → filter wellfound.com/api → Request Headers → Authorization)
       Configure in Settings → Wellfound Session.

QUERY COMBINATOR:
  Each keyword searched individually first, then combined — stops when enough results.

URL FORMAT (confirmed from user):
  https://wellfound.com/role/l/software-engineer/delhi-in
  Pattern: /role/l/{role-slug}/{location-slug}
  Fallback: /jobs?role[0]={keyword}&location[0]={location}
"""
from __future__ import annotations

import json
import logging
import random
import re
import time
from typing import NamedTuple
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from app.worker.browser_headers import chrome_headers, chrome_json_headers

logger = logging.getLogger(__name__)

_BASE        = "https://wellfound.com"
_GRAPHQL_URL = f"{_BASE}/graphql"   # real endpoint discovered from DevTools Network tab

# Persisted query — operation + hash confirmed from Network tab inspection
_OPERATION_NAME = "JobSearchResultsX"
_OPERATION_ID   = "tfe/5f366cd305b4f13cf6098df75f7ff2bb92fa42b9a74cb3a3aec7bdc69c6b051e"

# Mobile User-Agent to match how the GraphQL endpoint expects requests
# (Wellfound's app uses an Android/mobile UA; desktop UA gets different routing)
_MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36"
)


class JobListing(NamedTuple):
    url: str
    title: str
    company: str
    location: str
    salary: str = ""
    description: str = ""
    score: float = 0.0


# ── Slug helper + location map ────────────────────────────────────────────────

def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")

# Wellfound uses specific location slugs — map common names to verified 200-OK slugs
_LOCATION_SLUGS: dict[str, str] = {
    "delhi": "delhi-in",
    "new delhi": "new-delhi",
    "delhi ncr": "delhi-in",
    "ncr": "delhi-in",
    "gurgaon": "gurgaon",
    "gurugram": "gurugram",
    "noida": "noida",
    "bangalore": "bangalore",
    "bengaluru": "bangalore",
    "mumbai": "mumbai",
    "hyderabad": "hyderabad",
    "pune": "pune",
    "chennai": "india",
    "india": "india",
    "remote": "india",
    "san francisco": "san-francisco-ca",
    "new york": "new-york-city-ny",
    "london": "london-england",
}

def _wellfound_location_slug(location: str | None) -> str | None:
    if not location:
        return None
    loc_l = location.lower().strip()
    # Exact match first
    if loc_l in _LOCATION_SLUGS:
        return _LOCATION_SLUGS[loc_l]
    # Partial match
    for key, slug in _LOCATION_SLUGS.items():
        if key in loc_l:
            return slug
    # Fall back to generic slug
    return _slug(location)


# ── URL combinator ────────────────────────────────────────────────────────────

def _build_urls(keywords: list[str], location: str | None) -> list[str]:
    """
    Build prioritised Wellfound URLs — each keyword individually first.

    Confirmed URL format: /role/l/{role-slug}/{location-slug}
    e.g. /role/l/software-engineer/delhi-in

    Combinator order:
      1. /role/l/{kw-slug}/{loc-slug}          ← targeted SSR pages (200 OK)
      2. /role/{kw-slug}                       ← keyword only, broader (200 OK; /role/l/{kw} 404s)
      3. Combined pair if multi-keyword
      4. /jobs?role[0]={kw}&location[0]={loc}  ← generic fallback
    """
    combos: list[str] = []
    loc_slug = _wellfound_location_slug(location)

    for kw in keywords[:3]:
        kw_slug = _slug(kw)
        if loc_slug:
            combos.append(f"{_BASE}/role/l/{kw_slug}/{loc_slug}")
        combos.append(f"{_BASE}/role/{kw_slug}")

    # Combined pair
    if len(keywords) >= 2:
        combined_slug = _slug(" ".join(keywords[:2]))
        if loc_slug:
            combos.append(f"{_BASE}/role/l/{combined_slug}/{loc_slug}")
        combos.append(f"{_BASE}/role/{combined_slug}")

    for kw in keywords[:2]:
        params: dict = {"role[0]": kw}
        if location:
            params["location[0]"] = location
        combos.append(f"{_BASE}/jobs?{urlencode(params)}")

    # Deduplicate preserving order
    seen: set[str] = set()
    return [u for u in combos if not (u in seen or seen.add(u))]  # type: ignore


# ── HTML card extraction ──────────────────────────────────────────────────────

def _load_next_data(html: str) -> dict | None:
    """Return parsed __NEXT_DATA__ JSON, or None."""
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>([\s\S]+?)</script>', html)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:
        return None


def _extract_apollo_jobs(data: dict) -> list[dict]:
    """
    Parse JobListing entries from Wellfound's Apollo normalized cache.

    Modern Wellfound pages store startups as __ref pointers instead of inline
    objects, so the generic __NEXT_DATA__ walker cannot resolve company names.
    """
    apollo = (
        data.get("props", {})
        .get("pageProps", {})
        .get("apolloState", {})
        .get("data", {})
    )
    if not apollo:
        return []

    # Build reverse map from Startup/StartupResult -> highlightedJobListings / jobListings
    job_to_startup: dict[str, dict] = {}
    for skey, sraw in apollo.items():
        if not isinstance(sraw, dict) or not skey.startswith(("Startup:", "StartupResult:")):
            continue
        for field in ("highlightedJobListings", "jobListings"):
            refs = sraw.get(field)
            if not isinstance(refs, list):
                continue
            for item in refs:
                if isinstance(item, dict) and item.get("__ref"):
                    job_to_startup[item["__ref"]] = sraw

    jobs: list[dict] = []
    for key, raw in apollo.items():
        if not isinstance(raw, dict):
            continue
        is_job = (
            key.startswith(("JobListing:", "JobListingSearchResult:"))
            or raw.get("__typename") in ("JobListing", "JobListingSearchResult")
        )
        if not is_job:
            continue

        title = raw.get("title") or ""
        if not title:
            continue

        startup_ref = (raw.get("startup") or {}).get("__ref", "") if isinstance(raw.get("startup"), dict) else ""
        startup = (
            apollo.get(startup_ref, {})
            if startup_ref
            else job_to_startup.get(key, {})
        )
        company = startup.get("name", "") if isinstance(startup, dict) else ""
        company_slug = startup.get("slug", "") if isinstance(startup, dict) else ""

        job_id = str(raw.get("id") or "").strip()
        job_slug = str(raw.get("slug") or job_id).strip()
        if job_id and job_slug and not job_slug.startswith(f"{job_id}-") and job_slug != job_id:
            url = f"{_BASE}/jobs/{job_id}-{job_slug}"
        elif company_slug and job_slug:
            url = f"{_BASE}/{company_slug}/jobs/{job_slug}"
        else:
            url = f"{_BASE}/jobs/{job_slug}"

        salary = str(raw.get("compensation") or "").strip()
        if not salary:
            lo  = raw.get("minSalaryAmount") or 0
            hi  = raw.get("maxSalaryAmount") or 0
            cur = raw.get("salaryCurrency") or "USD"
            sym = "$" if cur == "USD" else cur + " "
            if lo and hi:
                salary = f"{sym}{int(lo):,}–{sym}{int(hi):,}"

        loc_names = raw.get("locationNames") or []
        location = ", ".join(loc_names) if isinstance(loc_names, list) else str(loc_names)
        if raw.get("remote"):
            location = ("Remote, " + location).strip(", ") if location else "Remote"

        jobs.append({
            "url": url, "title": title, "company": company,
            "location": location, "salary": salary,
            "description": str(raw.get("description") or "")[:500],
        })
    return jobs


def _extract_next_data(html: str) -> list[dict]:
    """Parse __NEXT_DATA__ JSON embedded by Next.js (legacy walker fallback)."""
    data = _load_next_data(html)
    if not data:
        return []

    jobs: list[dict] = []

    def _walk(obj: object, depth: int = 0) -> None:
        if depth > 12 or not isinstance(obj, (dict, list)):
            return
        if isinstance(obj, list):
            for item in obj:
                _walk(item, depth + 1)
            return
        has_title   = any(k in obj for k in ("title", "jobTitle", "role"))
        has_company = any(k in obj for k in ("startups", "company", "startup", "organization"))
        has_id      = any(k in obj for k in ("id", "slug", "url"))
        if has_title and (has_company or has_id):
            jobs.append(obj)
            return
        for v in obj.values():
            _walk(v, depth + 1)

    _walk(data)
    return jobs


def _parse_next_job(raw: dict) -> dict | None:
    """Normalise a __NEXT_DATA__ job dict."""
    title = raw.get("title") or raw.get("jobTitle") or raw.get("role") or ""
    if isinstance(title, dict):
        title = title.get("name") or ""

    startup = raw.get("startup") if isinstance(raw.get("startup"), dict) else {}
    if not startup.get("name") and raw.get("startups"):
        startup = (raw.get("startups") or [{}])[0]
    if isinstance(startup, dict):
        company      = startup.get("name", "")
        company_slug = startup.get("slug", "")
    else:
        company = company_slug = ""

    job_slug = raw.get("slug") or str(raw.get("id", ""))
    url      = raw.get("url") or (f"{_BASE}/{company_slug}/jobs/{job_slug}" if company_slug else f"{_BASE}/jobs/{job_slug}")
    if not url.startswith("http"):
        url = f"{_BASE}{url}"

    # Salary — newer schema exposes a pre-formatted compensation string
    salary = str(raw.get("compensation") or "").strip()
    lo  = raw.get("minSalaryAmount") or 0
    hi  = raw.get("maxSalaryAmount") or 0
    cur = raw.get("salaryCurrency") or "USD"
    sym = "$" if cur == "USD" else cur + " "
    if not salary and lo and hi:
        salary = f"{sym}{int(lo):,}–{sym}{int(hi):,}"
    eq_lo = raw.get("minEquityPercentage") or 0
    eq_hi = raw.get("maxEquityPercentage") or 0
    if eq_lo or eq_hi:
        salary = (salary + " • " if salary else "") + f"{eq_lo:.2f}%–{eq_hi:.2f}%"

    loc_names = raw.get("locationNames") or []
    location  = ", ".join(loc_names) if isinstance(loc_names, list) else str(loc_names)
    if raw.get("remote"):
        location = ("Remote, " + location).strip(", ") if location else "Remote"

    if not title or not url:
        return None
    return {
        "url": url, "title": str(title), "company": company,
        "location": location, "salary": salary,
        "description": str(raw.get("description") or "")[:500],
    }


def _extract_cards_bs4(html: str) -> list[dict]:
    """
    Parse SSR-rendered Wellfound HTML.

    Confirmed card structure:
      <div class="ml-4 flex-1">
        <div class="mb-1"><a href="/jobs/{id}-{slug}">Title</a></div>
        <div class="text-sm">
          <span>Company •</span>
          <span class="text-gray-700">work-type • City • $salary • equity% • age</span>
        </div>
      </div>
    """
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[dict] = []
    seen: set[str]   = set()

    for a in soup.find_all("a", href=re.compile(r"^/jobs/[0-9]+")):
        href  = a.get("href", "")
        url   = f"{_BASE}{href}"
        title = a.get_text(strip=True)
        if not title or url in seen:
            continue
        seen.add(url)

        company = location = salary = ""
        flex_div = a.find_parent("div", class_=lambda c: c and "flex-1" in c)
        if flex_div:
            info = flex_div.find("div", class_=lambda c: c and "text-sm" in c)
            if info:
                spans = info.find_all("span", recursive=False)
                if spans:
                    company = spans[0].get_text(strip=True).rstrip("•").strip()
                if len(spans) > 1:
                    detail = spans[1].get_text(" ", strip=True)
                    parts  = [p.strip() for p in detail.split("•")]
                    _WORK  = {"in office", "remote", "hybrid", "on-site", "onsite"}
                    _DATE  = re.compile(r"^[0-9]+\s*(day|hour|week|month|year|today|yesterday)", re.I)
                    for i, part in enumerate(parts):
                        pl = part.lower()
                        if re.search(r"\$[0-9,]+|lpa|[0-9]+k\s*[-–]", pl):
                            salary = part
                            if i + 1 < len(parts) and "%" in parts[i + 1]:
                                salary = f"{salary} • {parts[i+1].strip()}"
                        elif (not any(wt in pl for wt in _WORK) and
                              not _DATE.match(pl) and
                              "%" not in part and not location and part):
                            location = part

        jobs.append({"url": url, "title": title, "company": company,
                     "location": location, "salary": salary, "description": ""})
    return jobs


def _extract_html(html: str) -> list[dict]:
    """Try Apollo cache, legacy __NEXT_DATA__ walk, then BS4 card parsing."""
    data = _load_next_data(html)
    if data:
        parsed = _extract_apollo_jobs(data)
        if parsed:
            return parsed

    next_jobs = _extract_next_data(html)
    parsed = [j for j in (_parse_next_job(r) for r in next_jobs) if j]
    if parsed and all(j.get("company") for j in parsed):
        return parsed

    bs4_jobs = _extract_cards_bs4(html)
    if not parsed:
        return bs4_jobs

    # Merge: keep Apollo/legacy titles but fill missing company/salary from HTML cards
    by_url = {j["url"]: j for j in bs4_jobs}
    for job in parsed:
        card = by_url.get(job["url"])
        if not card:
            continue
        if not job.get("company"):
            job["company"] = card.get("company", "")
        if not job.get("salary"):
            job["salary"] = card.get("salary", "")
        if not job.get("location"):
            job["location"] = card.get("location", "")
    return parsed


# ── GraphQL API path (token required) ────────────────────────────────────────

def _graphql_search(keyword: str, location_slug: str | None, credential: str, page: int = 1) -> list[dict]:
    """
    Call Wellfound's real GraphQL endpoint using the persisted query format.

    credential is the full Cookie: header string from DevTools Network tab.
    The DataDome + cf_clearance cookies inside it must have been generated on
    the same IP as the caller (works from localhost; fails from cloud IPs).
    """
    extra = _auth_headers(credential)
    # Wellfound GraphQL uses cookie auth, not Bearer — so treat any credential as cookie
    cookie_val = extra.get("Cookie") or extra.get("Authorization", "").replace("Bearer ", "")

    headers = {
        "User-Agent":    _MOBILE_UA,
        "Accept":        "*/*",
        "Accept-Language": "en-GB,en-US;q=0.9,en;q=0.8",
        "Content-Type":  "application/json",
        "Origin":        _BASE,
        "Referer":       f"{_BASE}/jobs",
        "Cookie":        cookie_val,
        "apollographql-client-name":            "talent-web",
        "x-apollo-operation-name":              _OPERATION_NAME,
        "x-angellist-dd-client-referrer-resource": "/jobs",
        "x-requested-with":                     "XMLHttpRequest",
        "Sec-CH-UA":         '"Chromium";v="148", "Google Chrome";v="148", "Not/A)Brand";v="99"',
        "Sec-CH-UA-Mobile":  "?1",
        "Sec-CH-UA-Platform": '"Android"',
    }

    variables: dict = {"query": keyword, "page": page}
    if location_slug:
        variables["locationSlug"] = location_slug

    payload = {
        "operationName": _OPERATION_NAME,
        "variables":     variables,
        "extensions":    {"operationId": _OPERATION_ID},
    }

    try:
        resp = httpx.post(_GRAPHQL_URL, json=payload, headers=headers, timeout=20.0)
    except Exception as exc:
        logger.warning("Wellfound GraphQL failed for %r: %s", keyword, exc)
        return []

    if resp.status_code == 403:
        logger.warning(
            "Wellfound: 403 — DataDome/Cloudflare rejected cookies. "
            "The cookies are IP-specific: they must come from the same IP as your browser. "
            "If running Docker locally, try network_mode: host in docker-compose.yml."
        )
        return []
    if resp.status_code != 200:
        logger.warning("Wellfound GraphQL: HTTP %d for %r", resp.status_code, keyword)
        return []

    try:
        data = resp.json()
    except Exception:
        return []

    # The real response schema — discovered from the JobSearchResultsX operation
    gql_data   = data.get("data") or {}
    # Try multiple possible response shapes
    jobs_node  = (
        gql_data.get("jobSearchResultsX") or
        gql_data.get("jobListings") or
        gql_data.get("jobSearch") or
        {}
    )
    if isinstance(jobs_node, dict):
        results = jobs_node.get("data") or jobs_node.get("jobs") or jobs_node.get("results") or []
    elif isinstance(jobs_node, list):
        results = jobs_node
    else:
        results = []

    logger.debug("Wellfound GraphQL raw response keys: %s", list(gql_data.keys()))
    return results


def _normalise_graphql(raw: dict) -> dict | None:
    startup      = (raw.get("startups") or [{}])[0]
    company      = startup.get("name", "") if isinstance(startup, dict) else ""
    company_slug = startup.get("slug", "") if isinstance(startup, dict) else ""
    job_slug     = raw.get("slug") or str(raw.get("id", ""))
    url          = (f"{_BASE}/{company_slug}/jobs/{job_slug}" if company_slug
                    else f"{_BASE}/jobs/{job_slug}")

    lo  = raw.get("minSalaryAmount") or 0
    hi  = raw.get("maxSalaryAmount") or 0
    cur = raw.get("salaryCurrency") or "USD"
    sym = "$" if cur == "USD" else cur + " "
    salary = f"{sym}{int(lo):,}–{sym}{int(hi):,}" if lo and hi else ""
    eq_lo  = raw.get("minEquityPercentage") or 0
    eq_hi  = raw.get("maxEquityPercentage") or 0
    if eq_lo or eq_hi:
        salary = (salary + " • " if salary else "") + f"{eq_lo:.2f}%–{eq_hi:.2f}%"

    locs     = raw.get("locationNames") or []
    location = ", ".join(locs) if isinstance(locs, list) else str(locs)
    if raw.get("remote"):
        location = ("Remote, " + location).strip(", ") if location else "Remote"

    title = raw.get("title", "")
    if not title or not url:
        return None
    return {
        "url": url, "title": title, "company": company,
        "location": location, "salary": salary,
        "description": str(raw.get("description") or "")[:500],
    }


# ── Credential helper ────────────────────────────────────────────────────────

def _auth_headers(credential: str | None) -> dict[str, str]:
    """
    Build auth headers from either a Cookie string or a Bearer token.

    Detects the type automatically:
      - If it starts with "Bearer " or looks like a JWT → Authorization header
      - Otherwise → Cookie header (full Cookie: value from DevTools Network tab)
    """
    if not credential:
        return {}
    cred = credential.strip()
    is_bearer = cred.startswith("Bearer ") or (
        cred.startswith("eyJ") and "." in cred and len(cred) > 100
    )
    if is_bearer:
        token = cred if cred.startswith("Bearer ") else f"Bearer {cred}"
        return {"Authorization": token}
    else:
        # Treat as raw Cookie header string
        return {"Cookie": cred}


# ── Scoring ───────────────────────────────────────────────────────────────────

def _score_job(job: dict, keywords: list[str], location: str | None,
               experience_levels: list[str], remote_preferred: bool) -> float:
    from app.worker.google_jobs_scraper import _location_score
    from app.worker.job_filters import expand_keywords, level_matches_config

    combined = f"{job.get('title','')} {job.get('description','')}".lower()
    expanded = expand_keywords([k.lower() for k in keywords])
    score    = min(40.0, sum(1 for kw in expanded if kw in combined) * 4.0)

    if location:
        score += _location_score(job.get("location", ""), location)
    if remote_preferred and "remote" in job.get("location", "").lower():
        score += 10.0
    if job.get("salary"):
        score += 5.0
    if experience_levels and job.get("title"):
        if level_matches_config(job["title"], experience_levels):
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
    bearer_token: str | None = None,
    start_page: int = 1,
    _delay: bool = True,
) -> list[JobListing]:
    """
    Search Wellfound jobs.

    PATH 1: httpx with optional auth → /role/l/{slug}/{loc} URLs.
      Without credentials: works from residential IPs, blocked on datacenter IPs.
      With credentials (cookie or Bearer): works from anywhere.

    PATH 2: GraphQL API → /api/v1/graphql with Bearer token.
      Only used when credential is a Bearer token and path 1 gave no results.

    Credential (optional) — set in Settings → Wellfound Session:
      Option A: Cookie string  — paste the full Cookie: header from DevTools Network tab
                (any wellfound.com request → Request Headers → Cookie → copy all)
      Option B: Bearer token   — paste the Authorization header value (Bearer eyJ...)

    Args:
        keywords:          Search terms (each searched individually).
        location:          City/region for URL construction and scoring.
        max_results:       Hard cap on results.
        experience_levels: For score adjustment.
        remote_preferred:  Boost remote listings.
        bearer_token:      Optional credential (cookie string OR Bearer token).
        _delay:            Set False in tests.
    """
    if not keywords:
        return []

    if _delay:
        time.sleep(random.uniform(1.0, 2.0))

    raw_jobs: list[dict] = []
    seen_urls: set[str]  = set()
    extra_headers         = _auth_headers(bearer_token)
    is_bearer_cred        = bool(extra_headers.get("Authorization"))
    used_graphql          = False

    # ── Path 1: httpx scrape (public or authenticated) ────────────────────────
    urls = _build_urls(keywords, location)
    if start_page > 1:
        urls = [
            f"{u}{'&' if '?' in u else '?'}page={start_page}"
            for u in urls
        ]
    for url in urls:
        if len(raw_jobs) >= max_results:
            break
        logger.info("Wellfound httpx: %s", url)
        try:
            headers = {**chrome_headers(referer=f"{_BASE}/jobs"), **extra_headers}
            resp = httpx.get(url, headers=headers, timeout=20.0, follow_redirects=True)
        except Exception as exc:
            logger.warning("Wellfound httpx error for %s: %s", url, exc)
            continue

        is_blocked = (
            resp.status_code in (403, 429, 503) or
            (len(resp.text) < 5000 and "__NEXT_DATA__" not in resp.text) or
            ("captcha" in resp.text.lower() and "__NEXT_DATA__" not in resp.text)
        )
        if is_blocked:
            logger.info(
                "Wellfound: blocked on %s (HTTP %d, size %d) — trying next URL.",
                url, resp.status_code, len(resp.text),
            )
            continue

        cards = _extract_html(resp.text)
        logger.info("Wellfound httpx %s → %d cards", url, len(cards))
        new = 0
        for job in cards:
            if job["url"] not in seen_urls:
                seen_urls.add(job["url"])
                raw_jobs.append(job)
                new += 1
        if new == 0 and cards:
            break

    # ── Path 2: GraphQL API (cookie string required) ─────────────────────────
    # Works when cookies were generated on the same IP as the caller.
    # Fails from cloud/datacenter IPs because cf_clearance + datadome are IP-bound.
    if len(raw_jobs) < max_results and bearer_token:
        used_graphql = True
        loc_slug = _wellfound_location_slug(location)
        combos = keywords[:3] + ([" ".join(keywords[:2])] if len(keywords) >= 2 else [])
        for kw in combos:
            if len(raw_jobs) >= max_results:
                break
            logger.info("Wellfound GraphQL: kw=%r loc_slug=%r page=%d", kw, loc_slug, max(1, start_page))
            listings = _graphql_search(kw, loc_slug, bearer_token, page=max(1, start_page))
            logger.info("Wellfound GraphQL %r → %d raw items", kw, len(listings))
            new = 0
            for raw in listings:
                job = _normalise_graphql(raw)
                if job and job["url"] not in seen_urls:
                    seen_urls.add(job["url"])
                    raw_jobs.append(job)
                    new += 1
            if new == 0 and listings:
                break

    if not raw_jobs:
        logger.info("Wellfound: no results for keywords=%s location=%s (graphql_tried=%s)",
                    keywords, location, is_bearer_cred)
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
        )
        for j in raw_jobs[:max_results]
    ]
    logger.info("Wellfound: returning %d jobs (path=%s)", len(results),
                "graphql" if used_graphql else "httpx")
    return results
