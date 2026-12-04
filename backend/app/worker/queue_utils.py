"""
Shared job queue utilities.

Centralises URL canonicalisation, job fingerprinting, and the dedup "seen
state" so a job is deduplicated identically whether it was discovered by a
Celery worker task (platform search, career-page scan, post-source scan) or
submitted by the Chrome extension via POST /jobs/queue/bulk.

Dedup layers (cheapest first):
  1. URL exact match — raw AND canonical form (tracking params stripped)
  2. Fingerprint hash — sha256(title|company|location), catches the same job
     posted across LinkedIn, Google Jobs and the company ATS
  3. Title+company exact match
  4. Title+company fuzzy match (difflib ≥ 88%) — catches re-worded repostings
"""
from __future__ import annotations

import difflib
import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

# How far back we look when checking for duplicate URLs / fingerprints.
# Applied URLs are always kept unbounded (we must never re-apply).
DEDUP_WINDOW = timedelta(days=90)

# Fuzzy matching is O(n) per listing — cap the comparison list.
_FUZZY_FP_LIMIT = 2000

# Tracking params added by job boards / affiliate links — strip before dedup.
# All entries lowercase: query keys are lowercased before membership checks.
_TRACKING_PARAMS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term",
    "ref", "refid", "trk", "trkcode", "trk_source", "trackingid",
    "gh_jid", "gh_src", "lever-source", "lever-origin",
    "jobid", "jd", "sid", "from", "via",
    "fbclid", "gclid", "msclkid",
})


_COPILOT_DOMAINS = (
    "linkedin.com",
    "internshala.com",
    "naukri.com",
    "myworkday.com",
    "workday.com",
    "indeed.com",
    "icims.com",
    "taleo.net",
    "acciojob.com",
)

_COPILOT_SOURCES = frozenset({
    "linkedin", "internshala", "naukri", "indeed", "acciojobs", "wellfound",
})


def classify_apply_mode(job_url: str, source: str | None = None) -> str:
    """
    Determine whether a job can be auto-applied in the background ('cloud')
    or requires the user's logged-in browser / Copilot ('copilot').
    """
    u = (job_url or "").lower()
    if any(dom in u for dom in _COPILOT_DOMAINS):
        return "copilot"
    # Public ATS boards (Greenhouse, Lever, Ashby, Google Forms, SmartRecruiters, career pages)
    # Ashby and SmartRecruiters build the application form with JavaScript in
    # the browser: the server-side cloud filler finds 0 fields there (verified
    # 2026-12-04), so those jobs go to the browser helper ("Open and fill").
    if any(js in u for js in ("ashbyhq.com", "smartrecruiters.com")):
        return "copilot"
    if any(pub in u for pub in ("greenhouse.io", "lever.co", "docs.google.com/forms", "jobvite.com")):
        return "cloud"
    if (source or "").lower() in _COPILOT_SOURCES:
        return "copilot"
    return "cloud"


def canonical_url(url: str) -> str:
    """Strip tracking/session params and trailing slashes for deduplication."""
    from urllib.parse import urlparse, urlencode, parse_qsl, urlunparse
    try:
        p = urlparse(url)
        clean_qs = urlencode(
            [(k, v) for k, v in parse_qsl(p.query) if k.lower() not in _TRACKING_PARAMS]
        )
        return urlunparse((p.scheme, p.netloc.lower(), p.path.rstrip("/"), "", clean_qs, ""))
    except Exception:
        return url


def job_fingerprint(title: str, company: str, location: str = "") -> str:
    """
    First 16 hex chars of sha256(norm_title|norm_company|norm_location).
    Catches the same job posted across LinkedIn, Google Jobs, and the company ATS.
    Not perfect (title wording varies) but eliminates obvious cross-platform dupes.
    """
    def _norm(s: str) -> str:
        s = s.lower().strip()
        s = re.sub(r"[^a-z0-9 ]", "", s)
        s = re.sub(r"\s+", " ", s)
        return s

    raw = f"{_norm(title)}|{_norm(company)}|{_norm(location)}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _title_fp(title: str | None, company: str | None) -> str:
    return f"{(title or '').lower().strip()}|{(company or '').lower().strip()}"


@dataclass
class SeenState:
    """Everything already known about a user's queue, for O(1)/bounded dedup."""

    seen_urls: set[str] = field(default_factory=set)   # raw + canonical forms
    fp_hashes: set[str] = field(default_factory=set)   # job_fingerprint() hashes
    fps: list[str] = field(default_factory=list)       # "title|company" for fuzzy match
    fp_set: set[str] = field(default_factory=set)      # exact-match view of fps

    # ── Builders ──────────────────────────────────────────────────────────────

    @classmethod
    def from_rows(cls, queued_urls, applied_urls, fp_rows, fp_hashes=()) -> "SeenState":
        state = cls()
        for u in queued_urls:
            state.seen_urls.add(u)
            state.seen_urls.add(canonical_url(u))
        for u in applied_urls:
            state.seen_urls.add(u)
            state.seen_urls.add(canonical_url(u))
        state.fp_hashes = {h for h in fp_hashes if h}
        for title, company in fp_rows:
            fp = _title_fp(title, company)
            state.fps.append(fp)
            state.fp_set.add(fp)
        return state

    # ── Checks ────────────────────────────────────────────────────────────────

    def is_url_seen(self, url: str) -> bool:
        return url in self.seen_urls or canonical_url(url) in self.seen_urls

    def is_fingerprint_seen(self, title: str, company: str, location: str = "") -> bool:
        return job_fingerprint(title, company, location) in self.fp_hashes

    def is_title_dup(self, title: str | None, company: str | None) -> bool:
        """Exact title|company match first, fuzzy (≥88%) as fallback."""
        if not title:
            return False
        fp = _title_fp(title, company)
        if fp in self.fp_set:
            return True
        return any(
            difflib.SequenceMatcher(None, fp, ex).ratio() >= 0.88
            for ex in self.fps if ex
        )

    # ── Mutation ──────────────────────────────────────────────────────────────

    def add(self, url: str, title: str = "", company: str = "", location: str = "") -> None:
        """Record a newly staged job so later listings in the same batch dedup against it."""
        self.seen_urls.add(url)
        self.seen_urls.add(canonical_url(url))
        self.fp_hashes.add(job_fingerprint(title, company, location))
        if title:
            fp = _title_fp(title, company)
            self.fps.append(fp)
            self.fp_set.add(fp)


def _seen_state_queries(user_id: str):
    """The four queries every builder runs, kept in one place."""
    from sqlalchemy import select
    from app.models.job_search import QueuedJob
    from app.models.application import Application

    cutoff = datetime.utcnow() - DEDUP_WINDOW
    return (
        select(QueuedJob.job_url)
        .where(QueuedJob.user_id == user_id)
        .where(QueuedJob.queued_at >= cutoff),
        select(Application.job_url).where(Application.user_id == user_id),
        select(QueuedJob.job_title, QueuedJob.company_name)
        .where(QueuedJob.user_id == user_id)
        .where(QueuedJob.queued_at >= cutoff)
        .order_by(QueuedJob.queued_at.desc())
        .limit(_FUZZY_FP_LIMIT),
        select(QueuedJob.job_fingerprint)
        .where(QueuedJob.user_id == user_id)
        .where(QueuedJob.queued_at >= cutoff)
        .where(QueuedJob.job_fingerprint.isnot(None)),
    )


def build_seen_state(db, user_id: str) -> SeenState:
    """Load dedup state with a sync SQLAlchemy session (Celery workers)."""
    q_urls, q_applied, q_fps, q_hashes = _seen_state_queries(user_id)
    return SeenState.from_rows(
        queued_urls=db.execute(q_urls).scalars().all(),
        applied_urls=db.execute(q_applied).scalars().all(),
        fp_rows=db.execute(q_fps).all(),
        fp_hashes=db.execute(q_hashes).scalars().all(),
    )


async def build_seen_state_async(db, user_id: str) -> SeenState:
    """Load dedup state with an AsyncSession (API routes)."""
    q_urls, q_applied, q_fps, q_hashes = _seen_state_queries(user_id)
    return SeenState.from_rows(
        queued_urls=(await db.execute(q_urls)).scalars().all(),
        applied_urls=(await db.execute(q_applied)).scalars().all(),
        fp_rows=(await db.execute(q_fps)).all(),
        fp_hashes=(await db.execute(q_hashes)).scalars().all(),
    )


def passes_search_filters(
    title: str | None,
    company: str | None,
    blacklist: set[str],
    expanded_kw: set[str],
    exp_levels: list[str],
    user_cats: set[str],
) -> bool:
    """
    True if this job passes all keyword/level/category/blacklist filters.

    Mirrors the logic in _queue_listings so extension-submitted jobs
    go through identical filtering as worker-discovered jobs.
    """
    from app.worker.job_filters import (
        title_matches_keywords, level_matches_config, category_excluded,
    )

    if company and company.lower() in blacklist:
        return False
    if title:
        if expanded_kw and not title_matches_keywords(title, expanded_kw):
            return False
        if exp_levels and not level_matches_config(title, exp_levels):
            return False
        if category_excluded(title, user_cats, expanded_kw):
            return False
    return True
