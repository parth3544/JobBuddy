"""
Career-page search resolver — search ANY careers page with the user's keywords.

WHY
Most company careers pages do not list every role in the first HTML response.
They search: a box on the page, a query parameter, an embedded ATS widget, or a
Workday app behind an iframe. Every site passes the search term differently
(?q=, ?search=, ?keywords=, a POST to Workday's JSON API, a Greenhouse embed …).
Fetching the bare page therefore finds 0 jobs on most sites.

HOW
For each careers URL we work out ONE search plan and cache it (Redis, 7 days):

  1. ats      The URL is an ATS board, or the page embeds / links one
              (Greenhouse, Lever, Ashby, SmartRecruiters). We read the vendor's
              JSON API: every open role, filtered by keyword in our code.
  2. workday  The page uses Workday (<tenant>.wdN.myworkdayjobs.com/<site>).
              We POST each keyword as `searchText` to Workday's JSON API.
  3. form     The page has a GET search <form>. We read its action, the keyword
              input's name and the hidden fields, and build a URL template.
  4. param    No form: we probe common query parameters. A parameter is kept
              only if a real keyword returns matching jobs AND a nonsense term
              returns fewer — so we know the site honors it.
  5. page     Nothing worked: extract jobs from the page itself (LLM/heuristic).

Plans 3 and 4 are URL templates with a "{q}" placeholder. A catalog entry may
also carry a verified template, which skips discovery.

The module never imports tasks.py: the caller passes `html_extractor`, which
turns a fetched page into job dicts (tasks._extract_jobs_from_html).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import asdict, dataclass
from typing import Callable
from urllib.parse import parse_qsl, quote_plus, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

PLAN_TTL_SEC = 7 * 24 * 3600
MAX_KEYWORDS_PER_SEARCH = 3
MAX_PARAM_PROBES = 5
_NONSENSE = "zzqxjvw"

# Query parameter names careers sites use for the keyword, most common first.
PROBE_PARAMS = ("q", "search", "keyword", "keywords", "query", "searchText", "term", "text", "k", "s")

# Input names / ids / placeholders that mark a keyword box in a search form.
_KEYWORD_INPUT_RE = re.compile(
    r"(^|[_\-\s])(q|query|keywords?|search|searchtext|term|text|k|s|job|jobs|title|position|role)($|[_\-\s])",
    re.IGNORECASE,
)
_JOBS_LINK_TEXT_RE = re.compile(
    r"(open (positions|roles|jobs)|view (all )?(open )?(jobs|roles|positions|openings)|see (all )?(open )?(jobs|roles|positions|openings)"
    r"|search (all )?jobs|job openings|current openings|explore (jobs|roles|careers)|browse jobs|all jobs)",
    re.IGNORECASE,
)

# ── ATS markers inside a page (links, iframes, scripts, JSON) ────────────────
_MARKERS: list[tuple[str, re.Pattern]] = [
    ("greenhouse", re.compile(r"greenhouse\.io/embed/job_board(?:/js)?\?for=([a-z0-9_-]+)", re.I)),
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:-api)?\.greenhouse\.io/(?:v1/boards/)?(?!embed)([a-z0-9_-]+)", re.I)),
    ("lever", re.compile(r"jobs\.lever\.co/([a-z0-9_.-]+)", re.I)),
    ("lever", re.compile(r"api\.lever\.co/v0/postings/([a-z0-9_.-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/(?!api)([a-z0-9_.-]+)", re.I)),
    ("smartrecruiters", re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_-]+)", re.I)),
]
_WORKDAY_RE = re.compile(
    r"https?://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_\-]+)", re.I
)
_ATS_BOARD_URL = {
    "greenhouse": "https://boards.greenhouse.io/{}",
    "lever": "https://jobs.lever.co/{}",
    "ashby": "https://jobs.ashbyhq.com/{}",
    "smartrecruiters": "https://jobs.smartrecruiters.com/{}",
}
_IGNORE_SLUGS = {"embed", "js", "v1", "api", "static", "assets", "jobs", "careers", "search"}


@dataclass
class SearchPlan:
    kind: str                 # "ats" | "workday" | "form" | "param" | "page"
    board_url: str = ""       # ats / workday: board URL handled by ats_board_scrapers
    template: str = ""        # form / param: URL with "{q}"
    source_url: str = ""      # the careers URL this plan is for
    note: str = ""            # how it was found (for logs / debugging)

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @staticmethod
    def from_json(raw: str) -> "SearchPlan":
        return SearchPlan(**json.loads(raw))


# ── Pure helpers (unit-tested without network) ───────────────────────────────

def detect_ats_in_html(html: str) -> SearchPlan | None:
    """Find an embedded / linked ATS board in page HTML."""
    if not html:
        return None
    m = _WORKDAY_RE.search(html)
    if m:
        tenant, wd, site = m.group(1).lower(), m.group(2).lower(), m.group(3)
        return SearchPlan("workday", board_url=f"https://{tenant}.{wd}.myworkdayjobs.com/{site}", note="workday link in page")
    for vendor, rx in _MARKERS:
        for m in rx.finditer(html):
            slug = m.group(1).strip(".")
            if slug.lower() in _IGNORE_SLUGS:
                continue
            return SearchPlan("ats", board_url=_ATS_BOARD_URL[vendor].format(slug), note=f"{vendor} marker in page")
    return None


def find_search_form_template(html: str, page_url: str) -> str | None:
    """
    Build a "{q}" URL template from a GET search form on the page.
    Returns None when there is no usable GET form with a keyword input.
    """
    soup = BeautifulSoup(html or "", "lxml")
    best: tuple[int, str] | None = None
    for form in soup.find_all("form"):
        method = (form.get("method") or "get").strip().lower()
        if method != "get":
            continue
        inputs = form.find_all(["input", "select"])
        kw_name = None
        params: list[tuple[str, str]] = []
        for el in inputs:
            name = (el.get("name") or "").strip()
            if not name:
                continue
            itype = (el.get("type") or "text").lower()
            hint = " ".join(filter(None, [name, el.get("id"), el.get("placeholder"), el.get("aria-label")]))
            if kw_name is None and itype in ("text", "search") and _KEYWORD_INPUT_RE.search(hint):
                kw_name = name
                continue
            if itype == "hidden" and el.get("value") is not None:
                params.append((name, el.get("value")))
        if not kw_name:
            continue
        action = (form.get("action") or "").strip() or page_url
        action_url = urljoin(page_url, action)
        parsed = urlparse(action_url)
        existing = [(k, v) for k, v in parse_qsl(parsed.query) if k != kw_name]
        query = urlencode(existing + params + [(kw_name, "__Q__")])
        template = urlunparse(parsed._replace(query=query, fragment="")).replace("__Q__", "{q}")
        # Prefer forms whose action or attributes talk about jobs.
        score = 2 if re.search(r"job|career|position|opening|vacanc", f"{action} {form.get('class')} {form.get('id')}", re.I) else 1
        if form.get("role") == "search":
            score += 1
        if best is None or score > best[0]:
            best = (score, template)
    return best[1] if best else None


def find_jobs_link(html: str, page_url: str) -> str | None:
    """The 'View open roles' style link, if the page sends people elsewhere to search."""
    soup = BeautifulSoup(html or "", "lxml")
    for a in soup.find_all("a", href=True):
        text = " ".join(a.get_text(" ", strip=True).split())
        if _JOBS_LINK_TEXT_RE.search(text) or _JOBS_LINK_TEXT_RE.search(a.get("aria-label") or ""):
            href = urljoin(page_url, a["href"])
            if href.startswith("http") and href.rstrip("/") != page_url.rstrip("/"):
                return href
    return None


def param_templates(page_url: str) -> list[str]:
    """Candidate "{q}" templates, one per common query parameter."""
    parsed = urlparse(page_url)
    existing = parse_qsl(parsed.query)
    out = []
    for p in PROBE_PARAMS:
        if any(k == p for k, _ in existing):
            continue
        q = urlencode(existing + [(p, "__Q__")])
        out.append(urlunparse(parsed._replace(query=q, fragment="")).replace("__Q__", "{q}"))
    return out


def fill_template(template: str, keyword: str) -> str:
    return template.replace("{q}", quote_plus(keyword.strip()))


def apply_page_param(url: str, page: int, param_name: str = "page") -> str:
    """Set or append a 1-based page parameter on `url` when `page > 1`."""
    if page <= 1:
        return url
    parsed = urlparse(url)
    params = parse_qsl(parsed.query, keep_blank_values=True)
    known = ("page", "p", "paged", "pageNumber", "pageNo")
    updated: list[tuple[str, str]] = []
    replaced = False
    for k, v in params:
        if k in known and not replaced:
            updated.append((k, str(page)))
            replaced = True
        else:
            updated.append((k, v))
    if not replaced:
        updated.append((param_name, str(page)))
    return urlunparse(parsed._replace(query=urlencode(updated)))


_NEXT_TEXT_RE = re.compile(r"^(?:next(?:\s*page)?|›|»|→|>)$", re.IGNORECASE)


def find_next_page_url(html: str, current_url: str, target_page: int) -> str | None:
    """Detect the URL for `target_page` (or rel=next) from pagination links in `html`."""
    if not html or target_page <= 1:
        return None
    soup = BeautifulSoup(html, "lxml")

    # 1. Explicit <link rel="next"> or <a rel="next">
    for tag in soup.find_all(["link", "a"], href=True):
        rels = [r.lower() for r in (tag.get("rel") or [])]
        if "next" in rels:
            href = urljoin(current_url, tag["href"])
            if href.startswith("http") and href != current_url:
                return href

    # 2. Explicit target page number in query/path or aria-label/Next text
    page_param_rx = re.compile(rf"(?:[?&](?:page|p|paged|pageNo|pageNumber)={target_page}\b|/page/{target_page}(?:/|$))", re.I)
    for a in soup.find_all("a", href=True):
        href = urljoin(current_url, a["href"])
        if not href.startswith("http") or href == current_url:
            continue
        if page_param_rx.search(href):
            return href
        label = " ".join(filter(None, [a.get("aria-label"), a.get_text(" ", strip=True)])).strip()
        if _NEXT_TEXT_RE.match(label):
            return href
    return None


def _kw_hits(jobs: list[dict], keyword: str) -> int:
    toks = [t for t in re.findall(r"[a-z0-9+#.]+", keyword.lower()) if len(t) >= 2]
    return sum(1 for j in jobs if toks and all(t in (j.get("title") or "").lower() for t in toks))


# ── Plan cache ───────────────────────────────────────────────────────────────

def _redis():
    import redis
    from app.config import settings
    return redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=1.5)


def _plan_key(url: str) -> str:
    return "jobbuddy:career_plan:" + hashlib.sha256(url.strip().encode()).hexdigest()[:20]


def _cached_plan(url: str) -> SearchPlan | None:
    try:
        raw = _redis().get(_plan_key(url))
        return SearchPlan.from_json(raw) if raw else None
    except Exception:
        return None


def _store_plan(plan: SearchPlan) -> None:
    try:
        _redis().set(_plan_key(plan.source_url), plan.to_json(), ex=PLAN_TTL_SEC)
    except Exception:
        pass


# ── Discovery (network) ──────────────────────────────────────────────────────

Fetcher = Callable[[str], tuple[bool, str]]           # url -> (ok, html)
HtmlExtractor = Callable[[str, str], list[dict]]      # (html, url) -> jobs


def _default_fetch(url: str) -> tuple[bool, str]:
    from app.services.scraper import fetch_page
    res = fetch_page(url)
    return bool(res.ok), res.html or ""


def resolve_plan(
    career_url: str,
    probe_keyword: str,
    html_extractor: HtmlExtractor,
    fetch: Fetcher = _default_fetch,
    catalog_template: str | None = None,
    use_cache: bool = True,
) -> SearchPlan:
    """Work out how to search `career_url` (see module docstring)."""
    from app.worker.ats_board_scrapers import _extract_board_slug

    url = career_url.strip()
    if catalog_template:
        return SearchPlan("form", template=catalog_template, source_url=url, note="catalog template")
    board = _extract_board_slug(url)
    if board:
        kind = "workday" if board[0] == "workday" else "ats"
        return SearchPlan(kind, board_url=url, source_url=url, note="ATS board URL")
    if use_cache:
        cached = _cached_plan(url)
        if cached:
            return cached

    plan = _discover(url, probe_keyword, html_extractor, fetch)
    plan.source_url = url
    _store_plan(plan)
    logger.info("career_search plan for %s: %s (%s)", url, plan.kind, plan.note)
    return plan


def _discover(url: str, probe_keyword: str, html_extractor: HtmlExtractor, fetch: Fetcher) -> SearchPlan:
    ok, html = fetch(url)
    if not ok:
        return SearchPlan("page", note="page did not load")

    pages = [(url, html)]
    # The landing page often only links to the real jobs app ("View open roles").
    jobs_link = find_jobs_link(html, url)
    if jobs_link:
        from app.worker.ats_board_scrapers import _extract_board_slug
        if _extract_board_slug(jobs_link):
            kind = "workday" if _extract_board_slug(jobs_link)[0] == "workday" else "ats"
            return SearchPlan(kind, board_url=jobs_link, note="jobs link points to an ATS")
        ok2, html2 = fetch(jobs_link)
        if ok2:
            pages.append((jobs_link, html2))

    for page_url, page_html in pages:
        ats = detect_ats_in_html(page_html)
        if ats:
            return ats

    for page_url, page_html in pages:
        template = find_search_form_template(page_html, page_url)
        if template and _template_works(template, probe_keyword, html_extractor, fetch) is True:
            return SearchPlan("form", template=template, note=f"search form on {page_url}")

    # Probe query parameters on ONE page only (the jobs page if we found one),
    # a few names only, and stop as soon as the site refuses requests: a probe
    # must never look like a crawl. The plan is cached for 7 days afterwards.
    probe_page = pages[-1][0]
    failures = 0
    for template in param_templates(probe_page)[:MAX_PARAM_PROBES]:
        result = _template_works(template, probe_keyword, html_extractor, fetch)
        if result is None:
            failures += 1
            if failures >= 2:
                break
            continue
        if result:
            return SearchPlan("param", template=template, note=f"probed {template}")

    return SearchPlan("page", note="no search found; extracting from the page")


def _template_works(template: str, keyword: str, html_extractor: HtmlExtractor, fetch: Fetcher) -> bool | None:
    """
    True when the keyword finds matching jobs and nonsense finds fewer.
    None when the page did not load (the caller counts these and gives up).
    """
    if not keyword:
        return False
    ok, html = fetch(fill_template(template, keyword))
    if not ok:
        return None
    hits = _kw_hits(html_extractor(html, fill_template(template, keyword)), keyword)
    if hits == 0:
        return False
    ok_n, html_n = fetch(fill_template(template, _NONSENSE))
    nonsense = len(html_extractor(html_n, fill_template(template, _NONSENSE))) if ok_n else 0
    return nonsense < hits


# ── Search ───────────────────────────────────────────────────────────────────

def _fetch_paginated_pages(
    base_url: str,
    html_extractor: HtmlExtractor,
    fetch: Fetcher,
    start_page: int = 1,
    max_pages: int = 2,
    seen: set[str] | None = None,
) -> list[dict]:
    """Fetch up to `max_pages` consecutive pages starting from `start_page`."""
    seen_urls = seen if seen is not None else set()
    collected: list[dict] = []
    cur_page = max(1, start_page)
    cur_url = apply_page_param(base_url, cur_page) if cur_page > 1 else base_url
    visited_page_urls: set[str] = set()

    for _ in range(max(1, max_pages)):
        if not cur_url or cur_url in visited_page_urls:
            break
        visited_page_urls.add(cur_url)
        ok, html = fetch(cur_url)
        if not ok or not html:
            break
        page_jobs = html_extractor(html, cur_url)
        new_on_page = 0
        for j in page_jobs:
            u = j.get("url")
            if u and u not in seen_urls:
                seen_urls.add(u)
                collected.append(j)
                new_on_page += 1
        next_page = cur_page + 1
        next_url = find_next_page_url(html, cur_url, next_page)
        if not next_url:
            break
        cur_url = next_url
        cur_page = next_page
        if new_on_page == 0:
            break
    return collected


def search_career_page(
    career_url: str,
    keywords: list[str],
    html_extractor: HtmlExtractor,
    fetch: Fetcher = _default_fetch,
    catalog_template: str | None = None,
    start_page: int = 1,
    max_pages: int = 2,
) -> tuple[SearchPlan, list[dict]]:
    """Search one careers URL with the user's keywords, supporting pagination."""
    from app.worker.ats_board_scrapers import try_fetch_ats_board_jobs

    kws = [k.strip() for k in keywords if k and k.strip()][:MAX_KEYWORDS_PER_SEARCH]
    plan = resolve_plan(career_url, kws[0] if kws else "", html_extractor, fetch, catalog_template)

    if plan.kind in ("ats", "workday"):
        jobs = try_fetch_ats_board_jobs(plan.board_url, [k.lower() for k in kws], start_page=start_page)
        if jobs is not None:
            return plan, jobs
        plan = SearchPlan("page", source_url=career_url, note="ATS API failed; page fallback")

    if plan.kind in ("form", "param") and kws:
        seen: set[str] = set()
        jobs: list[dict] = []
        for kw in kws:
            url = fill_template(plan.template, kw)
            jobs.extend(
                _fetch_paginated_pages(
                    url,
                    html_extractor,
                    fetch,
                    start_page=start_page,
                    max_pages=max_pages,
                    seen=seen,
                )
            )
        return plan, jobs

    return plan, _fetch_paginated_pages(
        career_url,
        html_extractor,
        fetch,
        start_page=start_page,
        max_pages=max_pages,
    )
