"""
Google Jobs scraper.

Extraction strategy (most → least reliable):
  1. SerpAPI Google Jobs endpoint      — structured JSON, BYOK
  2. JSON-LD JobPosting schema          — stable, embedded by Google
  3. Embedded JS data blobs             — `window.__hjBootstrap` / JSDATA
  4. DOM card extraction                — fragile but works as last resort

Multi-query: _build_queries() generates up to 4 search variants (location, tech
synonyms, experience level, remote). All variants run — SerpAPI calls them in
sequence; Playwright reuses a single browser instance across all queries to avoid
paying the ~3s startup cost per query.

Scoring: _score_job() weights keyword match in title, skill overlap in description,
experience-year alignment (extracted via regex from description text), location
proximity (city clusters), remote preference, and posting freshness.

Enrichment (opt-in, enrich=True): fetches full job descriptions from the Greenhouse
and Lever public APIs for the top-scored listings in parallel, re-scoring after
enrichment so the final ranking reflects full JD content.

ATS URL resolution: follows HTTP redirects on aggregator links (ZipRecruiter,
Talent.com, etc.) to surface canonical Greenhouse/Lever/Ashby/Workday URLs.

Deduplication: URL exact-match + title/company/location fingerprint (88% similarity).
"""
from __future__ import annotations

import asyncio
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from functools import lru_cache
from typing import NamedTuple
from urllib.parse import quote_plus

import httpx

from app.worker.browser_headers import chrome_headers, chrome_json_headers

logger = logging.getLogger(__name__)


# ── Tech skill synonyms for query generation ──────────────────────────────────
# Maps a canonical keyword → alternative phrasings common in job titles.
# Separate from job_filters._ROLE_SYNONYMS which is for post-scrape title matching.
_TECH_QUERY_SYNONYMS: dict[str, list[str]] = {
    "php":        ["laravel developer", "symfony developer", "php backend engineer"],
    "react":      ["reactjs developer", "frontend engineer react", "react typescript developer"],
    "node":       ["nodejs developer", "node.js engineer", "express js developer"],
    "python":     ["django developer", "fastapi developer", "python backend engineer"],
    "java":       ["spring boot developer", "java backend engineer", "java microservices developer"],
    "javascript": ["typescript developer", "js developer", "frontend javascript engineer"],
    "magento":    ["magento2 developer", "magento ecommerce developer", "magento php developer"],
    "golang":     ["go developer", "golang engineer", "go backend developer"],
    "ruby":       ["rails developer", "ruby on rails developer", "ruby backend engineer"],
    "dotnet":     [".net developer", "c# developer", "asp.net developer"],
    "ios":        ["swift developer", "ios engineer", "swiftui developer"],
    "android":    ["kotlin developer", "android engineer", "android kotlin developer"],
    "flutter":    ["dart developer", "flutter mobile developer", "flutter engineer"],
    "typescript": ["ts developer", "typescript react developer", "typescript node developer"],
    "kubernetes": ["k8s engineer", "devops kubernetes", "platform engineer"],
    "aws":        ["cloud engineer aws", "aws solutions architect", "cloud developer"],
}

# Tech skills recognized in job descriptions for scoring (not query generation)
_TECH_SKILLS = frozenset({
    "php", "python", "java", "javascript", "typescript", "golang", "go", "ruby",
    "rust", "scala", "kotlin", "swift", "dart", "c++", "c#",
    "react", "vue", "angular", "svelte", "nextjs",
    "node", "nodejs", "django", "fastapi", "flask", "spring", "rails",
    "laravel", "symfony", "magento", "wordpress",
    "aws", "azure", "gcp", "docker", "kubernetes", "terraform",
    "mysql", "postgresql", "mongodb", "redis", "elasticsearch",
    "graphql", "rest", "grpc",
    "pytorch", "tensorflow", "machine learning", "deep learning", "nlp",
    "android", "ios", "flutter", "react native",
})


def _build_skill_pattern(skill: str) -> re.Pattern[str]:
    """
    Word-boundary-aware regex for a skill keyword.

    Plain substring matching causes false positives: "go" matches "good",
    "r" matches "work". \b handles word chars cleanly; skills that start or
    end with non-word chars (e.g. "c++", "c#") need lookarounds instead.
    """
    escaped = re.escape(skill)
    prefix = r'\b' if skill[0].isalnum() or skill[0] == '_' else r'(?<!\w)'
    suffix = r'\b' if skill[-1].isalnum() or skill[-1] == '_' else r'(?!\w)'
    return re.compile(prefix + escaped + suffix, re.IGNORECASE)


# Precompiled once at import time — avoids rebuilding patterns on every call
_TECH_SKILL_PATTERNS: dict[str, re.Pattern[str]] = {
    skill: _build_skill_pattern(skill) for skill in _TECH_SKILLS
}

_REMOTE_TERMS = frozenset({
    "remote", "work from home", "wfh", "distributed", "anywhere", "hybrid",
})
_SENIOR_TERMS = frozenset({
    "senior", "lead", "staff", "principal", "architect", "head", "director", "vp",
})
_JUNIOR_TERMS = frozenset({
    "intern", "associate", "junior", "jr", "graduate", "entry level",
    "fresher", "trainee", "new grad", "entry-level",
})

# Matches "3+ years experience", "3-5 yrs exp", "5+ YOE", "minimum 2 years exp"
_EXP_RE = re.compile(
    r'(\d+)\+?\s*(?:[-–to]\s*\d+)?\s*'
    r'(?:(?:years?|yrs?)\s*(?:of\s+)?(?:experience|exp)\b|YOE\b)',
    re.IGNORECASE,
)

# ── Metro-area city clusters for location proximity scoring ───────────────────
# Covers common sub-areas that are geographically equivalent for job-seeking.
# "Hinjewadi" and "Pune" belong to the same cluster → same +8 proximity score.
_CITY_CLUSTERS: dict[str, frozenset[str]] = {
    "pune":          frozenset({"pune", "pimpri", "chinchwad", "hinjewadi", "baner",
                                "wakad", "pcmc", "kharadi", "viman nagar", "hadapsar"}),
    "mumbai":        frozenset({"mumbai", "navi mumbai", "thane", "bandra", "andheri",
                                "powai", "malad", "borivali", "lower parel"}),
    "bangalore":     frozenset({"bangalore", "bengaluru", "whitefield", "electronic city",
                                "koramangala", "indiranagar", "marathahalli", "btm layout"}),
    "hyderabad":     frozenset({"hyderabad", "secunderabad", "cyberabad", "hitec city",
                                "madhapur", "gachibowli", "kondapur"}),
    "delhi":         frozenset({"delhi", "ncr", "gurgaon", "gurugram", "noida",
                                "faridabad", "ghaziabad", "greater noida", "dwarka"}),
    "chennai":       frozenset({"chennai", "madras", "sholinganallur", "velachery",
                                "porur", "ambattur", "perungudi"}),
    "kolkata":       frozenset({"kolkata", "calcutta", "salt lake", "rajarhat", "new town"}),
    "london":        frozenset({"london", "city of london", "canary wharf",
                                "shoreditch", "hackney", "east london"}),
    "new york":      frozenset({"new york", "nyc", "manhattan", "brooklyn",
                                "jersey city", "hoboken", "queens"}),
    "san francisco": frozenset({"san francisco", "sf", "bay area", "palo alto",
                                "mountain view", "sunnyvale", "santa clara",
                                "san jose", "menlo park", "redwood city"}),
    "seattle":       frozenset({"seattle", "bellevue", "redmond", "kirkland", "issaquah"}),
    "boston":        frozenset({"boston", "cambridge", "somerville", "waltham", "newton"}),
}


def _get_city_cluster(location: str) -> str | None:
    """Return the metro cluster key if the location belongs to a known area."""
    loc = location.lower()
    for cluster, cities in _CITY_CLUSTERS.items():
        if any(city in loc for city in cities):
            return cluster
    return None


class JobListing(NamedTuple):
    url: str
    title: str
    company: str
    location: str
    salary: str = ""
    description: str = ""
    posted_at: str = ""     # e.g. "2 hours ago", "today", "3 days ago"
    score: float = 0.0      # higher = more relevant; used to rank before queue insertion
    remote: bool = False


# ── Query generation ──────────────────────────────────────────────────────────

def _build_queries(
    keywords: list[str],
    location: str | None,
    experience_levels: list[str] | None,
    remote_preferred: bool,
) -> list[str]:
    """
    Build a search query matrix — each keyword searched individually first.

    COMBINATOR (up to 4 queries):
      1. Each keyword individually + location  ← one focused search per role
      2. Tech synonym of first keyword         ← broadens without drifting
      3. Combined all keywords + location      ← fallback if individual misses
      4. Remote / level hint variant           ← preference-aware slot

    Searching "python developer" and "backend engineer" as separate queries
    recovers more jobs than "python developer backend engineer" (which Google
    treats as a required phrase and misses roles that only mention one term).
    """
    seen: set[str]    = set()
    queries: list[str] = []
    loc_suffix = f" {location}" if location else ""

    # 1. Each keyword individually + location
    for kw in keywords[:3]:
        clean_query = re.sub(r'<[^>]+>', '', kw).strip()
        q = f"{clean_query} jobs{loc_suffix}"
        if q not in seen:
            seen.add(q)
            queries.append(q)

    # 2. Tech synonym of the first keyword (one slot)
    if keywords and len(queries) < 4:
        kw0_l = keywords[0].lower()
        for key, alts in _TECH_QUERY_SYNONYMS.items():
            if re.search(r'\b' + re.escape(key) + r'\b', kw0_l):
                for alt in alts[:1]:
                    rest = " ".join(k for k in keywords[1:2])
                    q = f"{alt} {rest} jobs{loc_suffix}".strip()
                    if q not in seen:
                        seen.add(q)
                        queries.append(q)
                break

    # 3. Combined (all keywords together) — broader fallback
    if len(keywords) >= 2 and len(queries) < 4:
        kw_str = " ".join(keywords)
        q = f"{kw_str} jobs{loc_suffix}"
        if q not in seen:
            seen.add(q)
            queries.append(q)

    # 4. Remote / level hint
    if len(queries) < 4:
        kw0 = keywords[0] if keywords else ""
        if remote_preferred and "remote" not in kw0.lower():
            q = f"{kw0} remote jobs{loc_suffix}"
            if q not in seen:
                seen.add(q)
                queries.append(q)
        elif experience_levels and any(lv in ("entry", "junior", "intern") for lv in experience_levels):
            level_term = "intern" if "intern" in experience_levels else "junior"
            q = f"{level_term} {kw0} jobs{loc_suffix}"
            if q not in seen:
                seen.add(q)
                queries.append(q)

    return queries[:4]


# ── Posting age helpers ───────────────────────────────────────────────────────

_AGE_RE = re.compile(
    r'(\d+)\s+(hour|hr|day|week|month|year)s?\s+ago'
    r'|just\s+now|today|yesterday',
    re.IGNORECASE,
)


def _parse_posted_at(raw: str) -> str:
    """Normalize a relative age string to a canonical form."""
    if not raw:
        return ""
    raw = raw.strip()
    m = _AGE_RE.search(raw)
    if not m:
        return raw
    text = m.group(0).lower()
    if "just now" in text or text == "today":
        return "today"
    if text == "yesterday":
        return "1 day ago"
    return text


def _date_to_posted_at(iso_date: str) -> str:
    """Convert an ISO date string (from JSON-LD datePosted) to a relative age."""
    if not iso_date:
        return ""
    try:
        d = date.fromisoformat(iso_date[:10])
        delta = (date.today() - d).days
        if delta == 0:
            return "today"
        if delta == 1:
            return "1 day ago"
        if delta < 30:
            return f"{delta} days ago"
        return ""
    except Exception:
        return ""


def _freshness_score(posted_at: str) -> float:
    """Convert posting age to a score delta. Fresher listings convert better."""
    if not posted_at:
        return 0.0
    p = posted_at.lower()
    if p == "today" or "hour" in p or "just now" in p:
        return 15.0
    m = re.search(r'(\d+)\s+day', p)
    if m:
        days = int(m.group(1))
        if days <= 1:
            return 10.0
        if days <= 7:
            return 5.0
        if days <= 30:
            return 0.0
        return -10.0
    m = re.search(r'(\d+)\s+week', p)
    if m:
        return 5.0 if int(m.group(1)) <= 1 else -5.0
    if "month" in p:
        return -10.0
    return 0.0


# ── Skill + experience extraction ─────────────────────────────────────────────

def _extract_skills(text: str) -> set[str]:
    """Return tech skill keywords found in text using word-boundary matching."""
    return {skill for skill, pat in _TECH_SKILL_PATTERNS.items() if pat.search(text)}


def _extract_min_years(text: str) -> int | None:
    """Return the minimum years of experience mentioned in text, or None."""
    m = _EXP_RE.search(text)
    return int(m.group(1)) if m else None


# ── Relevance scoring ─────────────────────────────────────────────────────────

def _location_score(job_location: str, user_location: str | None) -> float:
    """
    Score how closely the job's location matches the user's preferred location.

    City-level match (+15): user said "Pune" and job is "Pune, Maharashtra".
    Partial match (+10): job city appears in user location string.
    Metro-area cluster (+8): same metro — "Hinjewadi" when user wants "Pune".
    No match (0): different metro areas or location unknown.

    Remote handling is separate (_detect_remote / remote_preferred) and independent.
    """
    if not user_location or not job_location:
        return 0.0
    job_loc = job_location.lower()
    user_city = user_location.lower().split(",")[0].strip()
    job_city = job_loc.split(",")[0].strip()

    if user_city and user_city in job_loc:
        return 15.0
    if job_city and job_city in user_location.lower():
        return 10.0

    # Metro-area proximity — covers sub-cities not in the base string match
    user_cluster = _get_city_cluster(user_location)
    job_cluster = _get_city_cluster(job_location)
    if user_cluster and job_cluster and user_cluster == job_cluster:
        return 8.0

    return 0.0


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
    experience_levels: list[str] | None,
    remote_preferred: bool,
    location: str | None = None,
) -> float:
    """
    Relevance score for a raw job dict. Higher = more relevant.

    Components:
      title keyword match       (0–40)        — rewards each matched keyword, capped
      description skill match   (0–20)        — overlap between user's tech keywords
                                                and skills extracted from description
      experience years          (−15/+10)     — minimum years required, from description
      title seniority           (−30/+20)     — seniority words in the title
      remote match              (+15)         — when user prefers remote and job is remote
      location match            (0/+8/+10/+15)— city-level or metro-cluster match
      posting freshness         (−10/+15)     — recency bonus
    """
    title = (job.get("title") or "").lower()
    description = (job.get("description") or "").lower()
    score = 0.0

    # 1. Title keyword match
    kw_lower = [k.lower() for k in keywords]
    title_hits = sum(1 for k in kw_lower if k in title)
    score += min(title_hits * 15.0, 40.0)

    # 2. Description skill overlap — catches "Backend Engineer" listings that
    #    list "PHP, Magento, MySQL" in the description but not the title
    user_skills = _extract_skills(" ".join(keywords))
    if user_skills and description:
        desc_skills = _extract_skills(description)
        score += min(len(user_skills & desc_skills) * 5.0, 20.0)

    # 3. Experience years from description text — many titles are just "Engineer"
    #    but the body says "5+ years required"
    years_req = _extract_min_years(description)
    if years_req is not None and experience_levels:
        wants_junior = any(lv in ("entry", "junior", "intern") for lv in experience_levels)
        if wants_junior:
            score -= 15.0 if years_req > 3 else 0.0
            score += 10.0 if years_req <= 2 else 0.0

    # 4. Title seniority alignment
    if experience_levels:
        wants_junior = any(lv in ("entry", "junior", "intern") for lv in experience_levels)
        wants_senior = any(lv in ("senior", "lead") for lv in experience_levels)
        is_senior = any(t in title for t in _SENIOR_TERMS)
        is_junior = any(t in title for t in _JUNIOR_TERMS)

        if wants_junior and is_senior:
            score -= 30.0
        elif wants_junior and is_junior:
            score += 20.0
        elif wants_senior and is_junior:
            score -= 20.0
        elif wants_senior and is_senior:
            score += 20.0

    # 5. Remote preference
    if remote_preferred and _detect_remote(job):
        score += 15.0

    # 6. Location match (city-level + metro-cluster)
    score += _location_score(job.get("location") or "", location)

    # 7. Posting freshness
    score += _freshness_score(_parse_posted_at(job.get("posted_at") or ""))

    return score


# ── ATS URL resolution ────────────────────────────────────────────────────────

_ATS_DOMAINS = frozenset({
    "greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com",
    "smartrecruiters.com", "jobvite.com", "icims.com", "taleo.net",
    "successfactors.com", "bamboohr.com", "recruitee.com", "workable.com",
})

_SKIP_RESOLVE = ("google.com/search", "google.com/about", "linkedin.com/jobs")


@lru_cache(maxsize=5000)
def _resolve_ats_url(url: str) -> str:
    """
    Follow HTTP redirects to surface the canonical ATS apply URL.

    Many Google Jobs results link to ZipRecruiter, Talent.com, or Indeed, which
    redirect to the real company ATS (Greenhouse, Lever, Workday, etc.). A HEAD
    request with redirect-following is cheap and usually resolves the full chain;
    when servers reject HEAD (405/403/501) or don't redirect on HEAD, fall back
    to a lightweight streaming GET that closes as soon as headers arrive.
    """
    if not url:
        return url
    if any(d in url for d in _ATS_DOMAINS):
        return url
    if any(p in url for p in _SKIP_RESOLVE):
        return url
    headers = chrome_headers()
    try:
        resp = httpx.head(url, timeout=4.0, follow_redirects=True, headers=headers)
        resolved = str(resp.url)
        if resolved != url and resp.status_code < 400:
            return resolved
        if resp.status_code in (403, 405, 501) or resolved == url:
            with httpx.stream("GET", url, timeout=5.0, follow_redirects=True, headers=headers) as get_resp:
                get_resolved = str(get_resp.url)
                if get_resolved and get_resolved != url:
                    return get_resolved
        return resolved if resolved != url else url
    except Exception:
        return url


# ── Full description enrichment (Greenhouse + Lever public APIs) ──────────────

def _fetch_greenhouse_description(url: str) -> str:
    """
    Fetch the full job description from the Greenhouse public board API.
    Returns empty string if the URL pattern doesn't match or the request fails.
    """
    m = re.search(r'greenhouse\.io/([^/?#]+)/jobs/(\d+)', url)
    if not m:
        return ""
    company, job_id = m.group(1), m.group(2)
    try:
        resp = httpx.get(
            f"https://boards-api.greenhouse.io/v1/boards/{company}/jobs/{job_id}",
            timeout=10.0,
        )
        if resp.status_code == 200:
            content = resp.json().get("content") or ""
            text = re.sub(r'<[^>]+>', ' ', content)
            return re.sub(r'\s+', ' ', text).strip()[:3000]
    except Exception:
        pass
    return ""


def _fetch_lever_description(url: str) -> str:
    """
    Fetch the full job description from the Lever public postings API.
    Returns empty string if the URL pattern doesn't match or the request fails.
    """
    m = re.search(r'lever\.co/([^/?#]+)/([a-f0-9-]{36})', url)
    if not m:
        return ""
    company, posting_id = m.group(1), m.group(2)
    try:
        resp = httpx.get(
            f"https://api.lever.co/v0/postings/{company}/{posting_id}",
            timeout=10.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            parts: list[str] = []
            for lst in (data.get("lists") or []):
                parts.append(lst.get("text", ""))
                for item in lst.get("content") or []:
                    parts.append(item.get("text", ""))
            additional = re.sub(r'<[^>]+>', ' ', data.get("additional") or "")
            parts.append(additional)
            return re.sub(r'\s+', ' ', " ".join(parts)).strip()[:3000]
    except Exception:
        pass
    return ""


def _fetch_ashby_description(url: str) -> str:
    """
    Fetch the full job description from the Ashby public job board API.
    Returns empty string if the URL pattern doesn't match or the request fails.

    Ashby URL patterns: jobs.ashbyhq.com/{company}/{uuid} or ashbyhq.com/{company}/{uuid}
    API: api.ashbyhq.com/posting-api/job-board/{company}/posting/{uuid}
    """
    m = re.search(r'ashbyhq\.com/([^/?#]+)/(?:job/)?([a-f0-9-]{36})', url)
    if not m:
        return ""
    company, job_id = m.group(1), m.group(2)
    try:
        resp = httpx.get(
            f"https://api.ashbyhq.com/posting-api/job-board/{company}/posting/{job_id}",
            timeout=10.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            html = data.get("descriptionHtml") or data.get("description") or ""
            text = re.sub(r'<[^>]+>', ' ', html)
            return re.sub(r'\s+', ' ', text).strip()[:3000]
    except Exception:
        pass
    return ""


def _enrich_with_full_descriptions(raw: list[dict], max_enrich: int = 15) -> None:
    """
    Fetch full job descriptions for the top-scored listings in parallel.

    Only enriches jobs on Greenhouse or Lever — both have public JSON APIs that
    return clean structured data without auth. Other ATS systems are skipped to
    avoid fragile arbitrary-HTML scraping.

    Mutates job dicts in place. Failures are silently ignored — the listing keeps
    its original snippet. Capped at max_enrich to bound total latency (~25s max).
    """
    candidates = sorted(
        (j for j in raw if j.get("url")),
        key=lambda j: j.get("_score", 0.0),
        reverse=True,
    )[:max_enrich]

    def _fetch(job: dict) -> None:
        url = job.get("url") or ""
        if "greenhouse.io" in url:
            desc = _fetch_greenhouse_description(url)
        elif "lever.co" in url:
            desc = _fetch_lever_description(url)
        elif "ashbyhq.com" in url:
            desc = _fetch_ashby_description(url)
        else:
            return
        if desc:
            job["description"] = desc

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(_fetch, job): job for job in candidates}
        try:
            for future in as_completed(futures, timeout=25):
                try:
                    future.result()
                except Exception:
                    pass
        except TimeoutError:
            logger.warning("Job enrichment timed out; some descriptions may be truncated")


# ── SerpAPI (preferred when key is available) ─────────────────────────────────

def _serpapi_search(
    query: str,
    location: str | None,
    api_key: str,
    num: int,
    search_days: int = 7,
    start_offset: int = 0,
) -> list[dict]:
    """Run one SerpAPI Google Jobs query, paginating until `num` results are collected."""
    jobs: list[dict] = []
    pages = max(1, (num + 9) // 10)
    for page in range(pages):
        params = {
            "engine": "google_jobs",
            "q": query,
            "location": location or "",
            "hl": "en",
            "api_key": api_key,
            "chips": _days_to_chips(search_days),
        }
        offset = max(0, start_offset) + page * 10
        if offset > 0:
            params["start"] = offset
        try:
            resp = httpx.get(
                "https://serpapi.com/search",
                params=params,
                timeout=30.0,
                follow_redirects=True,
            )
            resp.raise_for_status()
        except Exception as exc:
            logger.warning("SerpAPI page %d failed: %s", page, exc)
            break
        page_jobs = resp.json().get("jobs_results", [])
        if not page_jobs:
            break
        for j in page_jobs:
            ext = j.get("detected_extensions") or {}
            salary = ext.get("salary") or ext.get("salary_info") or ""
            posted_at = _parse_posted_at(ext.get("posted_at") or "")
            apply_url = next(
                (lnk["link"] for lnk in (j.get("apply_options") or []) if lnk.get("link")),
                next(
                    (lnk["link"] for lnk in (j.get("related_links") or []) if lnk.get("link")),
                    "",
                ),
            )
            jobs.append({
                "title":       j.get("title", ""),
                "company":     j.get("company_name", ""),
                "location":    j.get("location", ""),
                "salary":      str(salary) if salary else "",
                "url":         apply_url,
                "description": (j.get("description") or "")[:300],
                "posted_at":   posted_at,
            })
        if len(jobs) >= num:
            break
    return jobs


# ── Playwright helpers ────────────────────────────────────────────────────────

def _location_to_gl(location: str | None) -> str:
    """Best-effort country code from a location string for Google's gl= param."""
    if not location:
        return "us"
    loc = location.lower()
    mapping = {
        "india": "in", "canada": "ca", "uk": "gb", "united kingdom": "gb",
        "australia": "au", "germany": "de", "france": "fr", "singapore": "sg",
        "netherlands": "nl", "ireland": "ie", "new zealand": "nz",
    }
    for name, code in mapping.items():
        if name in loc:
            return code
    return "us"


async def _extract_page_jobs(page, num: int) -> list[dict]:
    """
    Extract job listings from an already-loaded Google Jobs page.

    Tries strategies in order: JSON-LD → JS blobs → DOM cards.
    Also handles scroll-triggered lazy loading and "More jobs" pagination.
    """
    jobs: list[dict] = []

    # Scroll to trigger lazy-loading of job cards
    for _ in range(4):
        await page.evaluate("window.scrollBy(0, 600)")
        await page.wait_for_timeout(800)

    # Try to reveal hidden listings via known selectors, then text-based fallback.
    # Google changes class names frequently so we try several approaches.
    clicked = False
    for selector in ['[jsname="aaGVec"]', 'g-more-link a', '[aria-label*="more jobs" i]']:
        try:
            btn = await page.query_selector(selector)
            if btn:
                await btn.click()
                clicked = True
                logger.info("Google Jobs: 'More jobs' clicked via selector %s", selector)
                break
        except Exception:
            pass
    if not clicked:
        # JS text-match fallback — resilient to class name churn
        try:
            found = await page.evaluate("""
                () => {
                    const btn = Array.from(document.querySelectorAll('a, button'))
                        .find(el => /more jobs|show more|next page/i.test(el.textContent));
                    if (btn) { btn.click(); return true; }
                    return false;
                }
            """)
            if found:
                logger.info("Google Jobs: 'More jobs' clicked via text match")
        except Exception:
            pass

    # Always wait after the click attempt — the button may or may not have fired
    await page.wait_for_timeout(2000)
    for _ in range(2):
        await page.evaluate("window.scrollBy(0, 600)")
        await page.wait_for_timeout(600)

    # ── Strategy 1: JSON-LD JobPosting schema ─────────────────────────────────
    json_ld = await page.evaluate("""
        () => {
            const out = [];
            document.querySelectorAll('script[type="application/ld+json"]').forEach(s => {
                try {
                    const d = JSON.parse(s.textContent);
                    const items = Array.isArray(d) ? d : [d];
                    items.forEach(item => {
                        if (item['@type'] === 'JobPosting') out.push(item);
                        (item.itemListElement || []).forEach(el => {
                            if ((el.item || {})['@type'] === 'JobPosting') out.push(el.item);
                        });
                    });
                } catch(e) {}
            });
            return out;
        }
    """)
    for j in json_ld[:num]:
        org_raw = j.get("hiringOrganization")
        if isinstance(org_raw, list):
            org_raw = org_raw[0] if org_raw else {}
        org_name = (
            org_raw.get("name", "") if isinstance(org_raw, dict)
            else str(org_raw or "")
        )

        loc_raw = j.get("jobLocation")
        if isinstance(loc_raw, list):
            loc_raw = loc_raw[0] if loc_raw else {}
        if isinstance(loc_raw, dict):
            addr = loc_raw.get("address") or {}
            if isinstance(addr, str):
                location_str = addr
            elif isinstance(addr, dict):
                location_str = (
                    (addr.get("addressLocality") or "") + ", " + (addr.get("addressRegion") or "")
                ).strip(", ")
            else:
                location_str = ""
        else:
            location_str = ""

        salary_obj = j.get("baseSalary") or {}
        salary_val = salary_obj.get("value") if isinstance(salary_obj, dict) else None
        salary_str = ""
        if isinstance(salary_val, dict):
            lo = salary_val.get("minValue") or salary_val.get("value") or ""
            hi = salary_val.get("maxValue", "")
            cur = salary_obj.get("currency", "")
            unit = salary_val.get("unitText", "")
            if lo and hi:
                salary_str = f"{cur}{lo}–{hi} {unit}".strip()
            elif lo:
                salary_str = f"{cur}{lo} {unit}".strip()
        elif salary_val is not None:
            cur = salary_obj.get("currency", "") if isinstance(salary_obj, dict) else ""
            salary_str = f"{cur}{salary_val}".strip()

        apply_url = j.get("url") or j.get("sameAs") or ""
        title = j.get("title") or j.get("name") or ""
        posted_at = _date_to_posted_at(j.get("datePosted") or "")
        if title:
            jobs.append({
                "title":       title,
                "company":     org_name,
                "location":    location_str,
                "salary":      salary_str,
                "url":         apply_url,
                "description": (j.get("description") or "")[:300],
                "posted_at":   posted_at,
            })

    if len(jobs) >= 3:
        logger.info("Google Jobs JSON-LD: %d jobs", len(jobs))
        return jobs

    # ── Strategy 2: embedded JSDATA / script blobs ────────────────────────────
    script_jobs = await page.evaluate(r"""
        () => {
            const results = [];
            document.querySelectorAll('script:not([src])').forEach(s => {
                const t = s.textContent || '';
                const titleRe = /"([^"]{5,80}(?:engineer|developer|analyst|designer|intern|manager|scientist|architect|lead|specialist)[^"]{0,40})"/gi;
                let m;
                while ((m = titleRe.exec(t)) !== null && results.length < 30) {
                    const ctx = t.slice(Math.max(0, m.index - 200), m.index + 300);
                    results.push({ title: m[1], _ctx: ctx.slice(0, 400) });
                }
            });
            return results.slice(0, 20);
        }
    """)

    # ── Strategy 3: DOM card extraction ──────────────────────────────────────
    dom_jobs = await page.evaluate(r"""
        () => {
            const results = [];
            const TITLE_SELS = ['h3','h2','[role="heading"]',
                '.BjJfJf','.tNxQIb','.KLsYvd > div:first-child',
                '[class*="title"]','[class*="job-title"]'];
            const CO_SELS = ['.vNEEBe','.LS8OJ','.nJlQNd',
                '[class*="company"]','[class*="employer"]','[class*="org"]'];
            const LOC_SELS = ['.Qk80Jf','.ShLq6',
                '[class*="location"]','[class*="address"]'];
            const SAL_SELS = ['.SuWscb','[class*="salary"]',
                '[class*="compensation"]','[class*="stipend"]'];
            const AGE_SELS = ['.LL4CDc','.xg3Kdc','.HBvzbc',
                '[class*="posted"]','[class*="date"]','[class*="age"]'];

            const getText = (root, sels) => {
                for (const s of sels) {
                    const el = root.querySelector(s);
                    if (el && el.textContent.trim()) return el.textContent.trim();
                }
                return '';
            };

            const containers = new Set();
            ['.iFjolb','.KLsYvd','li[data-ved]',
             '[data-gws-rich-snippet-module]',
             '[jsmodel*="job"]','[jscontroller][data-ved]',
            ].forEach(sel => {
                document.querySelectorAll(sel).forEach(el => containers.add(el));
            });

            if (containers.size < 2) {
                document.querySelectorAll('div').forEach(d => {
                    const h = d.querySelector('h3,h2,[role="heading"]');
                    const hasCo = d.querySelector('[class*="company"],[class*="employer"]');
                    if (h && hasCo && !containers.has(d)) containers.add(d);
                });
            }

            // Filter for apply-style URLs — skip Google's own search/internal links
            const isApplyUrl = (href) => {
                if (!href) return false;
                // Google internal navigation (contains udm=, ibp=, /search?, etc.)
                if (/google\.(com|co\.\w+)\/search/.test(href)) return false;
                if (/google\.(com|co\.\w+)\/url\?/.test(href)) return false;
                // Must be http(s) and look like an external job page
                return href.startsWith('http');
            };

            Array.from(containers).slice(0, 40).forEach(card => {
                const title     = getText(card, TITLE_SELS);
                const company   = getText(card, CO_SELS);
                const location  = getText(card, LOC_SELS);
                const salary    = getText(card, SAL_SELS);
                const posted_at = getText(card, AGE_SELS);

                // Prefer an external apply link; reject Google-internal URLs
                let url = '';
                for (const a of Array.from(card.querySelectorAll('a[href]'))) {
                    if (isApplyUrl(a.href)) { url = a.href; break; }
                }

                if (title && (company || url)) {
                    results.push({ title, company, location, salary, url, posted_at });
                }
            });

            return results;
        }
    """)
    if dom_jobs:
        for dj in dom_jobs:
            dj["posted_at"] = _parse_posted_at(dj.get("posted_at") or "")
        jobs.extend(dom_jobs)
        logger.info("Google Jobs DOM: %d cards", len(dom_jobs))
    elif script_jobs:
        for sj in script_jobs[:num]:
            jobs.append({
                "title":       sj["title"],
                "company":     "",
                "location":    "",
                "salary":      "",
                "url":         "",
                "description": "",
                "posted_at":   "",
            })

    return jobs


async def _playwright_search(
    queries: list[str],
    num: int,
    location: str | None = None,
    search_days: int = 7,
) -> list[dict]:
    """
    Run all query variants through Playwright, reusing a single browser instance.

    One browser launch for all queries avoids paying the ~3-5s startup cost per
    query. Each query gets its own page (tab) opened and closed in sequence.
    URL dedup within the session prevents the same listing appearing from two queries.
    """
    from app.services.browser_limits import launch_chromium, scraping_browser_disabled
    if scraping_browser_disabled():
        logger.info("Skipping headless-browser scrape on a low-memory host")
        return []
    from playwright.async_api import async_playwright

    all_jobs: list[dict] = []
    seen_in_session: set[str] = set()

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
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="en-US",
            viewport={"width": 1280, "height": 900},
            extra_http_headers={
                "Accept-Language":             "en-US,en;q=0.9",
                "Sec-CH-UA":                   '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
                "Sec-CH-UA-Mobile":            "?0",
                "Sec-CH-UA-Platform":          '"Windows"',
                "Sec-CH-UA-Platform-Version":  '"15.0.0"',
                "Sec-CH-UA-Architecture":      '"x86"',
                "Sec-CH-UA-Bitness":           '"64"',
                "Sec-CH-UA-Model":             '""',
                "Sec-CH-UA-Wow64":             "?0",
                "Sec-CH-UA-Full-Version-List": (
                    '"Chromium";v="124.0.6367.208",'
                    '"Google Chrome";v="124.0.6367.208",'
                    '"Not-A.Brand";v="99.0.0.0"'
                ),
            },
        )
        # Spoof navigator.webdriver + navigator.userAgentData so Google's JS bot
        # detection sees the same values as the Sec-CH-UA-* headers above.
        await ctx.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});

            const _brands = [
              {brand:'Chromium', version:'124'},
              {brand:'Google Chrome', version:'124'},
              {brand:'Not-A.Brand', version:'99'},
            ];
            const _fullVersionList = [
              {brand:'Chromium', version:'124.0.6367.208'},
              {brand:'Google Chrome', version:'124.0.6367.208'},
              {brand:'Not-A.Brand', version:'99.0.0.0'},
            ];
            const _highEntropy = {
              platform: 'Windows',
              platformVersion: '15.0.0',
              uaFullVersion: '124.0.6367.208',
              architecture: 'x86',
              model: '',
              bitness: '64',
              fullVersionList: _fullVersionList,
              wow64: false,
            };
            Object.defineProperty(navigator, 'userAgentData', {
              value: {
                brands: _brands,
                mobile: false,
                platform: 'Windows',
                getHighEntropyValues: async (hints) =>
                  Object.fromEntries(
                    hints.filter(h => h in _highEntropy).map(h => [h, _highEntropy[h]])
                  ),
                toJSON: () => ({brands: _brands, mobile: false, platform: 'Windows'}),
              },
              writable: false, configurable: true,
            });
        """)

        gl = _location_to_gl(location)
        chips = _days_to_chips(search_days)

        for query in queries:
            if len(all_jobs) >= num:
                break
            page = await ctx.new_page()
            try:
                # Strip any HTML that could have leaked into the query string,
                # then encode it cleanly with quote_plus.
                clean_query = re.sub(r'<[^>]+>', '', query).strip()
                # udm=8 is Google's current Jobs tab format (replaced ibp=htl;jobs)
                # jbr=sep:0 suppresses "refine your search" separator cards
                url = (
                    f"https://www.google.com/search"
                    f"?q={quote_plus(clean_query)}"
                    f"&udm=8&hl=en&gl={gl}"
                    f"&jbr=sep:0"
                    f"&chips={chips}"
                )
                await page.goto(url, wait_until="domcontentloaded", timeout=35_000)
                await page.wait_for_timeout(3000)

                # Handle EU/region Google consent wall if redirected
                if "consent.google.com" in page.url:
                    try:
                        await page.evaluate("""
                            () => {
                                const btn = Array.from(document.querySelectorAll('button, input[type=submit]'))
                                    .find(el => /reject all|accept all|i agree/i.test(el.textContent || el.value || ''));
                                if (btn) btn.click();
                            }
                        """)
                        await page.wait_for_timeout(2500)
                    except Exception:
                        pass

                # Detect CAPTCHA / unusual traffic wall — stop burning remaining queries
                page_text_l = (await page.content()).lower()
                if "/sorry/index" in page.url or "unusual traffic from your computer" in page_text_l:
                    logger.warning("Google Jobs Playwright hit CAPTCHA/sorry wall — stopping session")
                    break

                jobs = await _extract_page_jobs(page, num - len(all_jobs))
                new_count = 0
                for job in jobs:
                    job_url = (job.get("url") or "").strip()
                    if job_url and job_url in seen_in_session:
                        continue
                    if job_url:
                        seen_in_session.add(job_url)
                    all_jobs.append(job)
                    new_count += 1
                logger.info("Playwright query %r: %d new jobs", query, new_count)

            except Exception as exc:
                logger.warning("Playwright query %r failed: %s", query, exc)
            finally:
                await page.close()

        await browser.close()

    return all_jobs[:num]


# ── Deduplication ─────────────────────────────────────────────────────────────

def _make_fingerprint(title: str, company: str, location: str) -> str:
    """
    Canonical dedup key: title + company + coarse location.

    Location included to prevent false merges across different offices of the
    same company. Country noise words stripped so "Pune, India" matches "Pune".
    """
    loc = re.sub(
        r'\b(india|united states|us|usa|uk|united kingdom)\b',
        '',
        (location or "").lower(),
    ).strip(" ,")
    return f"{title.lower().strip()}|{company.lower().strip()}|{loc}"


# ── Public API ────────────────────────────────────────────────────────────────

def _days_to_chips(days: int) -> str:
    """Map search_days to a Google Jobs date_posted chips value."""
    if days <= 1:
        return "date_posted:today"
    if days <= 3:
        return "date_posted:3days"
    if days <= 7:
        return "date_posted:week"
    return "date_posted:month"


def search_jobs(
    keywords: list[str],
    location: str | None = None,
    max_results: int = 25,
    serpapi_key: str | None = None,
    experience_levels: list[str] | None = None,
    remote_preferred: bool = False,
    search_days: int = 7,
    enrich: bool = False,
    start_page: int = 1,
) -> list[JobListing]:
    """
    Search Google Jobs. Returns deduplicated, scored, and ranked JobListing objects.

    SerpAPI: runs all query variants in sequence (fast API calls).
    Playwright fallback: all query variants share a single browser instance.

    When enrich=True:
      1. ATS URLs are resolved for the full raw pool (aggregator → real ATS).
      2. Full descriptions are fetched from Greenhouse/Lever APIs in parallel
         for the top 15 candidates (ThreadPoolExecutor, 25s timeout).
      3. Jobs are re-scored with enriched descriptions before deduplication.
    When enrich=False (default):
      ATS URL resolution still runs per-result at the end, cheaply.

    Results are scored then sorted highest-score-first before deduplication so
    the most relevant listings survive when the pool exceeds max_results.
    """
    if not keywords:
        return []

    queries = _build_queries(keywords, location, experience_levels, remote_preferred)
    raw: list[dict] = []

    # ── SerpAPI — run all query variants ─────────────────────────────────────
    if serpapi_key:
        per_query = max(10, max_results // len(queries))
        start_offset = max(0, start_page - 1) * per_query
        for q in queries:
            try:
                batch = _serpapi_search(
                    q,
                    location,
                    serpapi_key,
                    per_query,
                    search_days=search_days,
                    start_offset=start_offset,
                )
                raw.extend(batch)
                logger.info("SerpAPI query %r: %d results", q, len(batch))
            except Exception as exc:
                logger.warning("SerpAPI query %r failed: %s", q, exc)

    # ── Playwright fallback — all queries, single browser ─────────────────────
    if not raw:
        try:
            raw = asyncio.run(_playwright_search(queries, max_results, location, search_days=search_days))
            logger.info("Google Jobs (Playwright): %d raw results", len(raw))
        except Exception as exc:
            logger.error("Google Jobs Playwright failed: %s", exc)
            return []

    # ── Enrich: resolve URLs → initial score → fetch descriptions → re-score ──
    if enrich and raw:
        for job in raw:
            if job.get("url"):
                job["url"] = _resolve_ats_url(job["url"])
        # Initial score so enrichment targets the highest-potential candidates
        for job in raw:
            job["_score"] = _score_job(job, keywords, experience_levels, remote_preferred, location)
        _enrich_with_full_descriptions(raw)
        logger.info("Enrichment complete for top candidates")

    # ── Score (or re-score when descriptions were enriched) ───────────────────
    for job in raw:
        job["_score"] = _score_job(job, keywords, experience_levels, remote_preferred, location)

    # ── Normalise + deduplicate (highest score first so best listings survive) ─
    import difflib

    results: list[JobListing] = []
    seen_urls: set[str] = set()
    seen_fps: list[str] = []
    dropped_no_title = dropped_url_dup = dropped_fp_dup = 0

    for job in sorted(raw, key=lambda j: j.get("_score", 0.0), reverse=True):
        title   = re.sub(r'\s+', ' ', (job.get("title") or "")).strip()
        company = re.sub(r'\s+', ' ', (job.get("company") or "")).strip()
        url     = (job.get("url") or "").strip()

        if not title:
            dropped_no_title += 1
            continue
        if url and url in seen_urls:
            dropped_url_dup += 1
            logger.debug("Google dedup url_dup: %r @ %r", title, company)
            continue

        fp = _make_fingerprint(title, company, job.get("location") or "")
        if any(difflib.SequenceMatcher(None, fp, ex).ratio() >= 0.88 for ex in seen_fps):
            dropped_fp_dup += 1
            logger.debug("Google dedup fingerprint: %r @ %r", title, company)
            continue

        if url:
            seen_urls.add(url)
        seen_fps.append(fp)

        # Resolve ATS URL for non-enriched path (enrich=True already resolved above)
        if not enrich and url:
            url = _resolve_ats_url(url)

        if not url:
            url = (
                f"https://www.google.com/search"
                f"?q={quote_plus(title + ' ' + company)}&ibp=htl;jobs"
            )

        description = job.get("description") or ""
        if not enrich:
            description = description[:300]

        score = job.get("_score", 0.0)
        logger.debug(
            "Google KEEP score=%.1f: %r @ %r loc=%r",
            score, title, company, job.get("location") or "",
        )
        results.append(JobListing(
            url=url,
            title=title,
            company=company,
            location=(job.get("location") or ""),
            salary=(job.get("salary") or ""),
            description=description,
            posted_at=(job.get("posted_at") or ""),
            score=score,
            remote=_detect_remote(job),
        ))

    logger.info(
        "Google Jobs final: raw=%d kept=%d dropped(no_title=%d url_dup=%d fp_dup=%d)",
        len(raw), len(results), dropped_no_title, dropped_url_dup, dropped_fp_dup,
    )
    return results[:max_results]
