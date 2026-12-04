"""
Post Sources Scraper — finds job openings shared in social posts.

Sources:
  1. Google X-Ray LinkedIn search  — site:linkedin.com/posts keywords
  2. Google Forms discovery        — site:docs.google.com/forms keywords
  3. LinkedIn profile activity     — scrape a specific person's recent posts
  4. YouTube channel description   — scrape job links from video descriptions

All searches can use SerpAPI (reliable, BYOK) or Playwright (free, fragile).

Post keyword strategy from the GPT conversation:
  - "we are hiring", "actively hiring", "referrals open", "google form",
    "fill this form", "off campus hiring", "fresher hiring", "dm for referral"
  These surface LinkedIn posts and Google Forms that major job boards miss.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import NamedTuple
from urllib.parse import (
    quote_plus, urljoin, urlparse, parse_qs, urlencode, urlunparse,
)

import httpx

logger = logging.getLogger(__name__)

# ── Job posting keywords used in LinkedIn posts ───────────────────────────────
# From the GPT research — phrases people use when sharing job openings in posts.

HIRING_POST_KEYWORDS = [
    "we are hiring", "actively hiring", "urgently hiring", "i am hiring",
    "referrals open", "offering referrals", "dm for referral", "happy to refer",
    "can refer", "employee referral",
    "off campus hiring", "campus hiring", "fresher hiring",
    "new grad hiring", "graduate hiring",
    "google form", "fill this form", "application form", "referral form",
    "hiring form", "internship form",
]

# ── Result types ──────────────────────────────────────────────────────────────

class PostJob(NamedTuple):
    url: str             # Apply URL (Google Form, Greenhouse, etc.)
    title: str           # Job title extracted from post text
    company: str         # Company name if detectable
    source_url: str      # The LinkedIn post / YouTube video URL
    source_type: str     # "linkedin_post" | "google_form" | "youtube" | "linkedin_profile"
    snippet: str = ""    # Post text snippet
    score: float = 0.0   # Signal quality score — higher = more actionable


# ── URL patterns that indicate an actual job application link ─────────────────

_JOB_URL_RE = re.compile(
    r"https?://(?:"                                       # non-capturing group — findall was returning
    r"docs\.google\.com/forms/[^\s\"'<>]+"               # captured group content (domains), not full URLs
    r"|forms\.google\.com/[^\s\"'<>]+"
    r"|boards\.greenhouse\.io/[^\s\"'<>]+"
    r"|jobs\.lever\.co/[^\s\"'<>]+"
    r"|jobs\.ashbyhq\.com/[^\s\"'<>]+"
    r"|[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com/[^\s\"'<>]+"
    r"|apply\.workable\.com/[^\s\"'<>]+"
    r"|[a-z0-9-]+\.icims\.com/[^\s\"'<>]+"
    r"|careers\.[a-z0-9-]+\.[a-z]{2,}/[^\s\"'<>]+"
    r"|[a-z0-9-]+\.com/careers/[^\s\"'<>]+"
    r"|linkedin\.com/jobs/view/[^\s\"'<>]+"
    r")",
    re.IGNORECASE,
)

_TITLE_HINTS = re.compile(
    r"\b(software engineer|backend engineer|frontend engineer|full.?stack"
    r"|sde[ -]?\d?|swe|data engineer|data scientist|ml engineer|devops"
    r"|product manager|associate engineer|junior engineer|intern|fresher"
    r"|developer|engineer)\b",
    re.IGNORECASE,
)

# Per-domain signal quality.  Higher = more actionable (direct ATS or form link).
_SIGNAL_SCORES: dict[str, float] = {
    "docs.google.com/forms": 30.0,
    "forms.google.com":      30.0,
    "boards.greenhouse.io":  25.0,
    "jobs.lever.co":         25.0,
    "jobs.ashbyhq.com":      25.0,
    "myworkdayjobs.com":     22.0,
    "apply.workable.com":    20.0,
    "icims.com":             20.0,
    "linkedin.com/jobs/view": 15.0,
    "careers.":              12.0,
    "/careers/":             10.0,
}
_LOW_SIGNAL_TERMS = frozenset(["dm for referral", "dm me", "comment below", "comment interested"])
_FORM_CLOSED_SIGNALS = (
    "no longer accepting responses",
    "this form is closed",
    "closed for responses",
    "not accepting",
)
_TRACKING_PARAMS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term",
    "utm_content", "ref", "track", "source", "fbclid", "gclid",
})


def _extract_job_urls_from_text(text: str) -> list[str]:
    """Pull all recognisable job application URLs from a block of text."""
    # Use finditer + group(0) — findall with a capturing group returns the
    # captured sub-string (the domain), not the full https://… URL.
    # Strip trailing sentence/markdown punctuation like ), ., ,, ;, ].
    cleaned = (m.group(0).rstrip(").,;!?]'\"") for m in _JOB_URL_RE.finditer(text))
    return list(dict.fromkeys(u for u in cleaned if u))


def _extract_title_from_text(text: str) -> str:
    m = _TITLE_HINTS.search(text)
    return m.group().strip().title() if m else "Job Opening"


def _extract_company_from_text(text: str) -> str:
    """Best-effort company name extraction from a post snippet."""
    m = re.search(r'\b(?:at|@|for|join|joining)\s+([A-Z][A-Za-z0-9& ]{2,30})', text)
    return m.group(1).strip() if m else ""


def _canonical_url(url: str) -> str:
    """Strip tracking params and normalize for cross-source dedup."""
    try:
        p = urlparse(url)
        params = {k: v for k, v in parse_qs(p.query).items()
                  if k.lower() not in _TRACKING_PARAMS}
        clean = p._replace(
            scheme=p.scheme.lower(),
            netloc=p.netloc.lower(),
            path=p.path.rstrip("/") or "/",
            query=urlencode(sorted(params.items()), doseq=True),
            fragment="",
        )
        return urlunparse(clean)
    except Exception:
        return url.rstrip("/").lower()


def _score_signal(url: str, snippet: str) -> float:
    """Score a post signal by how directly actionable the URL is."""
    url_l = url.lower()
    for pattern, score in _SIGNAL_SCORES.items():
        if pattern in url_l:
            return score
    if any(term in snippet.lower() for term in _LOW_SIGNAL_TERMS):
        return 5.0
    return 8.0


def _is_form_open(url: str) -> bool:
    """Return False only if a Google Form is confirmed closed/deleted; True on transient errors."""
    try:
        from app.worker.browser_headers import chrome_headers
        resp = httpx.get(
            url, timeout=8.0, follow_redirects=True,
            headers=chrome_headers(),
        )
        if resp.status_code in (404, 410):
            return False
        if resp.status_code != 200:
            return True
        text_l = resp.text.lower()
        return not any(signal in text_l for signal in _FORM_CLOSED_SIGNALS)
    except Exception:
        return True


def _fetch_post_content(url: str) -> str:
    """
    Try to GET a public LinkedIn post URL and return visible text.
    Used when the Google snippet doesn't contain a job URL — the full post body often does.
    Returns empty string on any failure (unauthenticated, redirect to auth wall, etc.).
    """
    try:
        resp = httpx.get(
            url, timeout=8.0, follow_redirects=True,
            headers={"User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )},
        )
        if resp.status_code == 200 and "linkedin.com" in str(resp.url):
            text = re.sub(r'<[^>]+>', ' ', resp.text)
            return re.sub(r'\s+', ' ', text).strip()[:3000]
    except Exception:
        pass
    return ""


# ── SerpAPI helper ────────────────────────────────────────────────────────────

def _serp_search(
    query: str,
    api_key: str,
    num: int = 10,
    page: int = 0,
    recency: str = "d",          # "d"=24h, "w"=week, "m"=month, ""=any
) -> list[dict]:
    """Run a Google web search via SerpAPI and return organic results."""
    try:
        params: dict = {
            "engine": "google",
            "q": query,
            "num": num,
            "start": page * num,
            "api_key": api_key,
            "hl": "en",
        }
        if recency:
            params["tbs"] = f"qdr:{recency}"   # past 24h / week / month
        resp = httpx.get("https://serpapi.com/search", params=params, timeout=20.0)
        resp.raise_for_status()
        return resp.json().get("organic_results", [])
    except Exception as exc:
        logger.warning("SerpAPI search failed for %r: %s", query, exc)
        return []


async def _playwright_google_search(
    query: str,
    num: int = 10,
    page: int = 0,
    recency: str = "d",
) -> list[dict]:
    """Google search via Playwright when no SerpAPI key is configured."""
    from app.services.browser_limits import launch_chromium, scraping_browser_disabled
    if scraping_browser_disabled():
        logger.info("Skipping headless-browser scrape on a low-memory host")
        return []
    from playwright.async_api import async_playwright
    results = []
    # tbs=qdr:d = past 24h
    tbs = f"&tbs=qdr:{recency}" if recency else ""
    start = page * num
    search_url = (
        f"https://www.google.com/search"
        f"?q={quote_plus(query)}&num={num}&start={start}&hl=en{tbs}"
    )
    async with async_playwright() as pw:
        browser = await launch_chromium(pw, 
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        ctx = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="en-US",
        )
        await ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        )
        page_obj = await ctx.new_page()
        try:
            await page_obj.goto(search_url, wait_until="domcontentloaded", timeout=25_000)
            await page_obj.wait_for_timeout(1500)
            results = await page_obj.evaluate("""
                () => Array.from(document.querySelectorAll('div.g')).slice(0,20).map(g => ({
                    link: (g.querySelector('a') || {}).href || '',
                    title: (g.querySelector('h3') || {}).textContent?.trim() || '',
                    snippet: (g.querySelector('[data-sncf],.VwiC3b,.s3v9rd,.IsZvec') || {}).textContent?.trim() || '',
                })).filter(r => r.link.startsWith('http') && r.title)
            """)
        except Exception as exc:
            logger.warning("Playwright Google search failed for %r: %s", query, exc)
        finally:
            await browser.close()
    return results[:num]


_SERPAPI_REQUIRED_MSG = (
    "Google search requires a SerpAPI key to avoid CAPTCHA blocks. "
    "Add your free SerpAPI key (100 searches/month at serpapi.com) in Search Config → Google Jobs section."
)


def _google_search(
    query: str,
    serpapi_key: str | None,
    num: int = 10,
    page: int = 0,
    recency: str = "d",
) -> list[dict]:
    if serpapi_key:
        return _serp_search(query, serpapi_key, num=num, page=page, recency=recency)
    # Playwright fallback — free but slower and susceptible to CAPTCHA blocks.
    # SerpAPI is strongly recommended for reliability.
    logger.info("No SerpAPI key — using Playwright fallback for Google search (may hit CAPTCHA)")
    try:
        return asyncio.run(_playwright_google_search(query, num=num, page=page, recency=recency))
    except Exception as exc:
        logger.warning("Playwright Google search failed for %r: %s", query, exc)
        return []


def _paginated_google_search(
    query: str,
    serpapi_key: str | None,
    total: int = 30,
    per_page: int = 10,
    recency: str = "d",
) -> list[dict]:
    """Fetch multiple pages of Google results for a query."""
    all_results: list[dict] = []
    for pg in range((total + per_page - 1) // per_page):
        batch = _google_search(query, serpapi_key, num=per_page, page=pg, recency=recency)
        all_results.extend(batch)
        if len(batch) < per_page:
            break   # no more results
    return all_results[:total]


# ── 1. LinkedIn post X-Ray search ─────────────────────────────────────────────

def search_linkedin_posts(
    keywords: list[str],
    serpapi_key: str | None = None,
    max_results: int = 20,
) -> list[PostJob]:
    """
    Find LinkedIn posts that share job openings using Google X-Ray search.

    Builds queries like:
      site:linkedin.com/posts "we are hiring" "software engineer"
      site:linkedin.com/posts "google form" backend developer
    """
    if not keywords:
        return []

    kw_str = " ".join(f'"{kw}"' if " " in kw else kw for kw in keywords[:3])
    results: list[PostJob] = []
    seen_sources: set[str] = set()   # post URLs
    seen_apply: set[str] = set()     # canonical apply URLs — cross-source dedup

    post_kw_samples = [
        '"we are hiring"',
        '"actively hiring"',
        '"referrals open"',
        '"google form"',
        '"off campus hiring"',
        '"fresher hiring"',
        '"dm for referral"',
    ]

    for post_kw in post_kw_samples:
        if len(results) >= max_results:
            break
        query = f"site:linkedin.com/posts {post_kw} {kw_str}"
        raw = _paginated_google_search(query, serpapi_key, total=100, per_page=10, recency="d")
        for r in raw:
            src = r.get("link", "")
            if not src or src in seen_sources:
                continue
            seen_sources.add(src)
            snippet = r.get("snippet", "") + " " + r.get("title", "")

            job_urls = _extract_job_urls_from_text(snippet)

            # Google snippets often truncate URLs — open the post to find hidden links
            if not job_urls:
                full_text = _fetch_post_content(src)
                if full_text:
                    job_urls = _extract_job_urls_from_text(full_text)
                    if full_text:
                        snippet = full_text[:300]

            if job_urls:
                for u in job_urls:
                    cu = _canonical_url(u)
                    if cu in seen_apply:
                        continue
                    seen_apply.add(cu)
                    results.append(PostJob(
                        url=u,
                        title=_extract_title_from_text(snippet),
                        company=_extract_company_from_text(snippet),
                        source_url=src,
                        source_type="linkedin_post",
                        snippet=snippet[:300],
                        score=_score_signal(u, snippet),
                    ))
            else:
                cu = _canonical_url(src)
                if cu not in seen_apply:
                    seen_apply.add(cu)
                    results.append(PostJob(
                        url=src,
                        title=_extract_title_from_text(snippet) or "Job Opening (LinkedIn Post)",
                        company=_extract_company_from_text(snippet),
                        source_url=src,
                        source_type="linkedin_post",
                        snippet=snippet[:300],
                        score=_score_signal(src, snippet),
                    ))

            if len(results) >= max_results:
                break

    results.sort(key=lambda j: j.score, reverse=True)
    logger.info("LinkedIn posts X-Ray: %d results for %s", len(results), kw_str)
    return results[:max_results]


# ── 2. Hidden Google Forms discovery ─────────────────────────────────────────

def search_google_forms(
    keywords: list[str],
    serpapi_key: str | None = None,
    max_results: int = 15,
) -> list[PostJob]:
    """
    Find hidden job application Google Forms using site: search.

    Many companies and recruiters share Google Forms for job applications
    that never appear on major job boards.
    """
    if not keywords:
        return []

    kw_str = " ".join(keywords[:4])
    results: list[PostJob] = []
    seen: set[str] = set()

    for extra in ["hiring", "internship", "apply", "referral"]:
        if len(results) >= max_results:
            break
        query = f"site:docs.google.com/forms {kw_str} {extra}"
        raw = _paginated_google_search(query, serpapi_key, total=100, per_page=10, recency="w")
        for r in raw:
            url = r.get("link", "")
            if not url or "docs.google.com/forms" not in url:
                continue
            cu = _canonical_url(url)
            if cu in seen:
                continue
            seen.add(cu)
            # Validate the form is still accepting responses before queueing
            if not _is_form_open(url):
                logger.debug("Skipping closed Google Form: %s", url)
                continue
            snippet = r.get("snippet", "")
            title = r.get("title", _extract_title_from_text(snippet))
            results.append(PostJob(
                url=url,
                title=title or "Job Application Form",
                company=_extract_company_from_text(snippet),
                source_url=url,
                source_type="google_form",
                snippet=snippet[:300],
                score=_score_signal(url, snippet),
            ))

    results.sort(key=lambda j: j.score, reverse=True)
    logger.info("Google Forms discovery: %d forms for %s", len(results), kw_str)
    return results[:max_results]


# ── 3. LinkedIn profile activity monitoring ───────────────────────────────────

def scrape_profile_activity(
    profile_url: str,
    keywords: list[str],
    serpapi_key: str | None = None,
    li_at_cookie: str | None = None,
    max_results: int = 20,
) -> list[PostJob]:
    """
    Find job posts from a specific LinkedIn profile.

    Strategy (in order of reliability):
    1. Playwright + li_at cookie — authenticated scrape of the actual profile page
    2. SerpAPI Google X-Ray — searches Google for indexed posts from this profile
    3. Skips if neither is available
    """
    m = re.search(r'/in/([^/]+)', profile_url)
    if not m:
        logger.warning("Could not extract handle from %s", profile_url)
        return []
    handle = m.group(1)

    # ── Strategy 1: Playwright with li_at session cookie (authenticated) ─────
    if li_at_cookie:
        try:
            results = asyncio.run(_playwright_linkedin_profile(profile_url, keywords, li_at_cookie, max_results))
            logger.info("LinkedIn profile %s (authenticated): %d results", handle, len(results))
            if results:
                return results
        except Exception as exc:
            logger.warning("LinkedIn authenticated scrape failed for %s: %s", handle, exc)

    # ── Strategy 2: SerpAPI Google X-Ray ─────────────────────────────────────
    if serpapi_key:
        results: list[PostJob] = []
        seen: set[str] = set()
        for post_kw in ['"hiring"', '"google form"', '"referral"', '"apply"']:
            if len(results) >= max_results:
                break
            # Posts appear at linkedin.com/posts/<handle>-* not linkedin.com/in/<handle>
            # Searching site:linkedin.com/in/ returns the profile page, not posts.
            query = f'site:linkedin.com/posts/ "{handle}" {post_kw}'
            raw = _paginated_google_search(query, serpapi_key, total=20, per_page=5, recency="w")
            for r in raw:
                src = r.get("link", "")
                if not src or src in seen:
                    continue
                seen.add(src)
                snippet = r.get("snippet", "") + " " + r.get("title", "")
                job_urls = _extract_job_urls_from_text(snippet)
                for u in job_urls:
                    cu = _canonical_url(u)
                    if cu not in seen:
                        seen.add(cu)
                        results.append(PostJob(
                            url=u,
                            title=_extract_title_from_text(snippet),
                            company=_extract_company_from_text(snippet),
                            source_url=src,
                            source_type="linkedin_profile",
                            snippet=snippet[:300],
                            score=_score_signal(u, snippet),
                        ))
                if not job_urls and src:
                    cu = _canonical_url(src)
                    if cu not in seen:
                        seen.add(cu)
                        results.append(PostJob(
                            url=src,
                            title=_extract_title_from_text(snippet) or f"Post from {handle}",
                            company=_extract_company_from_text(snippet),
                            source_url=src,
                            source_type="linkedin_profile",
                            snippet=snippet[:300],
                            score=_score_signal(src, snippet),
                        ))
        logger.info("LinkedIn profile %s (SerpAPI): %d results", handle, len(results))
        return results[:max_results]

    logger.info("LinkedIn profile %s: skipped (no li_at cookie or SerpAPI key)", handle)
    return []


async def _playwright_linkedin_profile(
    profile_url: str,
    keywords: list[str],
    li_at_cookie: str,
    max_results: int,
) -> list[PostJob]:
    """
    Scrape a LinkedIn profile's recent activity page using an authenticated session.
    The li_at cookie is injected so LinkedIn serves actual post content.
    """
    from app.services.browser_limits import launch_chromium, scraping_browser_disabled
    if scraping_browser_disabled():
        logger.info("Skipping headless-browser scrape on a low-memory host")
        return []
    from playwright.async_api import async_playwright

    results: list[PostJob] = []
    seen: set[str] = set()
    kw_lower = [k.lower() for k in keywords]

    # Ensure it's the recent-activity page
    if "recent-activity" not in profile_url:
        profile_url = profile_url.rstrip("/") + "/recent-activity/all/"

    async with async_playwright() as pw:
        browser = await launch_chromium(pw, 
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        ctx = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="en-US",
            viewport={"width": 1280, "height": 900},
        )
        # Inject session cookie so LinkedIn thinks we're logged in
        await ctx.add_cookies([{
            "name": "li_at",
            "value": li_at_cookie,
            "domain": ".linkedin.com",
            "path": "/",
            "httpOnly": True,
            "secure": True,
        }])
        await ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        )
        page = await ctx.new_page()
        try:
            await page.goto(profile_url, wait_until="domcontentloaded", timeout=30_000)
            await page.wait_for_timeout(3000)

            # Check if we're still on auth wall
            if "authwall" in page.url or "login" in page.url:
                logger.warning("LinkedIn cookie expired or invalid — auth wall redirect")
                await browser.close()
                return []

            # Scroll to load more posts
            for _ in range(3):
                await page.evaluate("window.scrollBy(0, 1500)")
                await page.wait_for_timeout(1200)

            # Extract post content
            posts_data = await page.evaluate("""
                () => {
                    const HIRING_WORDS = ['hiring', 'we are hiring', 'referral', 'google form',
                        'fill this form', 'apply here', 'apply now', 'job opening', 'internship',
                        'fresher', 'off campus', 'dm for', 'opening at', 'vacancy'];
                    const results = [];
                    const JOB_URL_RE = /(https?:\\/\\/(docs\\.google\\.com\\/forms|forms\\.google\\.com|boards\\.greenhouse\\.io|jobs\\.lever\\.co|jobs\\.ashbyhq\\.com|linkedin\\.com\\/jobs\\/view|[a-z0-9-]+\\.wd\\d+\\.myworkdayjobs\\.com)\\/[^\\s"'<>]+)/gi;

                    const postSelectors = [
                        '.feed-shared-update-v2',
                        '[data-urn*="activity"]',
                        '.occludable-update',
                        '.profile-creator-shared-feed-update__container',
                    ];
                    let posts = [];
                    for (const sel of postSelectors) {
                        posts = Array.from(document.querySelectorAll(sel));
                        if (posts.length > 0) break;
                    }

                    posts.forEach(post => {
                        const text = post.innerText || post.textContent || '';
                        const textLower = text.toLowerCase();
                        const hasSignal = HIRING_WORDS.some(w => textLower.includes(w));
                        if (!hasSignal) return;

                        const html = post.innerHTML;
                        const urlMatches = (html.match(JOB_URL_RE) || []);
                        const links = Array.from(post.querySelectorAll('a[href]'))
                            .map(a => a.href)
                            .filter(h => h && !h.includes('linkedin.com/in/'));

                        const postLink = post.querySelector('a[href*="/posts/"], a[href*="/activity/"]');
                        results.push({
                            text: text.substring(0, 400),
                            jobUrls: [...new Set([...urlMatches, ...links])].slice(0, 5),
                            postUrl: postLink ? postLink.href : '',
                        });
                    });
                    return results;
                }
            """)

            logger.info("LinkedIn profile %s: found %d posts with hiring signals", profile_url, len(posts_data))

            for post in posts_data:
                text = post.get("text", "")
                post_url = post.get("postUrl", "")
                job_urls = post.get("jobUrls", [])

                if job_urls:
                    for u in job_urls:
                        cu = _canonical_url(u)
                        if u and cu not in seen:
                            seen.add(cu)
                            results.append(PostJob(
                                url=u,
                                title=_extract_title_from_text(text) or "Job Opening",
                                company=_extract_company_from_text(text),
                                source_url=post_url or profile_url,
                                source_type="linkedin_profile",
                                snippet=text[:300],
                                score=_score_signal(u, text),
                            ))
                elif post_url:
                    cu = _canonical_url(post_url)
                    if cu not in seen:
                        seen.add(cu)
                        results.append(PostJob(
                            url=post_url,
                            title=_extract_title_from_text(text) or "LinkedIn Post",
                            company=_extract_company_from_text(text),
                            source_url=post_url,
                            source_type="linkedin_profile",
                            snippet=text[:300],
                            score=_score_signal(post_url, text),
                        ))

                if len(results) >= max_results:
                    break

        except Exception as exc:
            logger.error("Playwright LinkedIn profile scrape error: %s", exc)
        finally:
            await browser.close()

    return results[:max_results]


# ── 4. YouTube channel job extraction ─────────────────────────────────────────

def _resolve_youtube_channel_id(channel_url: str) -> str | None:
    """Resolve a YouTube channel URL (/channel/UC..., /@handle, /c/...) to UC... ID via httpx."""
    m = re.search(r"/channel/(UC[a-zA-Z0-9_-]{20,})", channel_url)
    if m:
        return m.group(1)
    try:
        r = httpx.get(
            channel_url.strip(),
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            timeout=10.0,
            follow_redirects=True,
        )
        if r.status_code == 200:
            for pat in (
                r'"externalId"\s*:\s*"(UC[a-zA-Z0-9_-]{20,})"',
                r'"channelId"\s*:\s*"(UC[a-zA-Z0-9_-]{20,})"',
                r'itemprop="identifier"\s+content="(UC[a-zA-Z0-9_-]{20,})"',
            ):
                hit = re.search(pat, r.text)
                if hit:
                    return hit.group(1)
    except Exception:
        pass
    return None


def _scrape_youtube_rss(channel_url: str, keywords: list[str], max_results: int = 10) -> list[PostJob]:
    """Zero-API-key, zero-browser YouTube RSS feed + video description link extractor."""
    channel_id = _resolve_youtube_channel_id(channel_url)
    if not channel_id:
        return []
    feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    try:
        r = httpx.get(feed_url, timeout=10.0, follow_redirects=True)
        if r.status_code != 200:
            return []
        soup = BeautifulSoup(r.text, "xml")
    except Exception:
        return []

    kw_lower = [k.lower() for k in keywords if k]
    results: list[PostJob] = []
    seen: set[str] = set()
    for entry in soup.find_all("entry")[:15]:
        title_el = entry.find("title")
        link_el = entry.find("link")
        desc_el = entry.find("media:description") or entry.find("description")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        video_url = link_el.get("href", "") if link_el else ""
        description = desc_el.get_text(" ", strip=True) if desc_el else ""
        if not video_url:
            continue

        combined = f"{title} {description}"
        job_urls = _extract_job_urls_from_text(combined)
        is_relevant = bool(job_urls) or any(
            k in combined.lower() for k in kw_lower + ["hiring", "job", "opening", "referral", "apply"]
        )
        if not is_relevant:
            continue

        snippet_text = (title + " — " + description[:200]).strip()
        for u in job_urls:
            cu = _canonical_url(u)
            if cu in seen:
                continue
            seen.add(cu)
            results.append(PostJob(
                url=u,
                title=_extract_title_from_text(combined) or title,
                company=_extract_company_from_text(combined),
                source_url=video_url,
                source_type="youtube",
                snippet=snippet_text,
                score=_score_signal(u, combined),
            ))
        if not job_urls and video_url not in seen:
            seen.add(video_url)
            results.append(PostJob(
                url=video_url,
                title=title or "Job Video",
                company=_extract_company_from_text(combined),
                source_url=video_url,
                source_type="youtube",
                snippet=snippet_text,
                score=_score_signal(video_url, combined),
            ))
        if len(results) >= max_results:
            break
    return results[:max_results]


def scrape_youtube_channel(
    channel_url: str,
    keywords: list[str],
    youtube_api_key: str | None = None,
    max_results: int = 10,
) -> list[PostJob]:
    """
    Extract job links from a YouTube channel's recent video descriptions.

    Uses YouTube Data API v3 if an API key is provided,
    otherwise falls back to scraping the channel page.
    """
    results: list[PostJob] = []

    # ── YouTube Data API path ─────────────────────────────────────────────────
    if youtube_api_key:
        try:
            # Resolve channel handle → channel ID
            search_resp = httpx.get(
                "https://www.googleapis.com/youtube/v3/search",
                params={
                    "key": youtube_api_key,
                    "q": channel_url,
                    "type": "channel",
                    "part": "id",
                    "maxResults": 1,
                },
                timeout=15.0,
            )
            channel_id = (search_resp.json().get("items") or [{}])[0].get("id", {}).get("channelId")

            if channel_id:
                # Get recent video IDs — search endpoint descriptions are truncated
                id_resp = httpx.get(
                    "https://www.googleapis.com/youtube/v3/search",
                    params={
                        "key": youtube_api_key,
                        "channelId": channel_id,
                        "type": "video",
                        "order": "date",
                        "part": "id",
                        "maxResults": 20,
                    },
                    timeout=15.0,
                )
                video_ids = [
                    item.get("id", {}).get("videoId", "")
                    for item in id_resp.json().get("items", [])
                    if item.get("id", {}).get("videoId")
                ]

                # Fetch full descriptions via videos.list — search endpoint truncates them
                videos_resp = httpx.get(
                    "https://www.googleapis.com/youtube/v3/videos",
                    params={
                        "key": youtube_api_key,
                        "id": ",".join(video_ids[:20]),
                        "part": "snippet",
                    },
                    timeout=15.0,
                )
                # videos.list returns item["id"] as a plain string, not {"videoId": ...}
                kw_lower = [k.lower() for k in keywords]
                seen_yt: set[str] = set()
                for item in videos_resp.json().get("items", []):
                    snip = item.get("snippet", {})
                    title = snip.get("title", "")
                    description = snip.get("description", "")  # full description, not truncated
                    video_id = item.get("id", "")              # plain string in videos.list
                    if not video_id:
                        continue
                    video_url = f"https://www.youtube.com/watch?v={video_id}"
                    combined_text = title + " " + description

                    job_urls = _extract_job_urls_from_text(combined_text)
                    is_relevant = any(
                        k in combined_text.lower()
                        for k in kw_lower + ["hiring", "job", "opening", "referral"]
                    )

                    if is_relevant:
                        snippet_text = (title + " — " + description[:200]).strip()
                        for u in job_urls:
                            cu = _canonical_url(u)
                            if cu in seen_yt:
                                continue
                            seen_yt.add(cu)
                            results.append(PostJob(
                                url=u,
                                title=_extract_title_from_text(combined_text) or title,
                                company=_extract_company_from_text(combined_text),
                                source_url=video_url,
                                source_type="youtube",
                                snippet=snippet_text,
                                score=_score_signal(u, combined_text),
                            ))
                        if not job_urls and video_url not in seen_yt:
                            seen_yt.add(video_url)
                            results.append(PostJob(
                                url=video_url,
                                title=title or "Job Video",
                                company=_extract_company_from_text(combined_text),
                                source_url=video_url,
                                source_type="youtube",
                                snippet=snippet_text,
                                score=_score_signal(video_url, combined_text),
                            ))
        except Exception as exc:
            logger.warning("YouTube API scrape failed for %s: %s", channel_url, exc)

    # ── Zero-key RSS fallback (works on Render 512 MB with no API key) ────────
    if not results:
        try:
            results = _scrape_youtube_rss(channel_url, keywords, max_results)
        except Exception as exc:
            logger.warning("YouTube RSS scrape failed for %s: %s", channel_url, exc)

    # ── Playwright fallback ───────────────────────────────────────────────────
    if not results:
        try:
            results = asyncio.run(_playwright_youtube_scrape(channel_url, keywords, max_results))
        except Exception as exc:
            logger.warning("YouTube Playwright scrape failed for %s: %s", channel_url, exc)

    logger.info("YouTube %s: %d results", channel_url, len(results))
    return results[:max_results]


async def _playwright_youtube_scrape(channel_url: str, keywords: list[str], max_results: int) -> list[PostJob]:
    from app.services.browser_limits import launch_chromium, scraping_browser_disabled
    if scraping_browser_disabled():
        logger.info("Skipping headless-browser scrape on a low-memory host")
        return []
    from playwright.async_api import async_playwright
    results: list[PostJob] = []

    # Normalise to /videos tab
    if not any(x in channel_url for x in ["/videos", "watch?"]):
        channel_url = channel_url.rstrip("/") + "/videos"

    async with async_playwright() as pw:
        browser = await launch_chromium(pw, headless=True, args=["--no-sandbox"])
        ctx = await browser.new_context(
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
            locale="en-US",
        )
        page = await ctx.new_page()
        try:
            await page.goto(channel_url, wait_until="networkidle", timeout=30_000)
            await page.wait_for_timeout(2000)
            videos = await page.evaluate("""
                () => Array.from(document.querySelectorAll('a#video-title-link,a#video-title')).slice(0,20).map(a => ({
                    title: a.textContent?.trim() || '',
                    href: a.href || '',
                }))
            """)
            kw_lower = [k.lower() for k in keywords]
            for v in videos:
                title = v.get("title", "")
                href = v.get("href", "")
                if not href:
                    continue
                is_relevant = any(k in title.lower() for k in kw_lower + ["hiring", "job", "opening", "form"])
                if is_relevant:
                    results.append(PostJob(
                        url=href,
                        title=title or "YouTube Job Video",
                        company="",
                        source_url=href,
                        source_type="youtube",
                        snippet=title,
                    ))
                if len(results) >= max_results:
                    break
        except Exception as exc:
            logger.warning("YouTube Playwright page error: %s", exc)
        finally:
            await browser.close()

    return results
