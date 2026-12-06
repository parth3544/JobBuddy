"""
Celery task definitions for the job auto-search queue.

TASK FLOW:
  [Celery Beat every 6h]
       │
       ▼
  search_all_users_task()          ← scans all enabled search configs
       │
       ▼ (one task per user)
  search_linkedin_jobs_task(user_id)  ← scrapes LinkedIn, deduplicates, queues jobs
       │
       ▼ (one task per new job URL)
  process_queued_job_task(queued_job_id)  ← applies via AI agent (CLI path, no browser)
  [OR: Chrome extension polls /jobs/queue and applies with browser context]

WHY TWO APPLY PATHS?
  The AI agent can answer form fields (text, dropdowns, radios) without a
  browser. But actually submitting to LinkedIn requires the real DOM — the
  extension handles that. So this task fills the fields and stores the
  answers; the user's extension picks them up and submits.
"""
import hashlib
import uuid
from types import SimpleNamespace
import logging
import re
from datetime import datetime, date, timedelta

from sqlalchemy import create_engine, select, and_, update, or_
from sqlalchemy.orm import Session

from app.worker.celery_app import celery_app
from app.worker.linkedin_scraper import search_jobs as linkedin_search, RateLimitError
import app.worker.indeed_scraper as indeed_scraper
import app.worker.internshala_scraper as internshala_scraper
import app.worker.acciojobs_scraper as acciojobs_scraper
import app.worker.google_jobs_scraper as google_jobs_scraper
import app.worker.wellfound_scraper as wellfound_scraper
import app.worker.naukri_scraper as naukri_scraper
import app.worker.post_sources_scraper as post_sources_scraper
import app.worker.startup_scrapers as startup_scrapers
from app.worker.job_filters import (
    expand_keywords, title_matches_keywords, level_matches_config,
    infer_user_categories, category_excluded, job_passes_filters,
    detect_level, is_garbage_title, location_is_foreign_for_config,
    experience_to_level,
)
from app.worker.location_matcher import location_matches_config, split_config_locations
from app.worker.job_filters import resolve_level
from app.config import settings
from app.services.autopilot_policy import (
    HOLD_PREFIX,
    AutopilotSettings,
    match_hold_reason,
    normalize_company,
    scheduler_hold_reason,
    split_unsafe_answers,
)
from app.services.apply_quota import (
    DEFAULT_MAX_DAILY,
    mark_claimed,
    release_slot_stmt,
    remaining_slots,
    reserve_slot_stmt,
)

logger = logging.getLogger(__name__)


# Sync SQLAlchemy engine — created ONCE at module load, shared across all tasks.
# Creating a new engine per task leaks connections because each engine manages
# its own pool and is never cleaned up.
_SYNC_DB_URL = settings.database_url.replace(
    "postgresql+asyncpg://", "postgresql+psycopg2://"
).replace("postgresql+aiosqlite://", "sqlite:///")

_engine = create_engine(
    _SYNC_DB_URL,
    pool_pre_ping=True,
    pool_size=1,
    max_overflow=1,
    pool_timeout=15,
    pool_recycle=180,
)


def _sync_session() -> Session:
    return Session(_engine)


# Dedup primitives live in queue_utils so worker tasks and API routes share them.
from app.worker.queue_utils import (
    build_seen_state, job_fingerprint as _job_fingerprint,
)


def _location_matches_score(job_location: str, cfg_location: str, remote_only: bool) -> int:
    """Return +25 for exact city/alias match, +15 for remote, 0 otherwise."""
    if not job_location:
        return 0
    jl = job_location.lower()
    if "remote" in jl or "work from home" in jl or "wfh" in jl:
        return 20 if remote_only else 15
    if not cfg_location:
        return 0
    cl = cfg_location.lower().strip()
    aliases = {cl}
    if "gurugram" in cl or "gurgaon" in cl:
        aliases.update({"gurugram", "gurgaon"})
    if "bengaluru" in cl or "bangalore" in cl:
        aliases.update({"bengaluru", "bangalore"})
    if any(tok in jl for tok in aliases if len(tok) >= 3):
        return 25
    # Check primary city token before comma
    city = cl.split(",")[0].strip()
    if len(city) >= 3 and city in jl:
        return 25
    return 0


def _compute_priority(
    easy_apply: bool,
    salary_text: str,
    salary_min_cfg: int | None,
    source: str,
    title: str,
    expanded_kw: set[str],
    from_ats: bool = False,
    *,
    job_location: str = "",
    cfg_location: str = "",
    remote_only: bool = False,
    company_name: str = "",
    user_skills: list[str] | None = None,
    job_skills: list[str] | None = None,
    description: str = "",
    posted_at: datetime | None = None,
) -> int:
    """
    Score 0–100. Higher = show first in the Available Jobs queue.

    +25  location exact match (or +15/+20 remote)
    +25  resume/profile skill overlap (up to 5 matched skills × 5)
    +15  easy_apply (no external ATS form to navigate)
    +15  salary clearly meets user minimum
    +15  keyword exact match in title (not just generic-tech bypass)
    +10  ATS source (Greenhouse/Lever/Ashby) or +5 career page
    + 5  complete company name (-10 if missing)
    +15  posted in the last 3 days (+10 ≤7 days, +5 ≤14 days, -10 older than 45 days)
    """
    score = 0
    if easy_apply:
        score += 15
    if salary_text and salary_min_cfg:
        nums = re.findall(r"[\d,]+", salary_text.replace(",", ""))
        for n in nums:
            try:
                v = int(n)
                if v >= salary_min_cfg or v * 1000 >= salary_min_cfg:
                    score += 15
                    break
            except ValueError:
                pass
    if title and expanded_kw:
        t = title.lower()
        if any(kw in t for kw in expanded_kw if " " in kw):
            score += 15
    score += _location_matches_score(job_location, cfg_location, remote_only)

    if user_skills:
        haystack = f"{title} {' '.join(job_skills or [])} {description[:3000]}".lower()
        job_skill_set = {s.lower() for s in (job_skills or [])}
        matched = sum(
            1
            for s in user_skills
            if s and (s.lower() in job_skill_set or (len(s) >= 2 and s.lower() in haystack))
        )
        score += min(25, matched * 5)

    if company_name and company_name.strip():
        score += 5
    else:
        score -= 10

    if source == "career_page":
        score += 10 if from_ats else 5

    # Fresh postings first: early applicants get read. Stale ones sink.
    if posted_at is not None:
        age_days = (datetime.utcnow() - posted_at).total_seconds() / 86400
        if age_days <= 3:
            score += 15
        elif age_days <= 7:
            score += 10
        elif age_days <= 14:
            score += 5
        elif age_days > 45:
            score -= 10
    return max(0, min(score, 100))


# In-process cache for career-page LLM extraction results.
# Key: sha256(url + html[:2000])[:16].  Evicted at process restart.
_career_page_cache: dict[str, list[dict]] = {}


# ─── Beat tasks ───────────────────────────────────────────────────────────────

@celery_app.task(name="app.worker.tasks.search_all_users_task")
def search_all_users_task() -> dict:
    """
    Celery Beat entry point — runs every hour, dispatches per-user search tasks.

    Each user's search_interval_hours setting is respected: a user configured
    for 12h won't be searched again until 12h have passed since last_run_at.
    Beat fires hourly so the granularity is 1 hour.
    """
    from app.models.job_search import JobSearchConfig

    dispatched = 0
    skipped = 0
    now = datetime.utcnow()

    with _sync_session() as db:
        configs = db.execute(
            select(JobSearchConfig).where(JobSearchConfig.enabled == True)  # noqa: E712
        ).scalars().all()
        for cfg in configs:
            interval_h = cfg.search_interval_hours or 6
            cutoff_time = now - timedelta(hours=interval_h)
            # Claim pattern: atomically stamp last_run_at so a second Beat instance
            # sees rowcount == 0 and skips.  Core UPDATE leaves cfg.last_run_at at
            # its old value in the ORM identity map — we use that as the rollback value.
            previous_last_run = cfg.last_run_at
            result = db.execute(
                update(JobSearchConfig)
                .where(
                    and_(
                        JobSearchConfig.user_id == cfg.user_id,
                        or_(
                            JobSearchConfig.last_run_at == None,  # noqa: E711
                            JobSearchConfig.last_run_at <= cutoff_time,
                        ),
                    )
                )
                .values(last_run_at=now)
            )
            if result.rowcount == 0:
                skipped += 1
                continue
            try:
                search_all_platforms_task.delay(str(cfg.user_id))
            except Exception as exc:
                # Broker unavailable — revert the claim so the user is retried next tick
                logger.error(
                    "search dispatch failed for user %s, reverting claim: %s",
                    cfg.user_id, exc,
                )
                db.execute(
                    update(JobSearchConfig)
                    .where(JobSearchConfig.user_id == cfg.user_id)
                    .values(last_run_at=previous_last_run)
                )
                skipped += 1
                continue
            dispatched += 1
        db.commit()

    logger.info("search_all_users_task: dispatched=%d skipped=%d", dispatched, skipped)
    return {"dispatched": dispatched}


# ─── Per-user search ──────────────────────────────────────────────────────────
# NOTE: reset_daily_counters_task removed — daily_apply_count is reset lazily
# inside process_queued_job_task when user.last_apply_reset.date() < today.

@celery_app.task(
    name="app.worker.tasks.search_linkedin_jobs_task",
    bind=True,
    max_retries=3,
    default_retry_delay=60 * 10,  # 10 min backoff on rate limit
)
def search_linkedin_jobs_task(self, user_id: str) -> dict:
    """Search LinkedIn only — kept for backward-compat. Prefer search_all_platforms_task."""
    from app.models.job_search import JobSearchConfig, QueuedJob

    with _sync_session() as db:
        cfg = db.execute(
            select(JobSearchConfig).where(JobSearchConfig.user_id == user_id)
        ).scalar_one_or_none()

        if not cfg or not cfg.keywords:
            return {"skipped": "config disabled or no keywords"}

        try:
            listings = linkedin_search(
                keywords=cfg.keywords,
                location=cfg.location,
                experience_levels=cfg.experience_levels,
                remote_only=bool(cfg.remote_only),
                max_results=100,
            )
        except RateLimitError as exc:
            raise self.retry(exc=exc)

        new_ids = _queue_listings(db, user_id, listings, "linkedin", cfg)
        cfg.last_run_at = datetime.utcnow()
        db.commit()

    for job_id in new_ids:
        enrich_queued_job_task.delay(job_id, user_id)

    logger.info("search_linkedin_jobs_task user=%s: found=%d staged=%d", user_id, len(listings), len(new_ids))
    return {"found": len(listings), "staged": len(new_ids)}


def _scrape_platform_for_location(
    platform: str, cfg, db, target_location: str | None, start_page: int = 1
) -> list:
    """Run the scraper for one platform and one target location. Returns raw listings."""
    search_days: int = getattr(cfg, "search_days", 7) or 7

    if platform == "linkedin":
        return linkedin_search(
            keywords=cfg.keywords,
            location=target_location,
            experience_levels=cfg.experience_levels,
            remote_only=bool(cfg.remote_only),
            max_results=100,
            search_days=search_days,
            start_page=start_page,
        )
    if platform == "internshala":
        return internshala_scraper.search_jobs(
            keywords=cfg.keywords,
            location=target_location,
            job_types=cfg.job_types or [],
            remote_only=cfg.remote_only,
            salary_min=cfg.salary_min,
            salary_currency=cfg.salary_currency or "USD",
            experience_levels=cfg.experience_levels or [],
            max_results=25,
            enrich=False,  # enrich_queued_job_task enriches surviving jobs in parallel
            start_page=start_page,
        )
    if platform == "acciojobs":
        from app.models.profile import LLMSettings as _LLMSettings
        from app.services.crypto import decrypt_for_user as _decrypt_for_user
        llm_row = db.execute(
            select(_LLMSettings).where(_LLMSettings.user_id == cfg.user_id)
        ).scalar_one_or_none()
        acciojobs_token = None
        if llm_row and llm_row.encrypted_acciojobs_token:
            acciojobs_token = _decrypt_for_user(llm_row.encrypted_acciojobs_token, cfg.user_id)
        return acciojobs_scraper.search_jobs(
            keywords=cfg.keywords,
            location=target_location,
            max_results=50,
            experience_levels=cfg.experience_levels or [],
            session_token=acciojobs_token,
            start_page=start_page,
        )
    if platform == "naukri":
        return naukri_scraper.search_jobs(
            keywords=cfg.keywords,
            location=target_location,
            max_results=50,
            experience_levels=cfg.experience_levels or [],
            remote_preferred=bool(cfg.remote_only),
            search_days=search_days,
            enrich=False,
            start_page=start_page,
        )
    if platform == "indeed":
        from app.models.profile import LLMSettings as _LLMSettings
        from app.services.crypto import decrypt_for_user as _decrypt_for_user
        _llm = db.execute(
            select(_LLMSettings).where(_LLMSettings.user_id == cfg.user_id)
        ).scalar_one_or_none()
        _serp_key = None
        if _llm and _llm.encrypted_serpapi_key:
            _serp_key = _decrypt_for_user(_llm.encrypted_serpapi_key, cfg.user_id)
        return indeed_scraper.search_jobs(
            keywords=cfg.keywords,
            location=target_location,
            max_results=50,
            remote_only=bool(cfg.remote_only),
            experience_levels=cfg.experience_levels or [],
            serpapi_key=_serp_key,
            search_days=search_days,
        )
    if platform == "wellfound":
        from app.models.profile import LLMSettings as _LLMSettings
        from app.services.crypto import decrypt_for_user as _decrypt_for_user
        _llm = db.execute(
            select(_LLMSettings).where(_LLMSettings.user_id == cfg.user_id)
        ).scalar_one_or_none()
        _wf_token = None
        if _llm and _llm.encrypted_wellfound_token:
            _wf_token = _decrypt_for_user(_llm.encrypted_wellfound_token, cfg.user_id)
        return wellfound_scraper.search_jobs(
            keywords=cfg.keywords,
            location=target_location,
            max_results=50,
            experience_levels=cfg.experience_levels or [],
            remote_preferred=bool(cfg.remote_only),
            bearer_token=_wf_token,
            start_page=start_page,
        )
    if platform == "ycombinator":
        return startup_scrapers.search_ycombinator(
            keywords=cfg.keywords,
            location=target_location,
            remote_only=bool(cfg.remote_only),
        )
    if platform == "remoteok":
        return startup_scrapers.search_remoteok(
            keywords=cfg.keywords,
            location=target_location,
            remote_only=bool(cfg.remote_only),
        )
    if platform == "himalayas":
        return startup_scrapers.search_himalayas(
            keywords=cfg.keywords,
            location=target_location,
            remote_only=bool(cfg.remote_only),
        )
    if platform == "google":
        from app.models.profile import LLMSettings as _LLMSettings
        from app.services.crypto import decrypt_for_user as _decrypt_for_user
        llm_row = db.execute(
            select(_LLMSettings).where(_LLMSettings.user_id == cfg.user_id)
        ).scalar_one_or_none()
        serpapi_key = None
        if llm_row and llm_row.encrypted_serpapi_key:
            serpapi_key = _decrypt_for_user(llm_row.encrypted_serpapi_key, cfg.user_id)
        return google_jobs_scraper.search_jobs(
            keywords=cfg.keywords,
            location=target_location,
            max_results=25,
            serpapi_key=serpapi_key,
            experience_levels=cfg.experience_levels or [],
            remote_preferred=bool(cfg.remote_only),
            search_days=search_days,
            start_page=start_page,
        )
    return []  # unknown / not-yet-supported platform


def _scrape_platform(platform: str, cfg, db, start_page: int = 1) -> list:
    """Run the scraper for one platform across all configured locations."""
    locations = split_config_locations(cfg.location) or [None]
    if len(locations) == 1:
        return _scrape_platform_for_location(platform, cfg, db, locations[0], start_page=start_page)

    combined: list = []
    seen_urls: set[str] = set()
    for loc in locations:
        for item in _scrape_platform_for_location(platform, cfg, db, loc, start_page=start_page):
            url = item.get("job_url") if isinstance(item, dict) else getattr(item, "job_url", None)
            if url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)
            combined.append(item)
    return combined


# ── Problem 3 fix: each platform runs as its own Celery task so they execute in
# parallel instead of sequentially.  search_all_platforms_task is now just a
# coordinator that dispatches and returns immediately.

# Flag helpers live in app/services/search_flags.py so the API can use them
# without importing this module. Re-exported here for existing callers.
from app.services.search_flags import (  # noqa: E402
    SEARCH_ACTIVE_TTL_SEC as _SEARCH_ACTIVE_TTL_SEC,
    decrement_search_active,
    is_search_active,
    mark_search_active,
    redis_client as _redis_client,
)


def _filter_runnable_platforms(platforms: list[str], db, user_id) -> tuple[list[str], list[str]]:
    """
    Skip platforms that reliably hit CAPTCHA/Cloudflare or return empty without
    user-supplied API credentials (google/indeed without SerpAPI, acciojobs without token).
    """
    from app.models.profile import LLMSettings

    llm_row = db.execute(
        select(LLMSettings).where(LLMSettings.user_id == user_id)
    ).scalar_one_or_none()
    has_serp = bool(llm_row and getattr(llm_row, "encrypted_serpapi_key", None))
    has_accio = bool(llm_row and getattr(llm_row, "encrypted_acciojobs_token", None))

    runnable: list[str] = []
    skipped: list[str] = []
    for p in platforms:
        if p in ("google", "indeed") and not has_serp:
            skipped.append(p)
        elif p == "acciojobs" and not has_accio:
            skipped.append(p)
        else:
            runnable.append(p)
    return runnable, skipped


@celery_app.task(
    name="app.worker.tasks.search_platform_task",
    bind=True,
    max_retries=1,
    default_retry_delay=60 * 10,
)
def search_platform_task(self, user_id: str, platform: str) -> dict:
    """Search a single platform — pool-first + paginated shared query cursor."""
    from app.models.job_search import JobSearchConfig
    from app.services.job_pool import (
        acquire_scrape_plan,
        advance_search_cursor,
        compute_search_signature,
        match_pool_jobs_for_user,
        upsert_pooled_jobs,
    )

    try:
        with _sync_session() as db:
            cfg = db.execute(
                select(JobSearchConfig).where(JobSearchConfig.user_id == user_id)
            ).scalar_one_or_none()
            if not cfg or not cfg.keywords:
                return {"skipped": "no config"}

            # 1. Serve unseen matching jobs from the shared internal job pool first
            pool_pending_ids, pool_ready_count = match_pool_jobs_for_user(db, user_id, platform, cfg)

            # 2. Check if this normalized search config was recently scraped by another user
            sig = compute_search_signature(
                platform,
                list(cfg.keywords or []),
                location=cfg.location,
                remote_only=bool(cfg.remote_only),
                search_days=getattr(cfg, "search_days", 7) or 7,
            )
            should_scrape, start_page = acquire_scrape_plan(db, sig, platform)

            listings: list = []
            scraped_pending_ids: list[str] = []
            if should_scrape:
                try:
                    listings = _scrape_platform(platform, cfg, db, start_page=start_page)
                except RateLimitError as exc:
                    db.commit()
                    for job_id in pool_pending_ids:
                        enrich_queued_job_task.delay(job_id, user_id)
                    raise self.retry(exc=exc)
                except Exception as exc:
                    logger.warning("%s search failed user=%s: %s", platform, user_id, exc)
                    db.commit()
                    for job_id in pool_pending_ids:
                        enrich_queued_job_task.delay(job_id, user_id)
                    return {"platform": platform, "error": str(exc), "pool_staged": len(pool_pending_ids) + pool_ready_count}

                new_pool_count, _ = upsert_pooled_jobs(db, listings, platform)
                advance_search_cursor(db, sig, platform, len(listings), new_pool_count)
                scraped_pending_ids = _queue_listings(db, user_id, listings, platform, cfg)

            db.commit()

        all_pending = [*pool_pending_ids, *scraped_pending_ids]
        for job_id in all_pending:
            enrich_queued_job_task.delay(job_id, user_id)

        total_staged = len(all_pending) + pool_ready_count
        logger.info(
            "search_platform_task user=%s platform=%s pool_hit=%s page=%d found=%d staged=%d",
            user_id, platform, not should_scrape, start_page, len(listings), total_staged,
        )
        return {
            "platform": platform,
            "pool_hit": not should_scrape,
            "page": start_page,
            "found": len(listings),
            "staged": total_staged,
        }
    finally:
        decrement_search_active(user_id)


@celery_app.task(
    name="app.worker.tasks.search_all_platforms_task",
    bind=True,
    max_retries=2,
    default_retry_delay=60 * 5,
)
def search_all_platforms_task(self, user_id: str) -> dict:
    """
    Dispatch per-platform search tasks in parallel (Celery group).
    Skips keyless CAPTCHA-blocked platforms (google/indeed/acciojobs) so
    background runs stay fast and reliable.
    """
    from celery import group as celery_group
    from app.models.job_search import JobSearchConfig

    with _sync_session() as db:
        cfg = db.execute(
            select(JobSearchConfig).where(JobSearchConfig.user_id == user_id)
        ).scalar_one_or_none()
        if not cfg or not cfg.keywords:
            decrement_search_active(user_id)
            return {"skipped": "no config or no keywords"}
        raw_active = list(cfg.platforms or ["linkedin"])
        active, skipped_no_key = _filter_runnable_platforms(raw_active, db, cfg.user_id)
        pkgs = getattr(cfg, "career_page_packages", None)
        has_career_urls = bool(cfg.career_page_urls) or (pkgs is None or len(pkgs) > 0)
        cfg.last_run_at = datetime.utcnow()
        db.commit()

    if skipped_no_key:
        logger.info(
            "search_all_platforms_task user=%s: skipped keyless platforms=%s",
            user_id, skipped_no_key,
        )

    if not active and not has_career_urls:
        decrement_search_active(user_id)
        return {"skipped": "no runnable platforms", "skipped_no_key": skipped_no_key}

    # One "searching" count per running task, career pages included, so the
    # UI keeps polling until every source has saved its jobs.
    mark_search_active(user_id, len(active) + (1 if has_career_urls else 0))
    if active:
        celery_group(search_platform_task.s(user_id, p) for p in active).delay()

    # Career pages are part of the user's search config too — scan them on the
    # same schedule.  Post sources stay manual-only: their X-Ray search burns
    # ~10 SerpAPI calls per keyword per run, which would drain the free tier.
    if has_career_urls:
        scan_career_pages_task.delay(user_id, track_active=True)
        active = active + ["career_pages"]

    logger.info("search_all_platforms_task user=%s: dispatched=%s", user_id, active)
    return {"dispatched": active, "skipped_no_key": skipped_no_key}


def _queue_listings(db, user_id: str, listings, source: str, cfg) -> list[str]:
    """
    Deduplicate, filter, and stage new job listings as pending_enrichment.

    ETL flow:
      Extract  — scraper already ran (listings = raw search-result cards)
      Transform — dedup + basic keyword/level/blacklist filter here
      Load      — enrich_queued_job_task does detail-page fetch + config recheck,
                  then flips status from "pending_enrichment" → "queued" | "skipped"

    Returns list of newly inserted job IDs (so caller can dispatch enrichment tasks).

    Deduplication layers (see queue_utils.SeenState):
    1. URL exact match — raw + canonical (against queue + applied)
    2. Cross-platform fingerprint hash (title+company+location)
    3. Title+company exact / fuzzy match (catches re-worded repostings)
    """
    import uuid as _uuid
    from datetime import datetime as _dt
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from app.models.job_search import QueuedJob
    from app.models.profile import UserProfile
    from app.worker.job_filters import extract_user_degree_rank, _check_degree_eligibility

    profile_row = db.execute(
        select(UserProfile).where(UserProfile.user_id == user_id)
    ).scalar_one_or_none()
    user_degree_rank = extract_user_degree_rank(profile_row)

    seen = build_seen_state(db, user_id)
    blacklist = {c.lower() for c in (cfg.company_blacklist or [])}
    expanded_kw = expand_keywords([k.lower() for k in (cfg.keywords or [])])
    exp_levels = list(cfg.experience_levels or [])
    user_cats = infer_user_categories(expanded_kw)

    cfg_location = cfg.location or ""
    rejected: dict[str, int] = {
        "no_url":           0,
        "url_dup":          0,
        "garbage":          0,
        "blacklist":        0,
        "foreign_location": 0,
        "kw_mismatch":      0,
        "level_reject":     0,
        "degree_reject":    0,
        "category":         0,
        "title_dup":        0,
    }
    staged_ids: list[str] = []

    logger.info(
        "[%s] queue_listings start: source=%s input=%d seen_urls=%d fingerprints=%d",
        user_id, source, len(listings), len(seen.seen_urls), len(seen.fps),
    )

    for listing in listings:
        title   = listing.title or ""
        company = getattr(listing, "company", "") or ""

        if not listing.url:
            rejected["no_url"] += 1
            logger.debug("[%s][%s] REJECT no_url: %r @ %r", user_id, source, title, company)
            continue

        if is_garbage_title(title):
            rejected["garbage"] += 1
            logger.info("[%s][%s] REJECT garbage_title: %r", user_id, source, title[:80])
            continue

        if seen.is_url_seen(listing.url):
            rejected["url_dup"] += 1
            logger.debug("[%s][%s] REJECT url_dup: %r @ %r", user_id, source, title, company)
            continue

        # Cross-platform fingerprint dedup: catches same job from LinkedIn + Indeed + ATS
        listing_loc_early = getattr(listing, "location", "") or ""
        if seen.is_fingerprint_seen(title, company, listing_loc_early):
            rejected["url_dup"] += 1
            logger.debug("[%s][%s] REJECT fingerprint_dup: %r @ %r", user_id, source, title, company)
            continue

        if company and company.lower() in blacklist:
            rejected["blacklist"] += 1
            logger.info("[%s][%s] REJECT blacklist: %r @ %r", user_id, source, title, company)
            continue

        # Hard location filter: check configured city/metro cluster, fuzzy match,
        # country guard, and remote_only.
        listing_loc = getattr(listing, "location", "") or ""
        loc_ok, loc_reason = location_matches_config(
            listing_loc, cfg_location, remote_only=bool(getattr(cfg, "remote_only", False))
        )
        if not loc_ok:
            rejected["foreign_location"] += 1
            logger.info("[%s][%s] REJECT location: %r (%s)", user_id, source, title, loc_reason)
            continue

        if title:
            if not title_matches_keywords(title, expanded_kw):
                rejected["kw_mismatch"] += 1
                logger.debug("[%s][%s] REJECT kw_mismatch: %r (kw=%s)", user_id, source, title, list(expanded_kw)[:5])
                continue

            if exp_levels and not level_matches_config(title, exp_levels):
                rejected["level_reject"] += 1
                logger.debug("[%s][%s] REJECT level: %r (want=%s)", user_id, source, title, exp_levels)
                continue

            deg_ok, deg_reason = _check_degree_eligibility(
                title, getattr(listing, "description", "") or "", user_degree_rank
            )
            if not deg_ok:
                rejected["degree_reject"] += 1
                logger.info("[%s][%s] REJECT degree: %r (%s)", user_id, source, title, deg_reason)
                continue

            if category_excluded(title, user_cats, expanded_kw):
                rejected["category"] += 1
                logger.info("[%s][%s] REJECT category: %r @ %r", user_id, source, title, company)
                continue

            if seen.is_title_dup(title, company):
                rejected["title_dup"] += 1
                logger.debug("[%s][%s] REJECT title_dup: %r @ %r", user_id, source, title, company)
                continue

        salary  = getattr(listing, "salary", "") or ""
        snippet = getattr(listing, "description", "") or ""
        # Some scrapers (Naukri, Internshala) already extract experience from the
        # search-result card.  Store it now so the enricher can use it for filtering
        # even when the detail page can't be fetched (JS-rendered, blocked, etc.).
        raw_exp = getattr(listing, "experience", "") or ""
        listing_loc = getattr(listing, "location", "") or ""
        fingerprint = _job_fingerprint(title, company, listing_loc)
        is_easy = source == "linkedin"
        priority = _compute_priority(
            easy_apply=is_easy,
            salary_text=salary,
            salary_min_cfg=getattr(cfg, "salary_min", None),
            source=source,
            title=title,
            expanded_kw=expanded_kw,
            job_location=listing_loc,
            cfg_location=cfg_location,
            remote_only=bool(getattr(cfg, "remote_only", False)),
            company_name=company,
        )
        new_id = _uuid.uuid4()
        result = db.execute(
            pg_insert(QueuedJob.__table__).values(
                id=new_id,
                user_id=user_id,
                job_url=listing.url,
                job_title=title or None,
                company_name=company or None,
                location=listing_loc or None,
                salary_text=salary or None,
                description_snippet=(snippet[:300] if snippet else None),
                experience_years=(raw_exp[:100] if raw_exp else None),
                easy_apply=is_easy,
                source=source,
                job_fingerprint=fingerprint,
                priority_score=priority,
                # ETL: stage as pending_enrichment; enrich_queued_job_task
                # will fetch the detail page, re-check config, then flip to "queued"
                status="pending_enrichment",
                enrich_status="pending",
                queued_at=_dt.utcnow(),
            ).on_conflict_do_nothing(index_elements=["user_id", "job_url"])
        )
        if result.rowcount:
            staged_ids.append(str(new_id))
        seen.add(listing.url, title, company, listing_loc)
        logger.debug("[%s][%s] STAGED (pending_enrichment): %r @ %r", user_id, source, title, company)

    logger.info(
        "[%s][%s] queue_listings done: input=%d staged=%d rejected=%s",
        user_id, source, len(listings), len(staged_ids), rejected,
    )
    return staged_ids


# ─── ETL: enrich a single staged job ─────────────────────────────────────────

@celery_app.task(name="app.worker.tasks.revalidate_queued_jobs_task")
def revalidate_queued_jobs_task() -> dict:
    """
    Queue hygiene sweeper (Beat, every 6h). Two passes:

    1. Expiry: queued jobs older than 30 days are auto-skipped — even if the
       page still loads, a month-old posting is noise.
    2. Closed check: re-fetch queued job pages not validated in the last
       2 days (capped per run); mark skipped when the page says applications
       are closed or returns 404/410. Catches jobs that closed AFTER queuing —
       Google Forms and career-page jobs never go through enrichment at all.

    enriched_at doubles as "last time we fetched this page", so each run
    naturally rotates through the queue instead of rechecking the same rows.
    """
    from app.models.job_search import QueuedJob
    from app.worker.job_enricher import check_job_closed
    import time as _time

    _MAX_AGE = timedelta(days=30)
    _RECHECK_AFTER = timedelta(days=2)
    _MAX_CHECKS_PER_RUN = 40

    now = datetime.utcnow()
    expired = 0
    requeued = 0
    with _sync_session() as db:
        result = db.execute(
            update(QueuedJob)
            .where(QueuedJob.status == "queued")
            .where(QueuedJob.queued_at <= now - _MAX_AGE)
            .values(status="skipped", error_message="Expired: queued over 30 days ago")
        )
        expired = result.rowcount

        # Recover jobs stranded in 'applying' — the extension claimed them but
        # never reported done/failed (crashed worker, killed tab, logout).
        # Every claim path stamps processed_at via apply_quota.mark_claimed, so
        # the claim age is processed_at. The NULL branch only catches rows
        # claimed by older code that did not stamp the claim time.
        result = db.execute(
            update(QueuedJob)
            .where(QueuedJob.status == "applying")
            .where(
                or_(
                    QueuedJob.processed_at <= now - timedelta(hours=1),
                    and_(
                        QueuedJob.processed_at == None,  # noqa: E711
                        QueuedJob.queued_at <= now - timedelta(hours=1),
                    ),
                )
            )
            .values(status="queued", processed_at=None, error_message=None)
        )
        requeued = result.rowcount
        db.commit()

        recheck_cutoff = now - _RECHECK_AFTER
        rows = db.execute(
            select(QueuedJob.id, QueuedJob.job_url)
            .where(QueuedJob.status == "queued")
            .where(
                or_(
                    QueuedJob.enriched_at == None,  # noqa: E711
                    QueuedJob.enriched_at <= recheck_cutoff,
                )
            )
            .order_by(QueuedJob.enriched_at.asc().nullsfirst())
            .limit(_MAX_CHECKS_PER_RUN)
        ).all()

    closed = 0
    checked = 0
    for job_id, job_url in rows:
        verdict = check_job_closed(job_url)
        checked += 1
        with _sync_session() as db:
            job = db.get(QueuedJob, job_id)
            if not job or job.status != "queued":
                continue
            job.enriched_at = datetime.utcnow()  # validated just now
            if verdict is True:
                job.status = "skipped"
                job.error_message = "Closed: page says no longer accepting / link dead"
                closed += 1
                logger.info("revalidate CLOSED job=%s url=%s", job_id, job_url[:70])
            db.commit()
        _time.sleep(1)  # polite gap between fetches

    logger.info(
        "revalidate_queued_jobs_task: expired=%d requeued_stuck_applying=%d checked=%d closed=%d",
        expired, requeued, checked, closed,
    )
    return {"expired": expired, "requeued": requeued, "checked": checked, "closed": closed}


@celery_app.task(name="app.worker.tasks.requeue_stale_enrichment_task")
def requeue_stale_enrichment_task() -> dict:
    """
    Self-healing sweeper (Beat, every 15 min).

    A job stays enrich_status='pending' forever if its enrich task message was
    lost — worker restart mid-task, broker hiccup, or a dispatch that never
    happened. Re-dispatch anything pending for over 15 minutes; the enrich
    task's own attempt cap (3) prevents infinite loops.
    """
    from app.models.job_search import QueuedJob

    stale_cutoff = datetime.utcnow() - timedelta(minutes=15)
    with _sync_session() as db:
        rows = db.execute(
            select(QueuedJob.id, QueuedJob.user_id)
            .where(QueuedJob.enrich_status == "pending")
            .where(QueuedJob.queued_at <= stale_cutoff)
            .limit(200)
        ).all()

    for job_id, user_id in rows:
        enrich_queued_job_task.delay(str(job_id), str(user_id))

    if rows:
        logger.info("requeue_stale_enrichment_task: re-dispatched %d stale jobs", len(rows))
    return {"redispatched": len(rows)}


@celery_app.task(
    name="app.worker.tasks.enrich_queued_job_task",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def enrich_queued_job_task(self, job_id: str, user_id: str) -> dict:
    """
    ETL Transform + Load for one staged job.

    1. Fetch the job detail page (httpx, 15s timeout).
    2. Extract: skills, salary, experience_years, job_type, description.
    3. Re-apply search-config filters using enriched data (salary_min, job_types).
    4. On pass → status="queued"  (visible in Available Jobs tab)
       On reject → status="skipped" (filtered by ETL)
    """
    from app.models.job_search import QueuedJob, JobSearchConfig
    from app.worker.job_enricher import enrich_job
    from app.worker.job_filters import (
        passes_enriched_filters, level_matches_config, category_excluded,
        infer_user_categories, expand_keywords,
    )
    import time as _time

    with _sync_session() as db:
        job = db.get(QueuedJob, job_id)
        if not job:
            return {"error": "job not found"}
        if job.enrich_status != "pending":
            return {"skipped": f"enrich_status={job.enrich_status}"}

        _MAX_ENRICH_ATTEMPTS = 3
        if (job.enrich_attempts or 0) >= _MAX_ENRICH_ATTEMPTS:
            job.enrich_status = "failed"
            job.error_message = f"Exceeded {_MAX_ENRICH_ATTEMPTS} enrichment attempts"
            job.status = "skipped"
            db.commit()
            return {"skipped": "retry_budget_exhausted"}

        job.enrich_attempts = (job.enrich_attempts or 0) + 1
        db.commit()

        cfg = db.execute(
            select(JobSearchConfig).where(JobSearchConfig.user_id == user_id)
        ).scalar_one_or_none()

        # Pre-compute config values once — needed in both the success and failure paths
        exp_levels: list[str] = list(cfg.experience_levels or []) if cfg else []
        expanded_kw: set[str] = expand_keywords([k.lower() for k in (cfg.keywords or [])]) if cfg else set()
        user_cats: set[str] = infer_user_categories(expanded_kw)

        # Brief polite pause without stalling the enrichment queue
        _time.sleep(0.2)

        try:
            enriched = enrich_job(
                url=job.job_url,
                source=job.source or "",
                existing_description=job.description_snippet,
                existing_salary=job.salary_text,
                existing_experience=job.experience_years,
            )
        except Exception as exc:
            logger.warning("enrich_job failed job=%s: %s", job_id, exc)
            job.enrich_status = "failed"
            job.enriched_at = datetime.utcnow()
            # Enrichment failed — apply cheap title-based filters as best-effort gate.
            # A "Senior Staff Engineer" that returns 403 should NOT reach the entry queue.
            title = job.job_title or ""
            title_level_ok = not exp_levels or level_matches_config(title, exp_levels)
            cat_ok = not category_excluded(title, user_cats, expanded_kw)
            if title_level_ok and cat_ok:
                job.status = "queued"
            else:
                job.status = "skipped"
                job.error_message = "ETL filter: enrich failed + title signals mismatch"
                logger.info(
                    "enrich REJECT (failed+title) job=%s title=%r level_ok=%s cat_ok=%s",
                    job_id, title[:60], title_level_ok, cat_ok,
                )
            db.commit()
            return {"error": str(exc), "status": job.status}

        # Hard gate: job page explicitly says applications are closed
        if enriched.get("closed"):
            from app.services.job_pool import sync_enrichment_to_pool
            job.status = "skipped"
            job.enrich_status = "done"
            job.error_message = "ETL filter: application closed / job expired"
            job.enriched_at = datetime.utcnow()
            sync_enrichment_to_pool(db, job.job_url, is_closed=True)
            db.commit()
            logger.info("enrich CLOSED job=%s url=%s", job_id, job.job_url[:60])
            return {"job_id": job_id, "status": "skipped", "reason": "closed"}

        # Re-apply search-config filters with enriched data
        from app.models.profile import UserProfile as _UserProfile
        from app.worker.job_filters import extract_user_degree_rank as _extract_deg
        _prof = db.execute(
            select(_UserProfile).where(_UserProfile.user_id == user_id)
        ).scalar_one_or_none()
        _user_deg_rank = _extract_deg(_prof)
        passes, reason = (
            passes_enriched_filters(
                enriched,
                cfg,
                job_title=job.job_title or "",
                job_location=job.location or "",
                user_degree_rank=_user_deg_rank,
            )
            if cfg else (True, "no cfg")
        )
        if passes and cfg:
            from app.services.eligibility_engine import evaluate_job_eligibility
            elig = evaluate_job_eligibility(
                title=job.job_title or "",
                location=enriched.get("location") or job.location or "",
                description=enriched.get("description") or job.description or job.description_snippet or "",
                cfg_location=cfg.location,
                cfg_experience_levels=list(cfg.experience_levels or []),
                cfg_keywords=list(cfg.keywords or []),
            )
            if elig.eligibility == "REJECT":
                passes = False
                reason = "; ".join(elig.rejection_reasons)

        if not passes:
            job.status = "skipped"
            job.error_message = f"ETL filter: {reason}"
            logger.info(
                "enrich REJECT job=%s url=%s reason=%s", job_id, job.job_url[:60], reason
            )
        else:
            job.status = "queued"
            job.skills = enriched.get("skills") or []
            if enriched.get("experience"):
                raw_exp = enriched["experience"][:100]
                job.experience_years = raw_exp
                job.job_level = resolve_level(job.job_title, raw_exp)
            elif job.experience_years and not job.job_level:
                job.job_level = resolve_level(job.job_title, job.experience_years)
            if enriched.get("job_type"):
                job.job_type = enriched["job_type"]
            if enriched.get("description"):
                job.description = enriched["description"]
            # Only overwrite salary/location if scraper didn't already have them
            if enriched.get("salary") and not job.salary_text:
                job.salary_text = enriched["salary"][:255]
            if enriched.get("location"):
                from app.worker.job_enricher import _normalize_location
                job.location = _normalize_location(enriched["location"])
            elif job.location:
                from app.worker.job_enricher import _normalize_location
                job.location = _normalize_location(job.location)

            # Recompute relevance priority using enriched skills, location, and description
            from app.models.profile import UserProfile
            profile_row = db.execute(
                select(UserProfile).where(UserProfile.user_id == user_id)
            ).scalar_one_or_none()
            user_skills = (
                (profile_row.structured_data or {}).get("skills", [])
                if profile_row else []
            )
            job.priority_score = _compute_priority(
                easy_apply=bool(job.easy_apply),
                salary_text=job.salary_text or "",
                salary_min_cfg=getattr(cfg, "salary_min", None) if cfg else None,
                source=job.source or "",
                title=job.job_title or "",
                expanded_kw=expanded_kw,
                job_location=job.location or "",
                cfg_location=(cfg.location or "") if cfg else "",
                remote_only=bool(cfg.remote_only) if cfg else False,
                company_name=job.company_name or "",
                user_skills=user_skills if isinstance(user_skills, list) else [],
                job_skills=job.skills or [],
                description=job.description or "",
            )
            logger.debug(
                "enrich QUEUED job=%s skills=%d salary=%r exp=%r",
                job_id, len(job.skills or []), job.salary_text, job.experience_years,
            )

        from app.services.job_pool import sync_enrichment_to_pool
        sync_enrichment_to_pool(
            db,
            job.job_url,
            enriched={
                **enriched,
                "location": job.location or enriched.get("location"),
                "salary": job.salary_text or enriched.get("salary"),
            },
            is_closed=False,
        )
        job.enrich_status = "done"
        job.enriched_at = datetime.utcnow()
        db.commit()
        final_status = job.status  # capture BEFORE session closes and object detaches
        if final_status == "queued":
            from app.services.telegram_bot import notify_new_job_sync
            notify_new_job_sync(db, user_id, job)

    return {
        "job_id": job_id,
        "status": final_status,
        "skills": len(enriched.get("skills", [])),
    }


# ─── Per-job processing ───────────────────────────────────────────────────────

@celery_app.task(
    name="app.worker.tasks.process_queued_job_task",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def process_queued_job_task(self, queued_job_id: str) -> dict:
    """
    Mark a queued job as 'applying', check the daily rate limit.

    NOTE: The actual form filling + submission happens in the Chrome extension
    (it has the browser DOM). This task:
    1. Checks the daily apply limit
    2. Updates status to 'applying' so the extension knows to process it
    3. The extension polls /jobs/queue and handles the rest

    To trigger full headless apply (future): add Playwright here.
    """
    from app.models.job_search import QueuedJob
    from app.models.user import User
    from app.models.job_search import JobSearchConfig

    with _sync_session() as db:
        job = db.get(QueuedJob, queued_job_id)
        if not job:
            return {"error": "job not found"}

        if job.status not in ("queued",):
            return {"skipped": f"status={job.status}"}

        # Check daily limit
        user = db.get(User, job.user_id)
        cfg = db.execute(
            select(JobSearchConfig).where(JobSearchConfig.user_id == job.user_id)
        ).scalar_one_or_none()
        max_daily = cfg.max_daily_applies if cfg else DEFAULT_MAX_DAILY

        # The extension's /done callback spends the slot; here we only gate.
        if user and remaining_slots(user.daily_apply_count, user.last_apply_reset, max_daily) <= 0:
            # Leave it queued for the next day — a daily limit is not a user skip.
            job.error_message = f"Daily limit reached ({max_daily}/day) — will retry on the next run"
            db.commit()
            return {"deferred": "daily limit"}

        # Mark as ready for extension to pick up
        mark_claimed(job, task_id=self.request.id)
        db.commit()

    return {"status": "applying", "job_id": queued_job_id}


from app.worker.queue_utils import text_to_pdf_bytes as _text_to_pdf_bytes


async def _resolve_apply_portal(job_url: str, max_hops: int = 2) -> tuple[str, str]:
    """
    Follow 'Apply' / 'Apply Now' / external ATS links up to `max_hops` times
    using Playwright so direct career pages that redirect to Greenhouse/Lever/
    Ashby/Workday/etc. still reach the actual application form.
    Returns (final_url, final_html).
    """
    from playwright.async_api import async_playwright
    from app.services.browser_limits import launch_chromium
    from app.services.scraper import extract_form_fields, fetch_page_async

    # Fast-path known ATS application URLs via lightweight HTTP before launching Chromium
    clean_u = job_url.split("#")[0].rstrip("/")
    fast_candidates: list[str] = []
    if "jobs.lever.co/" in clean_u and not clean_u.endswith("/apply"):
        fast_candidates.append(f"{clean_u}/apply")
    elif "jobs.ashbyhq.com/" in clean_u and not clean_u.endswith("/application"):
        fast_candidates.append(f"{clean_u}/application")

    for cand in fast_candidates:
        try:
            fast_res = await fetch_page_async(cand)
            if fast_res.ok and extract_form_fields(fast_res.html):
                return cand, fast_res.html
        except Exception:
            pass

    async with async_playwright() as pw:
        browser = await launch_chromium(pw, headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = await browser.new_context(viewport={"width": 1280, "height": 900})
        await ctx.route(
            "**/*",
            lambda route: route.abort()
            if route.request.resource_type in ("image", "media", "font")
            else route.continue_(),
        )
        page = await ctx.new_page()
        try:
            await page.goto(job_url, wait_until="domcontentloaded", timeout=15_000)
            await page.wait_for_timeout(800)
            html = await page.content()

            for _ in range(max_hops):
                if extract_form_fields(html):
                    return page.url, html

                # Look for an Apply link or button that leads to the actual application portal
                next_href = await page.evaluate(
                    """() => {
                        const atsRe = /(greenhouse\\.io|lever\\.co|ashbyhq\\.com|myworkdayjobs\\.com|smartrecruiters\\.com|docs\\.google\\.com\\/forms|icims\\.com|jobvite\\.com)/i;
                        const applyTextRe = /^(apply(\\s+(now|here|online|for\\s+this\\s+(job|role|position)|on\\s+company\\s+site))?|start\\s+application)$/i;
                        const links = Array.from(document.querySelectorAll('a[href]'));
                        for (const a of links) {
                            const href = a.href || '';
                            if (!href || href.startsWith('javascript:') || href.startsWith('#')) continue;
                            if (atsRe.test(href) && (a.textContent || '').trim().length < 80) return href;
                        }
                        for (const a of links) {
                            const txt = (a.textContent || '').replace(/\\s+/g, ' ').trim();
                            if (applyTextRe.test(txt) && a.href && !a.href.startsWith('javascript:')) return a.href;
                        }
                        return null;
                    }"""
                )
                if next_href and next_href != page.url:
                    await page.goto(next_href, wait_until="domcontentloaded", timeout=15_000)
                    await page.wait_for_timeout(800)
                    html = await page.content()
                    continue

                # Fallback: click an Apply button that triggers JS navigation or popup tab
                apply_btn = page.locator(
                    'button:has-text("Apply Now"), button:has-text("Apply for this job"), button:has-text("Apply")'
                ).first
                if await apply_btn.count() == 0:
                    break
                try:
                    async with ctx.expect_page(timeout=5_000) as popup_info:
                        await apply_btn.click(timeout=5_000)
                    new_page = await popup_info.value
                    await new_page.wait_for_load_state("domcontentloaded", timeout=20_000)
                    await new_page.wait_for_timeout(1500)
                    page = new_page
                    html = await page.content()
                except Exception:
                    await page.wait_for_timeout(1500)
                    html = await page.content()

            return page.url, html
        finally:
            await browser.close()


def _norm_form_label(label: object) -> str:
    """Python twin of norm() in _run_cloud_apply's page script."""
    s = re.sub(r"\s+", " ", str(label or "")).strip().lower()
    return re.sub(r"\s*\*+$", "", s)


async def _verify_cloud_submit(page, before_url: str, submit_btn, total_filled: int) -> tuple[str, str]:
    """Read the page after the submit click and classify it (see services/submit_verifier.py)."""
    from app.services.submit_verifier import classify_submit_result

    try:
        page_text = await page.evaluate("() => (document.body && document.body.innerText) || ''")
    except Exception:
        page_text = ""
    try:
        error_texts = await page.evaluate(
            """() => Array.from(document.querySelectorAll(
                    '[aria-invalid="true"], [role="alert"], .error, .errors, .field-error, .invalid-feedback, [class*="error-message"]'
                ))
                .filter((el) => el.offsetParent !== null)
                .map((el) => {
                    const own = (el.innerText || '').trim();
                    if (own) return own;
                    const msgId = el.getAttribute('aria-describedby') || el.getAttribute('aria-errormessage');
                    const msg = msgId ? document.getElementById(msgId.split(' ')[0]) : null;
                    return msg ? (msg.innerText || '').trim() : 'This field is required';
                })
                .slice(0, 10)"""
        )
    except Exception:
        error_texts = []
    try:
        submit_still_visible = await submit_btn.is_visible(timeout=1000)
    except Exception:
        submit_still_visible = False

    status, detail = classify_submit_result(
        before_url=before_url,
        after_url=page.url,
        page_text=page_text,
        error_texts=error_texts,
        submit_still_visible=submit_still_visible,
    )
    return status, f"{detail} ({total_filled} field(s) filled)"


async def _run_cloud_apply(
    job_url: str,
    fields_answers: list[dict],
    resume_pdf_path: str | None = None,
    on_step=None,
) -> tuple[str, str]:
    """
    Fill and submit a web application form headlessly with Playwright.
    Supports React/Vue native setters, ARIA listboxes/radiogroups, resume PDF
    uploads, and multi-step Next/Continue flows.

    Returns (status, detail_message). status is one of:
      "submitted"      confirmation seen after the click
      "unverified"     clicked Submit, no clear signal — do NOT auto-retry
      "rejected"       validation errors after the click — nothing was sent
      "not_submitted"  never clicked Submit (no form, no button, too many steps)
    """
    from playwright.async_api import async_playwright
    from app.services.browser_limits import launch_chromium

    answer_map: dict[str, object] = {}
    for a in fields_answers:
        lbl = a.get("label") if isinstance(a, dict) else getattr(a, "label", "")
        val = a.get("value") if isinstance(a, dict) else getattr(a, "value", "")
        if lbl:
            # Must match norm() in the page script below. The extracted label
            # keeps the required marker ("Full Name *"), the DOM-side norm()
            # strips it, so without this no required field was ever filled.
            answer_map[_norm_form_label(lbl)] = val

    async with async_playwright() as pw:
        browser = await launch_chromium(pw, headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = await browser.new_context(viewport={"width": 1280, "height": 900})
        # A form needs no images, fonts or video: skipping them saves memory and time.
        await ctx.route(
            "**/*",
            lambda route: route.abort()
            if route.request.resource_type in ("image", "media", "font")
            else route.continue_(),
        )
        page = await ctx.new_page()
        try:
            await page.goto(job_url, wait_until="domcontentloaded", timeout=30_000)
            await page.wait_for_timeout(1500)

            total_filled = 0
            for _step in range(5):
                # 1. Attach resume PDF to any file input on the current step
                if resume_pdf_path:
                    file_inputs = page.locator('input[type="file"]')
                    fcount = await file_inputs.count()
                    for idx in range(min(fcount, 2)):
                        try:
                            await file_inputs.nth(idx).set_input_files(resume_pdf_path, timeout=5000)
                            total_filled += 1
                        except Exception:
                            pass

                # 2. Fill standard inputs/textareas/selects with React-compatible native setters
                filled_count = await page.evaluate(
                    """(answerMap) => {
                        let filled = 0;
                        const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase().replace(/\\s*\\*+$/, '');
                        const setNative = (el, val) => {
                            const proto = el instanceof HTMLTextAreaElement
                                ? HTMLTextAreaElement.prototype
                                : HTMLInputElement.prototype;
                            const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
                            if (setter) setter.call(el, val);
                            else el.value = val;
                            el.dispatchEvent(new Event('input', { bubbles: true }));
                            el.dispatchEvent(new Event('change', { bubbles: true }));
                            el.dispatchEvent(new Event('blur', { bubbles: true }));
                        };
                        const controls = document.querySelectorAll('input, textarea, select');
                        for (const el of controls) {
                            if (el.type === 'hidden' || el.type === 'submit' || el.type === 'button' || el.type === 'file' || el.disabled) continue;
                            let labelText = '';
                            if (el.id) {
                                const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                                if (lbl) labelText = lbl.innerText;
                            }
                            if (!labelText && el.closest('label')) {
                                labelText = el.closest('label').innerText;
                            }
                            if (!labelText) {
                                const qWrap = el.closest('.application-question, .custom-question, .field, .form-group');
                                const qLbl = qWrap && qWrap.querySelector('.application-label, .question-label, .field-label, label, legend');
                                if (qLbl) labelText = qLbl.innerText;
                            }
                            const key = [labelText, el.getAttribute('aria-label'), el.placeholder, el.name]
                                .map(norm)
                                .find((k) => k && answerMap[k] !== undefined);
                            if (!key) continue;
                            const val = Array.isArray(answerMap[key]) ? answerMap[key][0] : String(answerMap[key] ?? '');
                            if (!val) continue;
                            if (el.tagName === 'SELECT') {
                                const opt = Array.from(el.options).find((o) =>
                                    norm(o.text).includes(norm(val)) || norm(o.value) === norm(val)
                                );
                                if (opt) {
                                    el.value = opt.value;
                                    el.dispatchEvent(new Event('change', { bubbles: true }));
                                    filled++;
                                }
                            } else if (el.type === 'checkbox' || el.type === 'radio') {
                                if (['yes', 'true', '1'].includes(norm(val)) || norm(el.value) === norm(val)) {
                                    el.click();
                                    filled++;
                                }
                            } else {
                                el.focus();
                                setNative(el, val);
                                filled++;
                            }
                        }

                        // 3. Click matching ARIA radiogroups and checkboxes (Google Forms / Greenhouse / custom widgets)
                        for (const rg of document.querySelectorAll('[role="radiogroup"]')) {
                            const rgLabel = norm(rg.getAttribute('aria-label') || '');
                            const key = rgLabel && answerMap[rgLabel] !== undefined ? rgLabel : null;
                            if (!key) continue;
                            const target = norm(Array.isArray(answerMap[key]) ? answerMap[key][0] : String(answerMap[key] ?? ''));
                            if (!target) continue;
                            const opt = Array.from(rg.querySelectorAll('[role="radio"]')).find((r) => {
                                const txt = norm(r.getAttribute('aria-label') || r.getAttribute('data-value') || r.textContent);
                                return txt === target || txt.includes(target);
                            });
                            if (opt) {
                                opt.click();
                                filled++;
                            }
                        }
                        for (const cb of document.querySelectorAll('[role="checkbox"]')) {
                            const cbLabel = norm(cb.getAttribute('aria-label') || cb.textContent || '');
                            const key = cbLabel && answerMap[cbLabel] !== undefined ? cbLabel : null;
                            if (!key) continue;
                            const target = norm(Array.isArray(answerMap[key]) ? answerMap[key][0] : String(answerMap[key] ?? ''));
                            if (['yes', 'true', '1', 'agree', 'i agree'].includes(target)) {
                                if (cb.getAttribute('aria-checked') !== 'true') cb.click();
                                filled++;
                            }
                        }
                        return filled;
                    }""",
                    answer_map,
                )
                total_filled += filled_count

                # 3b. Handle ARIA combobox / listbox dropdowns (Greenhouse React-Select, Ashby, Google Forms)
                for q_label, q_val in answer_map.items():
                    target_val = (q_val[0] if isinstance(q_val, list) else str(q_val or "")).strip().lower()
                    if not target_val:
                        continue
                    try:
                        combo = page.locator(
                            f'[role="combobox"][aria-label*="{q_label[:40]}" i], '
                            f'[role="listbox"][aria-label*="{q_label[:40]}" i]'
                        ).first
                        if await combo.count() > 0:
                            await combo.click(timeout=3000)
                            await page.wait_for_timeout(300)
                            opt = page.locator('[role="option"]').filter(has_text=target_val).first
                            if await opt.count() > 0:
                                await opt.click(timeout=3000)
                                total_filled += 1
                    except Exception:
                        pass

                # 4. Check for intermediate Next/Continue button vs final Submit button
                next_btn = page.locator(
                    'button:has-text("Next"), button:has-text("Continue"), button:has-text("Save and Continue"), button:has-text("Save & Continue"), [role="button"]:has-text("Next")'
                ).first
                submit_btn = page.locator(
                    'button[type="submit"], input[type="submit"], button:has-text("Submit"), button:has-text("Submit Application"), button:has-text("Apply")'
                ).first

                has_submit = await submit_btn.count() > 0
                has_next = await next_btn.count() > 0
                if has_next and not has_submit:
                    await next_btn.click(timeout=8_000)
                    await page.wait_for_timeout(1500)
                    continue

                if total_filled == 0:
                    return "not_submitted", "No fillable form controls found on page (may require login or manual apply)"

                if not has_submit:
                    return "not_submitted", "Filled fields, but no Submit button was found on page"

                before_url = page.url
                await submit_btn.click(timeout=10_000)
                try:
                    await page.wait_for_load_state("networkidle", timeout=8_000)
                except Exception:
                    pass
                await page.wait_for_timeout(1500)
                return await _verify_cloud_submit(page, before_url, submit_btn, total_filled)

            return "not_submitted", "Form had too many steps — please review and submit manually"
        finally:
            await browser.close()


def _hold_job(job, reason: str) -> None:
    """Autopilot hands the job to the user: it stays queued with a visible note."""
    job.status = "queued"
    job.processed_at = None
    job.error_message = f"{HOLD_PREFIX}{reason}"


def _recent_applied_companies(db, user_id, days: int) -> set[str]:
    """Normalized names of companies the user applied to in the last `days` days."""
    from app.models.application import Application
    from app.models.job_search import QueuedJob

    if days <= 0:
        return set()
    since = datetime.utcnow() - timedelta(days=days)
    names = list(db.execute(
        select(Application.company_name).where(
            Application.user_id == user_id,
            Application.status.in_(("submitted", "review")),
            Application.applied_at >= since,
        )
    ).scalars().all())
    # The extension path marks the queued job "done" after the user submits.
    names += db.execute(
        select(QueuedJob.company_name).where(
            QueuedJob.user_id == user_id,
            QueuedJob.status == "done",
            QueuedJob.processed_at >= since,
        )
    ).scalars().all()
    return {n for n in (normalize_company(x) for x in names) if n}


@celery_app.task(
    name="app.worker.tasks.cloud_auto_apply_task",
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    soft_time_limit=120,
    time_limit=150,
)
def cloud_auto_apply_task(self, queued_job_id: str, user_id: str, trigger: str = "manual") -> dict:
    """
    Server-side headless auto-apply (works from mobile or desktop without extension).
    Fetches the job page, extracts form fields, answers via Profile/QA/LLM+RAG,
    pauses with blocked_fields if any required answer is low-confidence, or submits.

    trigger="scheduled" (the twice-daily autopilot) also applies the site,
    company-cooldown and match-score gates from services/autopilot_policy.py.
    trigger="manual" (the user clicked Auto-Apply) skips those gates - the user
    chose the job - but the answer rule (no unapproved AI answers) always applies.
    """
    import asyncio
    from app.models.job_search import QueuedJob, JobSearchConfig
    from app.models.profile import UserProfile, QAPair, LLMSettings
    from app.models.user import User
    from app.models.application import Application
    from app.services.scraper import fetch_page_async, extract_form_fields
    from app.agent.orchestrator import answer_form_fields

    with _sync_session() as db:
        job = db.get(QueuedJob, queued_job_id)
        if not job or str(job.user_id) != str(user_id):
            return {"error": "job not found"}

        user = db.get(User, job.user_id)
        cfg = db.execute(
            select(JobSearchConfig).where(JobSearchConfig.user_id == job.user_id)
        ).scalar_one_or_none()
        max_daily = cfg.max_daily_applies if cfg else DEFAULT_MAX_DAILY
        ap_settings = AutopilotSettings.from_config(cfg)
        scheduled = trigger == "scheduled"

        if scheduled:
            # Re-check here: things change between the scheduler run and this task.
            recent = _recent_applied_companies(db, job.user_id, ap_settings.company_cooldown_days)
            hold = scheduler_hold_reason(job, ap_settings, recent, (cfg.company_blacklist or []) if cfg else [])
            if hold:
                _hold_job(job, hold)
                db.commit()
                return {"held": hold}

        # Atomic reserve: the check and the increment are one UPDATE, so
        # parallel tasks (bulk apply, scheduler) cannot overspend the quota.
        reserved = db.execute(reserve_slot_stmt(job.user_id, max_daily)).first()
        if reserved is None:
            # Not the user's choice to skip — put it back for tomorrow's run.
            job.status = "queued"
            job.processed_at = None
            job.error_message = f"Daily limit reached ({max_daily}/day) — will retry on the next run"
            db.commit()
            return {"deferred": "daily limit"}

        mark_claimed(job, task_id=self.request.id)
        db.commit()

        llm_settings = db.execute(
            select(LLMSettings).where(LLMSettings.user_id == job.user_id)
        ).scalar_one_or_none()
        profile = db.execute(
            select(UserProfile).where(UserProfile.user_id == job.user_id)
        ).scalar_one_or_none()
        from app.models.profile import SavedResume
        saved_resumes = (
            db.execute(
                select(SavedResume).where(SavedResume.profile_id == profile.id)
            ).scalars().all()
            if profile else []
        )
        qa_pairs = (
            db.execute(
                select(QAPair).where(
                    QAPair.profile_id == profile.id,
                    QAPair.needs_review == False,  # noqa: E712
                )
            ).scalars().all()
            if profile else []
        )

        user_email = user.email if user else None
        job_url = job.job_url
        job_title = job.job_title
        company_name = job.company_name
        job_desc = job.description or job.description_snippet or ""
        source = job.source or "web"
        resume_mode = getattr(profile, "resume_mode", "auto_select") if profile else "auto_select"
        base_resume_text = profile.resume_text if profile else ""
        needs_match_score = scheduled and job.match_score is None
        match_job_view = SimpleNamespace(
            job_title=job.job_title, company_name=job.company_name, location=job.location,
            salary_text=job.salary_text, description=job.description,
            description_snippet=job.description_snippet,
        )

    def _log_step(msg: str) -> None:
        logger.info("[Auto-Apply] job=%s | %s", queued_job_id, msg)
        try:
            with _sync_session() as sdb:
                j = sdb.get(QueuedJob, queued_job_id)
                if j and j.status == "applying":
                    j.error_message = msg[:500]
                    sdb.commit()
        except Exception:
            pass

    scored: dict = {}

    async def _prepare_and_submit():
        from app.services.resume_tailor import select_best_resume_for_apply

        if needs_match_score:
            _log_step("[1/6] Scoring job match")
            # Autopilot never applies to an unrated job. Rate it now (one LLM
            # call); if that fails, hand the job to the user instead of guessing.
            from app.services.job_match import score_job_match
            try:
                result = await score_job_match(match_job_view, profile, llm_settings)
            except Exception as exc:
                return "held", [], f"could not rate the match ({exc}). Review it yourself.", [], []
            scored.update(score=result.score, verdict=result.verdict, reason=result.reason)
            low = match_hold_reason(result.score, ap_settings)
            if low:
                return "held", [], low, [], []

        _log_step("[1/6] Drafting tailored Overleaf resume & checking ATS score")
        overleaf_tex = ((profile.structured_data or {}).get("overleaf_template") or "") if profile else ""
        chosen = await select_best_resume_for_apply(
            saved_resumes=saved_resumes,
            base_resume_text=base_resume_text,
            resume_mode=resume_mode,
            job_title=job_title or "",
            company_name=company_name or "",
            job_description=job_desc,
            overleaf_tex=overleaf_tex or None,
            profile_meta={
                "full_name": (profile.full_name or "") if profile else "",
                "email": user_email or "",
                "phone": (profile.phone or "") if profile else "",
                "location": (profile.location or "") if profile else "",
                "linkedin_url": (profile.linkedin_url or "") if profile else "",
                "github_url": (profile.github_url or "") if profile else "",
            },
        )
        _log_step(
            f"[1/6] Resume ready ({chosen.get('label', 'Resume')}, ATS: {chosen.get('before_score', 0)}% → {chosen.get('after_score', chosen.get('score', 0))}%)"
        )
        effective_profile = profile
        if profile and chosen.get("resume_text"):
            from types import SimpleNamespace
            effective_profile = SimpleNamespace(
                full_name=profile.full_name,
                phone=profile.phone,
                location=profile.location,
                linkedin_url=profile.linkedin_url,
                github_url=profile.github_url,
                resume_text=chosen["resume_text"],
                structured_data=profile.structured_data,
            )

        _log_step(f"[2/6] Loading application page: {job_url[:80]}")
        page_res = await fetch_page_async(job_url)
        if not page_res.ok:
            return (
                "failed",
                [],
                "Could not load application page (job may be closed or unreachable)",
                [],
                [],
            )

        from app.worker.job_enricher import detect_closed
        if detect_closed(page_res.html or ""):
            return (
                "failed",
                [],
                "Job is closed or no longer accepting applications",
                [],
                [],
            )

        _log_step("[3/6] Extracting form fields")
        target_url = job_url
        fields = extract_form_fields(page_res.html)
        if not fields:
            _log_step("[3/6] Checking external ATS portal for form fields")
            try:
                target_url, resolved_html = await asyncio.wait_for(
                    _resolve_apply_portal(job_url),
                    timeout=35.0,
                )
                fields = extract_form_fields(resolved_html)
            except Exception:
                fields = []

        if not fields:
            return (
                "paused",
                [],
                "No direct application form detected (login-gated board or unsupported portal — tap link to apply manually)",
                [],
                [],
            )

        _log_step(f"[4/6] Answering {len(fields)} form fields via Profile/Q&A/AI")
        answers, new_qa_pairs = await answer_form_fields(
            user_id=str(user_id),
            fields=fields,
            profile=effective_profile,
            qa_pairs=qa_pairs,
            llm_settings=llm_settings,
            user_email=user_email,
        )

        field_by_label = {f["label"]: f for f in fields if f.get("label")}
        blocked_items: list[dict] = []
        for a in answers:
            lbl = a["label"] if isinstance(a, dict) else getattr(a, "label", "")
            raw_val = a.get("value") if isinstance(a, dict) else getattr(a, "value", "")
            conf = float(a.get("confidence", 0.0) if isinstance(a, dict) else getattr(a, "confidence", 0.0))
            f = field_by_label.get(lbl, {})
            val_str = ", ".join(str(x) for x in raw_val) if isinstance(raw_val, list) else str(raw_val or "").strip()
            is_req = bool(f.get("required")) or lbl.rstrip().endswith("*")
            needs_answer = (conf < 0.6 and (is_req or bool(val_str))) or (is_req and not val_str)
            if not needs_answer:
                continue
            opts = list(f.get("options") or [])
            ftype = f.get("type", "text")
            if ftype == "checkbox" and (not opts or opts == ["true"]):
                opts = ["Yes", "No"]
            blocked_items.append({
                "question": lbl,
                "field_type": ftype,
                "options": opts,
                "required": is_req,
                "suggested_answer": val_str,
            })
        # Answer rule: only send answers from the profile or approved Q&A.
        # A new AI guess on a required field -> ask the user (guess pre-filled);
        # on an optional field -> leave it blank.
        required_by_label = {
            lbl: bool(f.get("required")) or lbl.rstrip().endswith("*")
            for lbl, f in field_by_label.items()
        }
        answers, needs_approval = split_unsafe_answers(answers, required_by_label, ap_settings)
        already_blocked = {b["question"] for b in blocked_items}
        for a in needs_approval:
            lbl = a["label"] if isinstance(a, dict) else getattr(a, "label", "")
            if lbl in already_blocked:
                continue
            raw_val = a.get("value") if isinstance(a, dict) else getattr(a, "value", "")
            f = field_by_label.get(lbl, {})
            ftype = f.get("type", "text")
            opts = list(f.get("options") or [])
            if ftype == "checkbox" and (not opts or opts == ["true"]):
                opts = ["Yes", "No"]
            blocked_items.append({
                "question": lbl,
                "field_type": ftype,
                "options": opts,
                "required": True,
                "suggested_answer": ", ".join(str(x) for x in raw_val) if isinstance(raw_val, list) else str(raw_val or ""),
            })

        if blocked_items:
            return "paused", blocked_items, "Needs your answer for required/low-confidence fields", new_qa_pairs, answers

        import os
        import tempfile

        _log_step("[5/6] Generating Overleaf resume PDF & opening form to fill")
        resume_pdf_path: str | None = None
        resume_txt = (chosen.get("resume_text") or base_resume_text or "").strip()
        tailored_tex = (chosen.get("tailored_tex") or "").strip()
        if resume_txt or tailored_tex:
            pdf_bytes: bytes | None = None
            if tailored_tex:
                try:
                    from app.services.tex_pdf import compile_tex_or_text_to_pdf
                    pdf_bytes = await compile_tex_or_text_to_pdf(tailored_tex, resume_txt or None)
                except Exception:
                    if resume_txt:
                        pdf_bytes = _text_to_pdf_bytes(resume_txt)
            elif resume_txt:
                pdf_bytes = _text_to_pdf_bytes(resume_txt)
            if pdf_bytes:
                with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
                    tf.write(pdf_bytes)
                    resume_pdf_path = tf.name

        try:
            _log_step(f"[6/6] Filling {len(answers)} fields & submitting on {target_url[:60]}")
            submit_status, detail = await _run_cloud_apply(
                target_url, answers, resume_pdf_path=resume_pdf_path, on_step=_log_step
            )
        finally:
            if resume_pdf_path and os.path.exists(resume_pdf_path):
                try:
                    os.unlink(resume_pdf_path)
                except OSError:
                    pass

        if submit_status == "submitted":
            return "done", [], detail, new_qa_pairs, answers
        if submit_status == "unverified":
            # The form may have gone through. Close the job (no auto-retry, which
            # could double-apply) but record the application as "review".
            return "done_unverified", [], detail, new_qa_pairs, answers
        return "paused", [], detail, new_qa_pairs, answers

    new_qa_pairs: list[dict] = []
    filled_answers: list = []
    try:
        outcome, blocked, detail, new_qa_pairs, filled_answers = asyncio.run(_prepare_and_submit())
    except Exception as exc:
        from app.services.browser_limits import BrowserSlotTimeout
        if isinstance(exc, BrowserSlotTimeout):
            # Only one browser fits in memory on the free plan; another apply was running.
            outcome, blocked, detail = "failed", [], "The server was busy with another application. Click Try again in a few minutes."
        else:
            outcome, blocked, detail = "failed", [], f"Cloud auto-apply error: {exc}"

    with _sync_session() as db:
        job = db.get(QueuedJob, queued_job_id)
        user = db.get(User, user_id)
        if not job:
            return {"error": "job vanished"}
        if scored:
            job.match_score = scored["score"]
            job.match_verdict = scored["verdict"]
            job.match_reason = scored["reason"]

        submitted = outcome in ("done", "done_unverified")
        if outcome == "held":
            _hold_job(job, detail)
        else:
            job.status = "done" if submitted else outcome
            job.processed_at = datetime.utcnow()
            job.blocked_fields = blocked or None
            job.error_message = None if outcome == "done" else detail

        if not submitted:
            # The slot reserved at the start was not used — give it back.
            db.execute(release_slot_stmt(job.user_id))

        db.commit()
        try:
            from app.services.cache import invalidate_user_cache_sync
            invalidate_user_cache_sync(str(job.user_id))
        except Exception:
            pass

        if submitted:
            app_status = "submitted" if outcome == "done" else "review"
            app_error = None if outcome == "done" else detail
            ai_answers_dict = {}
            for a in filled_answers:
                lbl = a["label"] if isinstance(a, dict) else getattr(a, "label", "")
                if not lbl:
                    continue
                val = a.get("value") if isinstance(a, dict) else getattr(a, "value", "")
                conf = float(a.get("confidence", 0.0) if isinstance(a, dict) else getattr(a, "confidence", 0.0))
                src = a.get("source") if isinstance(a, dict) else getattr(a, "source", "cloud")
                ai_answers_dict[lbl] = {"value": val, "confidence": conf, "source": src}
            confs = [v["confidence"] for v in ai_answers_dict.values()]
            avg_conf = round(sum(confs) / len(confs), 3) if confs else 1.0
            now = datetime.utcnow()

            from sqlalchemy.dialects.postgresql import insert as pg_insert_app
            db.execute(
                pg_insert_app(Application.__table__).values(
                    id=uuid.uuid4(),
                    user_id=job.user_id,
                    job_url=job.job_url,
                    queued_job_id=job.id,
                    job_title=job.job_title,
                    company_name=job.company_name,
                    platform=source,
                    status=app_status,
                    error_message=app_error,
                    ai_answers=ai_answers_dict or None,
                    avg_confidence=avg_conf,
                    applied_at=now,
                    created_at=now,
                ).on_conflict_do_update(
                    constraint="uq_applications_user_job",
                    set_={
                        "queued_job_id": job.id,
                        "job_title": job.job_title,
                        "company_name": job.company_name,
                        "status": app_status,
                        "error_message": app_error,
                        "ai_answers": ai_answers_dict or None,
                        "avg_confidence": avg_conf,
                        "applied_at": now,
                    },
                )
            )
        if new_qa_pairs:
            profile_row = db.execute(
                select(UserProfile).where(UserProfile.user_id == job.user_id)
            ).scalar_one_or_none()
            if profile_row:
                existing_qs = {
                    (q or "").strip().lower()
                    for (q,) in db.execute(
                        select(QAPair.question).where(QAPair.profile_id == profile_row.id)
                    ).all()
                }
                for item in new_qa_pairs:
                    q_text = (item.get("question") or "").strip()
                    a_text = (item.get("answer") or "").strip()
                    if q_text and a_text and q_text.lower() not in existing_qs:
                        existing_qs.add(q_text.lower())
                        db.add(
                            QAPair(
                                profile_id=profile_row.id,
                                question=q_text,
                                answer=a_text,
                                category="auto",
                                needs_review=True,
                            )
                        )
        db.commit()

    return {"job_id": queued_job_id, "status": outcome, "detail": detail}


# How many queued jobs the scheduler looks at per user to find safe ones.
_SCHEDULER_CANDIDATES = 200


@celery_app.task(name="app.worker.tasks.auto_apply_scheduled_users_task")
def auto_apply_scheduled_users_task() -> dict:
    """
    Scheduled Auto-Apply cron (runs twice daily via Celery Beat).
    For every user with auto_pilot_enabled=True, dispatches cloud_auto_apply_task
    for their highest-priority SAFE queued jobs, up to the remaining daily quota.
    Jobs that fail a guardrail (login site, low match, company cooldown) stay
    queued with an "Autopilot held: …" note for the user.
    """
    from app.models.job_search import JobSearchConfig, QueuedJob
    from app.models.user import User

    dispatched = 0
    held = 0
    with _sync_session() as db:
        configs = db.execute(
            select(JobSearchConfig).where(JobSearchConfig.auto_pilot_enabled == True)  # noqa: E712
        ).scalars().all()

        to_dispatch: list[tuple[str, str]] = []
        for cfg in configs:
            try:
                user = db.get(User, cfg.user_id)
                if not user:
                    continue
                # Planning read only — each task reserves its slot atomically.
                remaining = remaining_slots(
                    user.daily_apply_count, user.last_apply_reset, cfg.max_daily_applies
                )
                if remaining <= 0:
                    continue

                # Look past `remaining`: many top jobs may be held (login sites,
                # low match, cooldown), and the safe ones are further down.
                candidates = db.execute(
                    select(QueuedJob)
                    .where(
                        QueuedJob.user_id == cfg.user_id,
                        QueuedJob.status == "queued",
                    )
                    .order_by(QueuedJob.priority_score.desc(), QueuedJob.queued_at.desc())
                    .limit(_SCHEDULER_CANDIDATES)
                ).scalars().all()

                ap_settings = AutopilotSettings.from_config(cfg)
                recent = _recent_applied_companies(db, cfg.user_id, ap_settings.company_cooldown_days)
                picked = 0
                for job in candidates:
                    if picked >= remaining:
                        break
                    hold = scheduler_hold_reason(job, ap_settings, recent, cfg.company_blacklist or [])
                    if hold:
                        note = f"{HOLD_PREFIX}{hold}"
                        if job.error_message != note:
                            job.error_message = note
                        held += 1
                        continue
                    mark_claimed(job)
                    to_dispatch.append((str(job.id), str(cfg.user_id)))
                    picked += 1
                    # One job per company per run — the cooldown starts with this one.
                    if ap_settings.company_cooldown_days > 0:
                        company = normalize_company(job.company_name)
                        if company:
                            recent.add(company)
            except Exception:
                # One bad user row must not stop auto-apply for everyone after it.
                logger.exception("auto_apply_scheduled_users_task: user %s failed", cfg.user_id)
        # Commit the claims BEFORE the tasks start, so no task sees a stale status.
        db.commit()

    for job_id, uid in to_dispatch:
        cloud_auto_apply_task.delay(job_id, uid, trigger="scheduled")
        dispatched += 1

    logger.info("auto_apply_scheduled_users_task: dispatched=%d held=%d", dispatched, held)
    return {"dispatched": dispatched, "held": held}


# ─── Career page scanner ──────────────────────────────────────────────────────

@celery_app.task(
    name="app.worker.tasks.scan_post_sources_task",
    bind=True,
    max_retries=1,
    default_retry_delay=120,
)
def scan_post_sources_task(self, user_id: str) -> dict:
    """
    ETL pipeline for discovering jobs from social posts.

    Stages
    ------
    E (Extract)  — Google X-Ray LinkedIn posts, Google Forms discovery,
                   profile activity scraping, YouTube channel scraping
    T (Transform) — filter by user keywords/levels/categories, dedup
    L (Load)     — insert into queued_jobs

    Runs against: linkedin_post_sources, youtube_sources from user config.
    Also always runs the keyword-based LinkedIn post and Google Form searches.
    """
    from app.models.job_search import JobSearchConfig, QueuedJob
    from app.models.profile import LLMSettings
    from app.services.crypto import decrypt

    with _sync_session() as db:
        cfg = db.execute(
            select(JobSearchConfig).where(JobSearchConfig.user_id == user_id)
        ).scalar_one_or_none()
        if not cfg or not cfg.keywords:
            return {"skipped": "no config or no keywords"}

        # Fetch SerpAPI key (used for both Google Jobs and post search)
        llm_row = db.execute(
            select(LLMSettings).where(LLMSettings.user_id == user_id)
        ).scalar_one_or_none()
        from app.services.crypto import decrypt_for_user as _decrypt_for_user
        serpapi_key: str | None = None
        if llm_row and llm_row.encrypted_serpapi_key:
            serpapi_key = _decrypt_for_user(llm_row.encrypted_serpapi_key, user_id)

        youtube_api_key: str | None = None
        if llm_row and getattr(llm_row, "encrypted_youtube_key", None):
            youtube_api_key = _decrypt_for_user(llm_row.encrypted_youtube_key, user_id)

        li_at_cookie: str | None = None
        if llm_row and llm_row.encrypted_linkedin_cookie:
            li_at_cookie = _decrypt_for_user(llm_row.encrypted_linkedin_cookie, user_id)

        keywords = cfg.keywords
        expanded_kw = expand_keywords([k.lower() for k in keywords])
        exp_levels = list(cfg.experience_levels or [])
        user_cats = infer_user_categories(expanded_kw)
        blacklist = {c.lower() for c in (cfg.company_blacklist or [])}

        seen = build_seen_state(db, user_id)

        total_queued = 0
        results_by_source: dict[str, int] = {}

        # ── EXTRACT ──────────────────────────────────────────────────────────

        no_serpapi_note = None
        if not serpapi_key:
            no_serpapi_note = (
                "SerpAPI key not configured — LinkedIn post X-Ray and Google Forms search skipped. "
                "Add a free SerpAPI key in Search Config → Google Jobs section (100 searches/month free). "
                "Profile activity is still scanned via the extension when you visit those LinkedIn pages."
            )
            logger.info("Post ETL user=%s: skipping X-Ray search (no SerpAPI key)", user_id)

        # 1. LinkedIn post search (Google X-Ray, past 24h, 10 pages per keyword)
        post_jobs = post_sources_scraper.search_linkedin_posts(
            keywords=keywords,
            serpapi_key=serpapi_key,
            max_results=200,
        ) if serpapi_key else []
        logger.info("Post ETL user=%s: LinkedIn posts extracted=%d", user_id, len(post_jobs))

        # 2. Google Forms discovery (past week, 10 pages)
        form_jobs = post_sources_scraper.search_google_forms(
            keywords=keywords,
            serpapi_key=serpapi_key,
            max_results=100,
        ) if serpapi_key else []
        logger.info("Post ETL user=%s: Google forms extracted=%d", user_id, len(form_jobs))

        # 3. LinkedIn profile activity (specific people the user follows)
        profile_jobs: list[post_sources_scraper.PostJob] = []
        for profile_url in (cfg.linkedin_post_sources or []):
            pj = post_sources_scraper.scrape_profile_activity(
                profile_url=profile_url,
                keywords=keywords,
                serpapi_key=serpapi_key,
                li_at_cookie=li_at_cookie,
                max_results=50,
            )
            profile_jobs.extend(pj)
            logger.info("Post ETL user=%s: profile %s extracted=%d", user_id, profile_url, len(pj))

        # 4. YouTube channel monitoring
        yt_jobs: list[post_sources_scraper.PostJob] = []
        for yt_url in (cfg.youtube_sources or []):
            yj = post_sources_scraper.scrape_youtube_channel(
                channel_url=yt_url,
                keywords=keywords,
                youtube_api_key=youtube_api_key,
                max_results=20,
            )
            yt_jobs.extend(yj)
            logger.info("Post ETL user=%s: YouTube %s extracted=%d", user_id, yt_url, len(yj))

        # ── TRANSFORM + LOAD ─────────────────────────────────────────────────

        def _load_post_job(pj: post_sources_scraper.PostJob, source: str) -> bool:
            """Transform and load a single PostJob. Returns True if inserted."""
            if not pj.url or seen.is_url_seen(pj.url):
                return False
            if pj.title and is_garbage_title(pj.title):
                return False
            if pj.company and pj.company.lower() in blacklist:
                return False
            # Keyword + category filter
            if pj.title and not job_passes_filters(pj.title, expanded_kw, exp_levels, user_cats):
                return False
            if seen.is_title_dup(pj.title, pj.company):
                return False
            db.add(QueuedJob(
                user_id=user_id,
                job_url=pj.url,
                job_title=pj.title or "Job Opening",
                company_name=pj.company or None,
                salary_text=None,
                description_snippet=(pj.snippet or None),
                easy_apply=False,
                source=source,
                job_fingerprint=_job_fingerprint(pj.title or "", pj.company or ""),
                status="queued",
                enrich_status="done",  # post-source jobs are links/forms, not enrichable detail pages
            ))
            seen.add(pj.url, pj.title or "", pj.company or "")
            return True

        results_by_source = {"linkedin_post": 0, "google_form": 0, "linkedin_profile": 0, "youtube": 0}

        for pj in post_jobs:
            if _load_post_job(pj, "linkedin_post"):
                total_queued += 1
                results_by_source["linkedin_post"] += 1

        for pj in form_jobs:
            if _load_post_job(pj, "google_form"):
                total_queued += 1
                results_by_source["google_form"] += 1

        for pj in profile_jobs:
            if _load_post_job(pj, "linkedin_profile"):
                total_queued += 1
                results_by_source["linkedin_profile"] += 1

        for pj in yt_jobs:
            if _load_post_job(pj, "youtube"):
                total_queued += 1
                results_by_source["youtube"] += 1

        if total_queued:
            db.commit()

    logger.info("scan_post_sources_task user=%s: queued=%d by_source=%s", user_id, total_queued, results_by_source)
    result: dict = {"queued": total_queued, "by_source": results_by_source}
    if no_serpapi_note:
        result["note"] = no_serpapi_note
    return result


@celery_app.task(
    name="app.worker.tasks.scan_career_pages_task",
    bind=True,
    max_retries=1,
    default_retry_delay=60,
)
def scan_career_pages_task(
    self, user_id: str, category: str | None = None, track_active: bool = False
) -> dict:
    """
    Celery entry point. track_active=True when search_all_platforms_task counted
    this scan in the user's "searching" flag: the flag then stays on until the
    career pages are done, so the Jobs page keeps refreshing until their jobs land.
    """
    try:
        return _scan_career_pages(self, user_id, category)
    finally:
        if track_active:
            decrement_search_active(user_id)


def _scan_career_pages(self, user_id: str, category: str | None = None) -> dict:
    """
    Scrape each career page URL in the user's config. Uses the LLM to extract
    job listings from arbitrary HTML — handles any company's careers site.

    Falls back to basic link/keyword extraction when no LLM is configured.
    """
    import json
    import re

    from app.models.job_search import JobSearchConfig, QueuedJob
    from app.models.user import User

    with _sync_session() as db:
        cfg = db.execute(
            select(JobSearchConfig).where(JobSearchConfig.user_id == user_id)
        ).scalar_one_or_none()

        from app.worker.career_page_catalog import get_catalog_urls
        from app.worker.job_filters import _INDIA_COUNTRY_RE

        # Infer user's region from config location so catalog entries are filtered correctly.
        # e.g. a Delhi user should not see EU-only companies like Helsing.
        _cfg_loc = (cfg.location or "") if cfg else ""
        _user_region = "in" if _INDIA_COUNTRY_RE.search(_cfg_loc) else "global"
        selected_pkgs = getattr(cfg, "career_page_packages", None) if cfg else None
        catalog_urls = get_catalog_urls(
            user_regions=[_user_region],
            selected_packages=selected_pkgs,
        )

        # Without a config there are no keywords to filter the catalog against —
        # scanning would queue every opening from every catalog company.
        if not cfg:
            return {"skipped": "no search config"}

        user = db.get(User, user_id)
        if not user:
            return {"error": "user not found"}

        import uuid as _uuid
        from datetime import datetime as _dt
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        keywords_lower = [k.lower() for k in (cfg.keywords or [])]
        blacklist = {c.lower() for c in (cfg.company_blacklist or [])}
        exp_levels = list(cfg.experience_levels or [])
        expanded_kw = expand_keywords(keywords_lower) if keywords_lower else set()
        user_cats = infer_user_categories(expanded_kw) if expanded_kw else set()

        from app.services.career_pages import extract_career_page_urls

        # Merge user URLs + catalog URLs (unless scanning a specific user category)
        user_urls = extract_career_page_urls(cfg.career_page_urls, category=category)
        raw_urls: list[str] = user_urls if category else (user_urls + catalog_urls)
        career_urls: list[str] = []
        seen_career_urls: set[str] = set()
        for u in raw_urls:
            u = u.strip()
            if u and u not in seen_career_urls:
                seen_career_urls.add(u)
                career_urls.append(u)

        seen = build_seen_state(db, user_id)

        # Pool-first: deliver unseen matching career-page jobs already discovered by other users
        from app.services.job_pool import (
            acquire_scrape_plan,
            advance_search_cursor,
            compute_search_signature,
            match_pool_jobs_for_user,
            sync_enrichment_to_pool,
            upsert_pooled_jobs,
        )
        _, pool_career_ready = match_pool_jobs_for_user(db, user_id, "career_page", cfg, seen=seen)
        if pool_career_ready:
            db.commit()

        from app.models.profile import UserProfile as _CareerUserProfile
        from app.worker.job_filters import (
            extract_user_degree_rank as _career_extract_deg,
            _check_degree_eligibility as _career_check_deg,
        )
        _career_prof = db.execute(
            select(_CareerUserProfile).where(_CareerUserProfile.user_id == user_id)
        ).scalar_one_or_none()
        user_degree_rank = _career_extract_deg(_career_prof)
        _skills_raw = ((_career_prof.structured_data or {}).get("skills", []) if _career_prof else [])
        career_user_skills = [str(x) for x in _skills_raw] if isinstance(_skills_raw, list) else []
        remote_only = bool(getattr(cfg, "remote_only", False))

        total_added = pool_career_ready
        results_by_url: dict[str, int] = {}

        # Precompute shared pagination/freshness plans per career URL before thread pool fetch
        career_plans: dict[str, tuple[str, bool, int]] = {}
        for c_url in career_urls:
            c_sig = compute_search_signature("career_page", keywords_lower[:2], extra_url=c_url)
            c_scrape, c_page = acquire_scrape_plan(db, c_sig, "career_page", freshness_hours=6)
            career_plans[c_url] = (c_sig, c_scrape, c_page)

        from app.worker.career_page_catalog import CATALOG as _CATALOG
        catalog_templates = {e.url: e.search_url for e in _CATALOG if getattr(e, "search_url", None)}

        def _fetch_one_career_url(c_url: str) -> tuple[str, list[dict]]:
            import json as _json

            _, should_scrape, start_page = career_plans.get(c_url, ("", True, 1))
            if not should_scrape:
                return c_url, []

            # 6h Redis cache per (url, primary keyword, page) so 250+ catalog scans stay fast
            cache_key = f"jobbuddy:career_cache:v3:{hashlib.sha256((c_url + '|' + ','.join(keywords_lower[:2]) + '|' + str(start_page)).encode()).hexdigest()[:16]}"
            try:
                r = _redis_client()
                cached = r.get(cache_key)
                if cached:
                    return c_url, _json.loads(cached)
            except Exception:
                pass

            # The resolver works out HOW this site searches (ATS API, Workday
            # searchText, its own search form, or a probed ?param=) once, caches
            # that plan for 7 days, and runs the user's keywords through it with pagination.
            from app.worker.career_search import search_career_page
            plan, extracted = search_career_page(
                c_url,
                list(cfg.keywords or []),
                html_extractor=lambda html, url: _extract_jobs_from_html(html, url, keywords_lower, cfg),
                catalog_template=catalog_templates.get(c_url),
                start_page=start_page,
            )
            logger.info("Career search %s (page=%d) via %s: %d jobs", c_url, start_page, plan.kind, len(extracted))

            try:
                r = _redis_client()
                r.set(cache_key, _json.dumps(extracted), ex=6 * 3600)  # adapters already cap per board
            except Exception:
                pass
            return c_url, extracted

        import gc as _gc
        import os as _os
        from concurrent.futures import ThreadPoolExecutor
        _low_mem = (
            _os.environ.get("LOW_MEMORY_MODE", "").lower() in ("1", "true", "yes")
            or _os.environ.get("RENDER", "").lower() in ("1", "true", "yes")
        )
        if _low_mem:
            # One board in memory at a time: fetched on demand as the loop below
            # processes it. Fetching every board first held 50+ boards' results
            # at once and ran the 512 MB free-tier instance out of memory.
            def _fetch_safely(u: str) -> tuple[str, list[dict]]:
                try:
                    return _fetch_one_career_url(u)
                except Exception as exc:  # one bad site must not end the scan
                    logger.error("Career page %s fetch failed: %s", u, exc)
                    return u, []

            prefetched = (_fetch_safely(u) for u in career_urls)
        else:
            with ThreadPoolExecutor(max_workers=10) as pool:
                prefetched = list(pool.map(_fetch_one_career_url, career_urls))

        for career_url, jobs_data in prefetched:
            try:
                c_sig, c_scraped, _ = career_plans.get(career_url, ("", False, 1))
                if c_scraped and c_sig:
                    new_pool, _ = upsert_pooled_jobs(db, jobs_data, "career_page")
                    advance_search_cursor(db, c_sig, "career_page", len(jobs_data), new_pool)
                if not jobs_data:
                    results_by_url[career_url] = 0
                    continue

                from app.worker.job_enricher import enrich_job as _enrich_career_job
                from app.services.scraper import fetch_page as _scrape_job_page

                added = 0
                for job in jobs_data:
                    url   = job.get("url", "")
                    title = job.get("title") or ""
                    company = job.get("company") or _domain_to_company(career_url)

                    if not url or seen.is_url_seen(url):
                        continue
                    if seen.is_fingerprint_seen(title, company, job.get("location") or ""):
                        continue
                    if company and company.lower() in blacklist:
                        continue

                    # Early location & degree gates before fetching detail pages
                    early_loc = job.get("location") or ""
                    if early_loc:
                        loc_ok, loc_reason = location_matches_config(
                            early_loc, _cfg_loc, remote_only=remote_only
                        )
                        if not loc_ok:
                            logger.info("Career page LOC-REJECT %s url=%s", loc_reason, url)
                            continue
                    deg_ok, deg_reason = _career_check_deg(title, job.get("description") or "", user_degree_rank)
                    if not deg_ok:
                        logger.info("Career page DEGREE-REJECT %s url=%s", deg_reason, url)
                        continue

                    # ── Fetch job detail page: ATS jobs have content already; others need a visit ──
                    # ATS jobs (Greenhouse/Lever) include description from the API.
                    # For LLM/heuristic/Ashby jobs we visit the actual job URL.
                    # fetch_page has httpx → Playwright fallback for JS-rendered pages.
                    description = job.get("description") or ""
                    _raw_exp = job.get("experience")
                    experience_str = _raw_exp if _raw_exp and re.search(
                        r'\d|\bfresher\b', _raw_exp, re.I
                    ) else None
                    enriched_skills: list = []
                    enriched_salary: str | None = job.get("salary") or None
                    enriched_location: str | None = job.get("location") or None

                    # ATS jobs (Greenhouse/Lever) already carry full description from the API.
                    # Visiting their absolute_url returns an application form, not job info.
                    # Only visit the detail page for non-ATS sources that lack content.
                    needs_detail_page = (
                        not job.get("from_ats")  # never re-fetch ATS jobs; they already have content
                        and (
                            not description
                            or not experience_str
                            or (expanded_kw and not title_matches_keywords(title, expanded_kw))
                        )
                    )
                    if needs_detail_page:
                        try:
                            page = _scrape_job_page(url)   # httpx → Playwright fallback
                            if page.ok:
                                enriched = _enrich_career_job(
                                    url, "career_page",
                                    pre_fetched_html=page.html,
                                )
                                if enriched.get("closed"):
                                    logger.info("Career page CLOSED-REJECT %s", url)
                                    continue
                                description = enriched.get("description") or description
                                if not experience_str:
                                    raw_exp = enriched.get("experience")
                                    # Reject garbage like "NoYes" from ATS form scrapes
                                    if raw_exp and re.search(r'\d|\bfresher\b', raw_exp, re.I):
                                        experience_str = raw_exp
                                enriched_skills = enriched.get("skills") or []
                                if not enriched_salary:
                                    enriched_salary = enriched.get("salary")
                                if not enriched_location:
                                    enriched_location = enriched.get("location")
                        except Exception as _enr_err:
                            logger.debug("Career page detail fetch failed %s: %s", url, _enr_err)

                    # ── Keyword filter: title first; description fallback only for
                    # multi-word phrases ("software engineer") — single tokens like
                    # "software" appear in every tech job's description and would
                    # wave through Support/QA/Sales roles.
                    if expanded_kw:
                        phrase_kw = {k for k in expanded_kw if " " in k}
                        kw_hit = (
                            title_matches_keywords(title, expanded_kw)
                            or (description and phrase_kw
                                and any(p in description[:1500].lower() for p in phrase_kw))
                        )
                        if not kw_hit:
                            logger.debug("Career page KW-REJECT title=%r url=%s", title, url)
                            continue

                    # ── Category filter (title-based; quick) ──
                    if expanded_kw and category_excluded(title, user_cats, expanded_kw):
                        continue

                    # ── Level filter: experience years first, description scan, title fallback ──
                    if not experience_str and description:
                        from app.worker.job_enricher import _extract_experience as _extract_desc_exp
                        experience_str = _extract_desc_exp(description)
                    if exp_levels:
                        from app.worker.job_filters import _check_experience_level
                        level_ok, level_reason = _check_experience_level(
                            experience_str, cfg, title, description=description or ""
                        )
                        if not level_ok:
                            logger.info("Career page LEVEL-REJECT %s url=%s", level_reason, url)
                            continue

                    # ── Location & degree gates after detail enrichment ──
                    final_loc = enriched_location or job.get("location") or ""
                    loc_ok, loc_reason = location_matches_config(
                        final_loc, _cfg_loc, remote_only=remote_only
                    )
                    if not loc_ok:
                        logger.info("Career page LOC-REJECT %s url=%s", loc_reason, url)
                        continue

                    deg_ok, deg_reason = _career_check_deg(title, description, user_degree_rank)
                    if not deg_ok:
                        logger.info("Career page DEGREE-REJECT %s url=%s", deg_reason, url)
                        continue

                    from app.services.eligibility_engine import evaluate_job_eligibility
                    elig = evaluate_job_eligibility(
                        title=title,
                        location=final_loc,
                        description=description or "",
                        cfg_location=_cfg_loc,
                        cfg_experience_levels=exp_levels,
                        cfg_keywords=list(cfg.keywords or []),
                    )
                    if elig.eligibility == "REJECT":
                        logger.info("Career page ELIGIBILITY-REJECT %s reasons=%s", url, elig.rejection_reasons)
                        continue
                    if not experience_str and elig.minimum_experience_years:
                        experience_str = f"{elig.minimum_experience_years}+ years"

                    # ── Title+company dedup ──
                    if seen.is_title_dup(title, company):
                        logger.debug("Career page title dedup: %s @ %s", title, company)
                        continue

                    # Level for display/filtering: years data first, title signal fallback
                    from app.worker.job_filters import resolve_level
                    job_level = resolve_level(title, experience_str)
                    job_fp = _job_fingerprint(title, company, enriched_location or job.get("location") or "")
                    posted_at = _parse_posted_at(job.get("posted_at"))
                    # Some boards keep postings "open" for years (a 2018 Unacademy
                    # role was still listed). Older than ~4 months is not a real opening.
                    if posted_at and (datetime.utcnow() - posted_at).days > STALE_POSTING_DAYS:
                        logger.info("Career page STALE-REJECT posted=%s url=%s", posted_at.date(), url)
                        continue
                    # Rank on the same inputs as platform jobs: location, skill
                    # overlap with the user's resume, and freshness. Without
                    # these every career-page job scored the same.
                    job_priority = _compute_priority(
                        easy_apply=False,
                        salary_text=enriched_salary or "",
                        salary_min_cfg=getattr(cfg, "salary_min", None),
                        source="career_page",
                        title=title,
                        expanded_kw=expanded_kw,
                        from_ats=bool(job.get("from_ats")),
                        job_location=final_loc,
                        cfg_location=_cfg_loc,
                        remote_only=remote_only,
                        company_name=company,
                        user_skills=career_user_skills,
                        job_skills=enriched_skills,
                        description=description or "",
                        posted_at=posted_at,
                    )

                    db.execute(
                        pg_insert(QueuedJob.__table__).values(
                            id=_uuid.uuid4(),
                            user_id=user_id,
                            job_url=url,
                            job_title=title or None,
                            company_name=company or None,
                            location=enriched_location or job.get("location") or None,
                            salary_text=(enriched_salary[:255] if enriched_salary else None),
                            description=(description or None),
                            description_snippet=(description[:500] if description else None),
                            skills=enriched_skills or None,
                            experience_years=(experience_str[:100] if experience_str else None),
                            job_level=job_level or None,
                            job_fingerprint=job_fp,
                            priority_score=job_priority,
                            posted_at=posted_at,
                            easy_apply=False,
                            source="career_page",
                            status="queued",
                            enrich_status="done",
                            queued_at=_dt.utcnow(),
                        ).on_conflict_do_nothing(index_elements=["user_id", "job_url"])
                    )
                    seen.add(url, title, company, enriched_location or job.get("location") or "")
                    sync_enrichment_to_pool(
                        db,
                        url,
                        enriched={
                            "skills": enriched_skills,
                            "experience": experience_str,
                            "description": description,
                            "salary": enriched_salary,
                            "location": enriched_location or job.get("location"),
                        },
                        is_closed=False,
                    )
                    added += 1

                # Commit per URL — partial results saved even if a later URL fails
                if added:
                    db.commit()
                results_by_url[career_url] = added
                total_added += added
                if _low_mem:
                    del jobs_data
                    _gc.collect()

            except Exception as exc:
                logger.error("Career page %s failed — skipping, others unaffected: %s", career_url, exc)
                results_by_url[career_url] = 0
                db.rollback()   # drop any uncommitted adds from this URL

    logger.info("scan_career_pages_task user=%s: added=%d", user_id, total_added)
    return {"added": total_added, "by_url": results_by_url}


# Postings published longer ago than this are treated as stale and skipped.
STALE_POSTING_DAYS = 120


def _parse_posted_at(value) -> datetime | None:
    """ISO string from an ATS adapter -> naive UTC datetime (the DB stores naive UTC)."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        from datetime import timezone
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _domain_to_company(url: str) -> str:
    """Extract a human-readable company name from a URL."""
    import re
    # careers.company.com / jobs.company.com → captures company
    m = re.search(r"https?://(?:careers?|jobs?|work)\.([^./]+)", url)
    if m:
        return m.group(1).replace("-", " ").replace("_", " ").title()
    # www.company.com or company.com → skip generic subdomains, capture the real name
    m = re.search(r"https?://(?:(?:www\d*|app|portal|apply)\.)?([^./]+)", url)
    if m:
        name = m.group(1).lower()
        if name not in ("www", "app", "portal", "apply", "careers", "jobs"):
            return m.group(1).replace("-", " ").replace("_", " ").title()
    return "Unknown Company"


def _ats_extract_jobs(html: str, base_url: str, keywords_lower: list[str], experience_levels: list[str] | None = None) -> list[dict] | None:
    """
    Detect which ATS the company uses and fetch real job listings via the public API.

    Strategy:
    1. Scan HTML for explicit ATS markers (boards.greenhouse.io, jobs.lever.co, etc.)
    2. Check if base_url is itself an ATS URL (user pasted it directly)
    3. Probe Greenhouse/Lever/Ashby using the company slug extracted from base_url
       — many companies embed the ATS on their own domain without linking to it

    Supported: Greenhouse, Lever, Ashby.
    Returns None if no supported ATS detected or all probes 404/empty.
    """
    import re
    import httpx
    from bs4 import BeautifulSoup as _BS4
    from app.worker.browser_headers import chrome_json_headers
    from app.worker.job_enricher import _extract_experience as _ats_extract_exp

    _H = chrome_json_headers()

    def _strip_html_text(html_str: str) -> str:
        """Strip HTML tags (including style/script), return readable plain text."""
        try:
            soup = _BS4(html_str, "lxml")
            for dead in soup(["style", "script", "noscript"]):
                dead.decompose()
            return " ".join(soup.get_text(separator=" ").split())
        except Exception:
            return re.sub(r"<[^>]+>", " ", html_str)

    expanded = expand_keywords(keywords_lower)
    user_cats = infer_user_categories(expanded)

    def _kw_match(title: str) -> bool:
        if not title_matches_keywords(title, expanded):
            return False
        if experience_levels and not level_matches_config(title, experience_levels):
            return False
        if category_excluded(title, user_cats, expanded):
            return False
        return True

    def _gh_fetch(slug: str) -> list[dict] | None:
        try:
            resp = httpx.get(
                f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
                headers=_H, timeout=20.0, follow_redirects=True,
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            all_jobs = resp.json().get("jobs", [])
            if not all_jobs:
                return None
            jobs = []
            for j in all_jobs:
                if not j.get("absolute_url") or not _kw_match(j.get("title", "")):
                    continue
                # salary from metadata keyed_questions or pay_input_ranges
                salary = ""
                for meta in (j.get("metadata") or []):
                    if any(w in (meta.get("name") or "").lower() for w in ("salary", "compensation", "pay", "ctc")):
                        salary = str(meta.get("value") or "")
                        break
                # Greenhouse returns full HTML description in 'content' when ?content=true
                content_html = j.get("content", "") or ""
                full_desc = _strip_html_text(content_html) if content_html else None
                desc = full_desc[:6000] if full_desc else None
                exp = _ats_extract_exp(full_desc) if full_desc else None
                jobs.append({"title": j.get("title", ""), "url": j.get("absolute_url", ""),
                             "location": (j.get("location") or {}).get("name", ""),
                             "salary": salary, "description": desc, "experience": exp,
                             "from_ats": True})
            logger.info("ATS Greenhouse/%s: %d/%d matched", slug, len(jobs), len(all_jobs))
            return jobs[:50]
        except Exception as exc:
            logger.debug("ATS Greenhouse/%s: %s", slug, exc)
            return None

    def _lever_fetch(slug: str) -> list[dict] | None:
        try:
            resp = httpx.get(
                f"https://api.lever.co/v0/postings/{slug}?mode=json",
                headers=_H, timeout=20.0, follow_redirects=True,
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            all_jobs = resp.json()
            if not all_jobs:
                return None
            jobs = []
            for j in all_jobs:
                url = j.get("hostedUrl", "") or j.get("applyUrl", "")
                if not url or not _kw_match(j.get("text", "")):
                    continue
                # Lever stores salary in salaryDescription or salaryRange
                salary = j.get("salaryDescription") or j.get("salaryRange") or ""
                if isinstance(salary, dict):
                    lo, hi = salary.get("min", ""), salary.get("max", "")
                    curr = salary.get("currency", "")
                    salary = f"{curr}{lo}–{hi}".strip("–") if lo or hi else ""
                # Lever returns description HTML + plain text + lists (requirements)
                desc_html = j.get("description", "") or ""
                desc_plain = j.get("descriptionPlain", "") or ""
                lists_text = " ".join(
                    item if isinstance(item, str) else (item.get("text", "") if isinstance(item, dict) else "")
                    for lst in (j.get("lists") or [])
                    for item in ([lst.get("content")] if isinstance(lst.get("content"), str)
                                 else (lst.get("content") or []))
                )
                desc = (desc_plain or _strip_html_text(desc_html) or "") + (" " + lists_text if lists_text else "")
                desc = desc.strip()[:6000] or None
                exp = _ats_extract_exp(desc) if desc else None
                jobs.append({"title": j.get("text", ""), "url": url,
                             "location": (j.get("categories") or {}).get("location", ""),
                             "salary": str(salary) if salary else "",
                             "description": desc, "experience": exp,
                             "from_ats": True})
            logger.info("ATS Lever/%s: %d/%d matched", slug, len(jobs), len(all_jobs))
            return jobs[:50]
        except Exception as exc:
            logger.debug("ATS Lever/%s: %s", slug, exc)
            return None

    def _ashby_fetch(slug: str) -> list[dict] | None:
        try:
            resp = httpx.post(
                "https://jobs.ashbyhq.com/api/non-user-graphql",
                json={
                    "operationName": "ApiJobBoardWithTeams",
                    "variables": {"organizationHostedJobsPageName": slug},
                    "query": (
                        "query ApiJobBoardWithTeams($organizationHostedJobsPageName: String!) {"
                        "  jobBoard: jobBoardWithTeams(organizationHostedJobsPageName: $organizationHostedJobsPageName) {"
                        "    jobPostings { id title locationName isRemote } } }"
                    ),
                },
                headers={**_H, "Content-Type": "application/json"},
                timeout=20.0,
            )
            resp.raise_for_status()
            postings = (
                resp.json().get("data", {}).get("jobBoard") or {}
            ).get("jobPostings", [])
            if not postings:
                return None
            jobs = [
                {"title": j.get("title", ""),
                 "url": f"https://jobs.ashbyhq.com/{slug}/{j.get('id', '')}",
                 "location": j.get("locationName") or ("Remote" if j.get("isRemote") else ""),
                 "description": None, "experience": None, "from_ats": True}
                for j in postings
                if j.get("id") and _kw_match(j.get("title", ""))
            ]
            logger.info("ATS Ashby/%s: %d/%d matched", slug, len(jobs), len(postings))
            return jobs[:50]
        except Exception as exc:
            logger.debug("ATS Ashby/%s: %s", slug, exc)
            return None

    # ── 1. Direct ATS URL (user pasted the board URL) ────────────────────────
    if "boards.greenhouse.io/" in base_url:
        slug = base_url.rstrip("/").split("boards.greenhouse.io/")[-1].split("/")[0]
        return _gh_fetch(slug)
    if "jobs.lever.co/" in base_url:
        slug = base_url.rstrip("/").split("jobs.lever.co/")[-1].split("/")[0]
        return _lever_fetch(slug)
    if "jobs.ashbyhq.com/" in base_url:
        slug = base_url.rstrip("/").split("jobs.ashbyhq.com/")[-1].split("/")[0]
        return _ashby_fetch(slug)

    # ── 2. Explicit ATS markers in the page HTML ─────────────────────────────
    m_gh = re.search(r'boards\.greenhouse\.io/([a-z0-9_-]+)', html, re.IGNORECASE)
    if m_gh:
        result = _gh_fetch(m_gh.group(1))
        if result is not None:
            return result

    m_lever = re.search(r'jobs\.lever\.co/([a-z0-9_-]+)', html, re.IGNORECASE)
    if m_lever:
        result = _lever_fetch(m_lever.group(1))
        if result is not None:
            return result

    m_ashby = re.search(r'jobs\.ashbyhq\.com/([a-z0-9_-]+)', html, re.IGNORECASE)
    if m_ashby:
        result = _ashby_fetch(m_ashby.group(1))
        if result is not None:
            return result

    # ── 3. Probe using company slug from URL ──────────────────────────────────
    # Many companies embed the ATS on their own domain without external links.
    # Extract the slug (e.g. "stripe" from stripe.com, "palantir" from palantir.com)
    # and try each ATS API in order.
    slug_m = re.search(
        r'https?://(?:www\.|careers?\.|jobs?\.)?([a-z0-9-]+)\.',
        base_url, re.IGNORECASE,
    )
    if slug_m:
        slug = slug_m.group(1).lower()
        logger.info("ATS probe: trying slug=%s from %s", slug, base_url)
        for fetcher in (_gh_fetch, _lever_fetch, _ashby_fetch):
            result = fetcher(slug)
            if result is not None:
                return result

    return None  # No supported ATS detected or all empty


def _extract_jobs_from_html(
    html: str,
    base_url: str,
    keywords_lower: list[str],
    cfg,
) -> list[dict]:
    """
    Extract job listings from career page HTML.

    Strategy:
    1. ATS detection (Greenhouse / Lever / Ashby public APIs) — most reliable.
    2. LLM extraction if API key is configured.
    3. Heuristic link extraction as last resort.
    """
    # ATS detection first — bypasses JS rendering and nav-link noise entirely
    exp_levels = list(cfg.experience_levels or []) if cfg else []
    ats_jobs = _ats_extract_jobs(html, base_url, keywords_lower, exp_levels)
    if ats_jobs is not None:
        return ats_jobs

    if cfg:
        # Cache LLM results per user + search filters + URL + HTML fingerprint so
        # repeated scans by the same user don't burn API calls, while different users
        # or search criteria never bleed into each other.
        cache_material = (
            f"{cfg.user_id}:{','.join(sorted(keywords_lower))}:{cfg.location or ''}:"
            f"{base_url}:{html[:2000]}"
        )
        cache_key = hashlib.sha256(cache_material.encode()).hexdigest()[:16]
        if cache_key in _career_page_cache:
            logger.info("Career page LLM cache hit: %s", base_url)
            return _career_page_cache[cache_key]

        # Try LLM extraction
        llm_jobs: list[dict] | None = None
        try:
            from app.models.profile import LLMSettings

            with _sync_session() as db2:
                from sqlalchemy import select as sa_select
                llm_cfg = db2.execute(
                    sa_select(LLMSettings).where(LLMSettings.user_id == cfg.user_id)
                ).scalar_one_or_none()

            if llm_cfg and llm_cfg.encrypted_api_key:
                llm_jobs = _llm_extract_jobs(html, base_url, keywords_lower, llm_cfg, cfg)
        except Exception as e:
            logger.debug("LLM extraction unavailable: %s — using heuristics", e)

        if llm_jobs:
            # Evict oldest entry when cache is full to keep memory bounded
            if len(_career_page_cache) >= 500:
                _career_page_cache.pop(next(iter(_career_page_cache)))
            _career_page_cache[cache_key] = llm_jobs
            return llm_jobs

    return _heuristic_extract_jobs(html, base_url, keywords_lower, exp_levels)


def _llm_extract_jobs(html, base_url, keywords_lower, llm_cfg, cfg) -> list[dict] | None:
    """Use the user's LLM to extract job listings from the HTML."""
    import re
    from app.agent.llm_client import get_llm, get_api_keys, run_with_key_rotation

    try:
        api_keys = get_api_keys(llm_cfg)
        if not api_keys:
            return None

        # Strip scripts/styles, truncate to ~8000 chars
        clean = re.sub(r"<script[\s\S]*?</script>", "", html, flags=re.IGNORECASE)
        clean = re.sub(r"<style[\s\S]*?</style>", "", clean, flags=re.IGNORECASE)
        clean = re.sub(r"<[^>]+>", " ", clean)
        clean = re.sub(r"\s+", " ", clean).strip()[:8000]

        keyword_hint = ", ".join(cfg.keywords or ["software engineer"])
        location_hint = cfg.location or "any location"

        prompt = f"""Extract job listings from this career page text. I'm looking for: {keyword_hint} in {location_hint}.

Return ONLY a JSON array (no markdown) with objects like:
{{"title": "...", "url": "...", "location": "...", "description": "..."}}

Rules:
- "url" must be an absolute URL. If relative, prepend: {base_url}
- Only include jobs that match roles like: {keyword_hint}
- "description" should be 1-2 sentences max
- If no matching jobs found, return []

Career page text:
{clean}"""

        import asyncio
        from langchain_core.messages import HumanMessage
        response = asyncio.run(
            run_with_key_rotation(
                api_keys,
                lambda key: get_llm(llm_cfg.provider, key, llm_cfg.model_name).ainvoke([HumanMessage(content=prompt)]),
            )
        )
        content = getattr(response, "content", str(response))

        # Parse JSON
        m = re.search(r"\[[\s\S]*\]", content)
        if m:
            import json
            jobs = json.loads(m.group())
            if isinstance(jobs, list):
                return jobs[:20]
    except Exception as e:
        logger.debug("LLM job extraction failed: %s", e)
    return None


def _heuristic_extract_jobs(
    html: str,
    base_url: str,
    keywords_lower: list[str],
    exp_levels: list[str] | None = None,
) -> list[dict]:
    """
    Fallback link extraction when ATS/LLM paths are unavailable.

    Filtering pipeline (same as every other scraper):
    1. URL must look like a specific job posting (not /jobs at root or a nav link).
    2. Link text must match the user's expanded keyword set.
    3. Level must match user's configured experience levels (if set).
    4. Category must not be excluded (e.g. no sales/HR/marketing links for a dev search).

    Without keywords configured only step 1 applies (discovery mode).
    """
    import re
    from urllib.parse import urljoin
    from app.worker.job_filters import (
        expand_keywords, title_matches_keywords,
        level_matches_config, infer_user_categories, category_excluded,
    )

    # URL must contain a job-specific path segment AND a slug/id (or query job ID like ?gh_jid=...)
    _JOB_URL_RE = re.compile(
        r"/(job|jobs|career|careers|position|positions|opening|openings"
        r"|vacancy|vacancies|role|roles|posting|postings|opportunity)"
        r"(?:/[^/?#]{3,}|/?\?(?:gh_jid|job_?id|req(?:id)?|id|opening|position)=[^&#]{2,})",
        re.IGNORECASE,
    )
    _SKIP_URL_RE = re.compile(
        r"(mailto:|javascript:|#"
        r"|/tag/|/category/|/page/|/search"
        r"|[?&]page=\d"  # pagination links ("?page=2") are navigation, not postings
        r"|sign[-_]?in|log[-_]?in|register|sign[-_]?up"
        r"|about|contact|privacy|terms|cookie|faq"
        r"|talent.community|talent-community|talentcommunity"
        r"|home/?$"
        # Non-job informational/legal career-section pages
        r"|labor.condition|/lca[/-]|/eeo|/equal.opportunit"
        r"|/diversity|/inclusion|/accessibility|/accommodation"
        r"|/disability|/affirmative|/notice|/disclaimer"
        r"|/benefit|/perk|/culture|/life.at|/work.with.us"
        r"|/our.team|/meet.the.team|/leadership|/executive"
        r"|/press|/news|/blog|/event|/resource|/report"
        r"|/sitemap|/application-tips|/interview-tips"
        r"|/campus|/programs?$|/internship-program)",
        re.IGNORECASE,
    )
    _SKIP_TEXT_RE = re.compile(
        r"^(next|prev|previous|more|see all|view all|load more|sign in|log in"
        r"|register|apply|submit|back|forward|home|menu|close|search"
        r"|locations?|categories|departments?|job types?|job functions?"
        r"|join talent community|talent community|our team|meet the team"
        r"|careers?|work with us|life at|about us|benefits?|culture"
        r"|search all jobs?|browse jobs?|all jobs?)$",
        re.IGNORECASE,
    )
    _TEMPLATE_RE = re.compile(r"\{\{|\}\}|<%|%>")

    expanded_kw = expand_keywords(keywords_lower) if keywords_lower else set()
    user_cats = infer_user_categories(expanded_kw) if expanded_kw else set()

    jobs: list[dict] = []
    seen_urls: set[str] = set()

    for m in re.finditer(
        r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
        html,
        re.IGNORECASE | re.DOTALL,
    ):
        href = m.group(1).strip()
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2))).strip()

        if not href or not text or len(text) < 8 or len(text) > 180:
            continue
        if _TEMPLATE_RE.search(text) or _TEMPLATE_RE.search(href):
            continue
        if _SKIP_TEXT_RE.match(text):
            continue

        full_url = urljoin(base_url, href)
        if full_url in seen_urls:
            continue
        if _SKIP_URL_RE.search(full_url):
            continue

        # Gate 1: URL must look like an individual job posting
        if not _JOB_URL_RE.search(full_url):
            continue

        # Keyword + category gates only when keywords are configured
        if expanded_kw:
            if not title_matches_keywords(text, expanded_kw):
                continue
            if category_excluded(text, user_cats, expanded_kw):
                continue
        # Level gate always runs when exp_levels configured
        if exp_levels and not level_matches_config(text, exp_levels):
            continue

        seen_urls.add(full_url)
        jobs.append({"title": text, "url": full_url, "location": None, "description": None})
        if len(jobs) >= 20:
            break

    return jobs
