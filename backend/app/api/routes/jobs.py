"""
Jobs routes — search configuration, queue management, auto-pilot, and career page scanning.

ENDPOINTS:
  GET  /jobs/config               — get current search config (or defaults)
  PUT  /jobs/config               — save / update search config
  GET  /jobs/queue                — list queued jobs (extension polls this)
  GET  /jobs/queue/page           — one page of jobs for the dashboard (slim rows,
                                    server-side filter / sort / search, facets, total)
  GET  /jobs/queue/{id}           — one job with its full description
  POST /jobs/queue/bulk           — extension submits bulk-discovered jobs
  POST /jobs/queue/{id}/done      — mark a queued job as applied (called by extension)
  POST /jobs/queue/{id}/failed    — mark a queued job as failed
  POST /jobs/queue/{id}/skipped   — deliberate user skip from the copilot banner
  POST /jobs/queue/{id}/paused    — mark paused; stores which fields blocked auto-fill
  POST /jobs/queue/{id}/retry     — move paused → queued (after user answers blocked fields)
  GET  /jobs/queue/stats          — counts per status
  GET  /jobs/blocked-fields       — aggregated list of questions blocking paused jobs
  DELETE /jobs/queue/clear        — delete done/failed/skipped jobs
  POST /jobs/trigger              — manually fire a LinkedIn search now
  POST /jobs/scan-careers         — trigger career page scraping for configured URLs
  POST /jobs/analyze-ats          — scrape an external ATS page (Playwright for JS-SPAs),
                                    return visible text + form fields for AI pre-filling
"""
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, delete, func
from sqlalchemy.orm import defer, load_only

from app.database import get_db
from app.api.deps import get_current_user
from app.models.user import User
from app.models.job_search import JobSearchConfig, QueuedJob
from app.rag.resume_parser import SKILL_LABEL_RE
from app.services.apply_quota import (
    DEFAULT_MAX_DAILY,
    consume_slot_stmt,
    mark_claimed,
    remaining_slots,
)
from app.services.career_pages import (
    normalize_career_pages,
    extract_career_page_urls,
    list_career_categories,
)

router = APIRouter()

VALID_EXPERIENCE_LEVELS = {"internship", "entry", "junior", "mid", "associate", "senior", "lead", "exec"}
VALID_JOB_TYPES = {"full-time", "part-time", "contract", "internship", "freelance"}
VALID_PLATFORMS = {"linkedin", "indeed", "internshala", "naukri", "acciojobs", "google", "wellfound", "ycombinator", "remoteok", "himalayas"}


# ─── Schemas ──────────────────────────────────────────────────────────────────

class CareerPageItem(BaseModel):
    url: str
    category: str = "General"
    label: str | None = None


class JobSearchConfigRequest(BaseModel):
    keywords: list[str] = Field(default_factory=list)
    location: str | None = None
    remote_only: bool = False
    experience_levels: list[str] = Field(default_factory=list)
    max_daily_applies: int = Field(default=5, ge=1, le=50)
    search_interval_hours: int = Field(default=6, ge=1, le=24)
    enabled: bool | None = None
    # Enhanced filters
    salary_min: int | None = None
    salary_currency: str = "USD"   # "USD" or "INR"
    job_types: list[str] = Field(default_factory=list)
    company_blacklist: list[str] = Field(default_factory=list)
    career_page_urls: list[str] = Field(default_factory=list)
    career_page_packages: list[str] | None = None
    career_pages: list[CareerPageItem] | None = None
    # Social post sources
    linkedin_post_sources: list[str] = Field(default_factory=list)  # LinkedIn profile activity URLs
    youtube_sources: list[str] = Field(default_factory=list)         # YouTube channel URLs
    # Auto-pilot
    auto_pilot_enabled: bool = False
    auto_submit_delay: int = Field(default=5, ge=3, le=30)
    # Smart autopilot guardrails — see app/services/autopilot_policy.py
    autopilot_min_match_score: int = Field(default=4, ge=1, le=5)
    autopilot_allow_ai_answers: bool = False
    autopilot_company_cooldown_days: int = Field(default=30, ge=0, le=365)
    # Platforms to auto-search (defaults to LinkedIn only for backwards compat)
    platforms: list[str] = Field(default_factory=lambda: ["linkedin"])
    # How many days back each scraper should look for new postings
    search_days: int = Field(default=7, ge=1, le=30)


class JobSearchConfigResponse(BaseModel):
    id: str
    keywords: list[str]
    location: str | None
    remote_only: bool
    experience_levels: list[str]
    max_daily_applies: int
    search_interval_hours: int
    enabled: bool
    last_run_at: str | None
    salary_min: int | None
    salary_currency: str
    job_types: list[str]
    company_blacklist: list[str]
    career_page_urls: list[str]
    career_page_packages: list[str] | None = None
    career_pages: list[CareerPageItem] = Field(default_factory=list)
    career_categories: list[str] = Field(default_factory=list)
    linkedin_post_sources: list[str]
    youtube_sources: list[str]
    auto_pilot_enabled: bool
    auto_submit_delay: int
    autopilot_min_match_score: int = 4
    autopilot_allow_ai_answers: bool = False
    autopilot_company_cooldown_days: int = 30
    platforms: list[str]
    search_days: int

    model_config = {"from_attributes": True}


class QueuedJobResponse(BaseModel):
    id: str
    job_url: str
    job_title: str | None
    company_name: str | None
    location: str | None
    status: str
    queued_at: str
    # Enhanced fields
    salary_text: str | None = None
    description_snippet: str | None = None
    easy_apply: bool = True
    source: str | None = None
    blocked_fields: list[str] | None = None
    error_message: str | None = None
    # LLM match analysis
    match_score: int | None = None
    match_reason: str | None = None
    match_verdict: str | None = None
    # ETL enrichment fields
    skills: list[str] | None = None
    experience_years: str | None = None
    job_level: str | None = None
    job_type: str | None = None
    description: str | None = None
    enrich_status: str | None = None
    apply_mode: str = "cloud"
    # Set by /queue/page so the UI shows the same level the server filters on.
    level: str | None = None
    priority_score: int | None = None
    # When the employer published the job (from the ATS API), if known.
    posted_at: str | None = None

    model_config = {"from_attributes": True}

    @model_validator(mode="after")
    def _set_apply_mode(self) -> "QueuedJobResponse":
        from app.worker.queue_utils import classify_apply_mode
        self.apply_mode = classify_apply_mode(self.job_url, self.source)
        return self


class QueueStats(BaseModel):
    queued: int
    applying: int
    done: int
    failed: int
    skipped: int
    paused: int
    pending_enrichment: int = 0
    total: int


class BulkQueueItem(BaseModel):
    job_url: str
    job_title: str | None = None
    company_name: str | None = None
    location: str | None = None
    salary_text: str | None = None
    description_snippet: str | None = None
    easy_apply: bool = True
    source: str = "extension"


class BulkQueueRequest(BaseModel):
    jobs: list[BulkQueueItem]


class PauseJobRequest(BaseModel):
    blocked_fields: list[str]
    error_message: str | None = None


# ─── Config endpoints ─────────────────────────────────────────────────────────

@router.get("/career-catalog")
async def get_career_catalog(current_user: User = Depends(get_current_user)):
    """Return the career-page packages and the catalog of live ATS job boards."""
    from app.worker.career_page_catalog import CATALOG, get_catalog_packages

    return {
        "packages": get_catalog_packages(),
        "total": len(CATALOG),
        "entries": [
            {
                "company": e.company,
                "url": e.url,
                "ats": e.ats,
                "package": e.package,
                "packages": list(e.packages),
                "regions": e.regions or ["global"],
            }
            for e in CATALOG
        ],
    }


@router.get("/config", response_model=JobSearchConfigResponse)
async def get_search_config(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.cache import user_cache_get, user_cache_set
    uid = str(current_user.id)
    cached = await user_cache_get(uid, "config")
    if cached is not None:
        return cached

    result = await db.execute(
        select(JobSearchConfig).where(JobSearchConfig.user_id == current_user.id)
    )
    cfg = result.scalar_one_or_none()
    if not cfg:
        raise HTTPException(status_code=404, detail="No search config yet. Save one first.")
    resp = _config_to_response(cfg)
    await user_cache_set(uid, "config", resp.model_dump(), ttl_sec=120)
    return resp


@router.put("/config", response_model=JobSearchConfigResponse)
async def save_search_config(
    body: JobSearchConfigRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    bad_levels = set(body.experience_levels) - VALID_EXPERIENCE_LEVELS
    if bad_levels:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid experience levels: {bad_levels}. Valid: {VALID_EXPERIENCE_LEVELS}",
        )
    bad_types = set(body.job_types) - VALID_JOB_TYPES
    if bad_types:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid job types: {bad_types}. Valid: {VALID_JOB_TYPES}",
        )
    bad_platforms = set(body.platforms) - VALID_PLATFORMS
    if bad_platforms:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid platforms: {bad_platforms}. Valid: {VALID_PLATFORMS}",
        )

    result = await db.execute(
        select(JobSearchConfig).where(JobSearchConfig.user_id == current_user.id)
    )
    cfg = result.scalar_one_or_none()

    resolved_enabled = (
        body.enabled
        if body.enabled is not None
        else (cfg.enabled if cfg else bool(body.keywords))
    )
    if cfg and cfg.last_run_at is None and body.keywords and body.enabled is None:
        resolved_enabled = True

    if body.career_pages is not None:
        resolved_career_pages = normalize_career_pages([p.model_dump() for p in body.career_pages])
    else:
        existing_by_url = {p["url"]: p for p in normalize_career_pages(cfg.career_page_urls if cfg else [])}
        resolved_career_pages = []
        for url in extract_career_page_urls(body.career_page_urls):
            resolved_career_pages.append(
                existing_by_url.get(url, {"url": url, "category": "General", "label": None})
            )

    fields = {
        # Strip resume sub-labels ("Languages: Java" -> "Java") and blanks.
        "keywords": [k for k in (SKILL_LABEL_RE.sub("", kw or "").strip() for kw in body.keywords) if k],
        "location": body.location,
        "remote_only": body.remote_only,
        "experience_levels": body.experience_levels,
        "max_daily_applies": body.max_daily_applies,
        "search_interval_hours": body.search_interval_hours,
        "enabled": resolved_enabled,
        "salary_min": body.salary_min,
        "salary_currency": body.salary_currency if body.salary_currency in ("USD", "INR") else "USD",
        "job_types": body.job_types,
        "company_blacklist": body.company_blacklist,
        "career_page_urls": resolved_career_pages,
        "career_page_packages": body.career_page_packages,
        "linkedin_post_sources": body.linkedin_post_sources,
        "youtube_sources": body.youtube_sources,
        "auto_pilot_enabled": body.auto_pilot_enabled,
        "auto_submit_delay": body.auto_submit_delay,
        "autopilot_min_match_score": body.autopilot_min_match_score,
        "autopilot_allow_ai_answers": body.autopilot_allow_ai_answers,
        "autopilot_company_cooldown_days": body.autopilot_company_cooldown_days,
        "platforms": body.platforms or ["linkedin"],
        "search_days": body.search_days,
    }

    search_changed = (
        cfg is None
        or cfg.last_run_at is None
        or (cfg.keywords or []) != fields["keywords"]
        or (cfg.location or None) != fields["location"]
        or bool(cfg.remote_only) != bool(fields["remote_only"])
        or (cfg.experience_levels or []) != fields["experience_levels"]
        or (cfg.job_types or []) != fields["job_types"]
        or (cfg.platforms or ["linkedin"]) != fields["platforms"]
        or getattr(cfg, "career_page_packages", None) != fields["career_page_packages"]
        or (cfg.search_days or 7) != fields["search_days"]
    )

    if cfg:
        for k, v in fields.items():
            setattr(cfg, k, v)
    else:
        cfg = JobSearchConfig(user_id=current_user.id, **fields)
        db.add(cfg)

    await db.commit()
    await db.refresh(cfg)
    from app.services.cache import invalidate_user_cache
    await invalidate_user_cache(str(current_user.id))

    if search_changed and cfg.keywords:
        try:
            from app.services.search_flags import mark_search_active
            mark_search_active(str(current_user.id))
            _send("search_all_platforms_task", str(current_user.id))
        except Exception:
            pass  # Best-effort: config save still succeeds if Celery/Redis is offline

    return _config_to_response(cfg)


def _config_to_response(cfg: JobSearchConfig) -> JobSearchConfigResponse:
    norm_pages = normalize_career_pages(cfg.career_page_urls or [])
    return JobSearchConfigResponse(
        id=str(cfg.id),
        keywords=cfg.keywords or [],
        location=cfg.location,
        remote_only=cfg.remote_only,
        experience_levels=cfg.experience_levels or [],
        max_daily_applies=cfg.max_daily_applies,
        search_interval_hours=cfg.search_interval_hours,
        enabled=cfg.enabled,
        last_run_at=cfg.last_run_at.isoformat() if cfg.last_run_at else None,
        salary_min=cfg.salary_min,
        salary_currency=cfg.salary_currency or "USD",
        job_types=cfg.job_types or [],
        company_blacklist=cfg.company_blacklist or [],
        career_page_urls=[p["url"] for p in norm_pages],
        career_pages=[CareerPageItem(**p) for p in norm_pages],
        career_categories=list_career_categories(norm_pages),
        career_page_packages=getattr(cfg, "career_page_packages", None),
        linkedin_post_sources=cfg.linkedin_post_sources or [],
        youtube_sources=cfg.youtube_sources or [],
        auto_pilot_enabled=cfg.auto_pilot_enabled,
        auto_submit_delay=cfg.auto_submit_delay or 5,
        autopilot_min_match_score=getattr(cfg, "autopilot_min_match_score", None) or 4,
        autopilot_allow_ai_answers=bool(getattr(cfg, "autopilot_allow_ai_answers", False)),
        autopilot_company_cooldown_days=(
            30 if getattr(cfg, "autopilot_company_cooldown_days", None) is None
            else cfg.autopilot_company_cooldown_days
        ),
        platforms=cfg.platforms or ["linkedin"],
        search_days=cfg.search_days or 7,
    )


# ─── Queue endpoints ──────────────────────────────────────────────────────────

def _freshness_col():
    """COALESCE(posted_at, queued_at); queued_at alone until the posted_at migration runs."""
    posted = getattr(QueuedJob, "posted_at", None)
    return func.coalesce(posted, QueuedJob.queued_at) if posted is not None else QueuedJob.queued_at


def _freshness(j: QueuedJob) -> datetime:
    return getattr(j, "posted_at", None) or j.queued_at or datetime.min


# user_id -> (signature, kept job ids). Per process; see _load_queue_rows.
_CFG_FILTER_CACHE: dict[str, tuple[tuple, set]] = {}


async def _load_queue_rows(
    db: AsyncSession,
    user: User,
    status: str | None,
    include_pending: bool,
    match_config_location: bool,
    limit: int | None = None,
    need_description: bool = False,
) -> tuple[list[QueuedJob], JobSearchConfig | None]:
    """
    Queue rows after read-time dedupe and (optionally) config matching.

    PERFORMANCE: the full `description` (up to 8 KB per job) is deferred unless the
    degree check needs it (match_config_location). Before this, every Jobs page
    load pulled and serialized every description: ~2.5 MB for 500 jobs.
    """
    import asyncio
    from sqlalchemy.orm import defer
    from app.models.application import Application
    from app.models.profile import UserProfile
    from app.worker.location_matcher import location_matches_config
    from app.worker.queue_utils import canonical_url

    q = select(QueuedJob).where(QueuedJob.user_id == user.id)
    if status:
        q = q.where(QueuedJob.status == status)
    elif not include_pending:
        q = q.where(QueuedJob.status != "pending_enrichment")
    if not need_description:
        q = q.options(defer(QueuedJob.description), defer(QueuedJob.celery_task_id))
    q = q.order_by(desc(QueuedJob.priority_score), desc(_freshness_col()))
    if limit is not None:
        q = q.limit(limit)

    jobs = list((await db.execute(q)).scalars().all())
    applied_rows = (
        await db.execute(select(Application.job_url).where(Application.user_id == user.id))
    ).scalars().all()
    cfg = (
        await db.execute(select(JobSearchConfig).where(JobSearchConfig.user_id == user.id))
    ).scalar_one_or_none()
    prof = None
    if match_config_location:
        prof_row = (
            await db.execute(
                select(
                    UserProfile.updated_at,
                    UserProfile.structured_data,
                    func.left(UserProfile.resume_text, 4000).label("resume_text"),
                ).where(UserProfile.user_id == user.id)
            )
        ).first()
        if prof_row is not None:
            from types import SimpleNamespace as _SimpleNS
            prof = _SimpleNS(
                updated_at=prof_row.updated_at,
                structured_data=prof_row.structured_data,
                resume_text=prof_row.resume_text,
            )
    applied_urls = {canonical_url(u) for u in applied_rows if u}

    seen_urls: set[str] = set()
    seen_title_co: set[tuple[str, str]] = set()
    deduped_jobs: list[QueuedJob] = []
    for j in jobs:
        cu = canonical_url(j.job_url)
        if status == "queued" and cu in applied_urls:
            continue
        if cu in seen_urls:
            continue
        t_key = (j.job_title or "").strip().lower()
        c_key = (j.company_name or "").strip().lower()
        if t_key and c_key and (t_key, c_key) in seen_title_co:
            continue
        seen_urls.add(cu)
        if t_key and c_key:
            seen_title_co.add((t_key, c_key))
        deduped_jobs.append(j)
    jobs = deduped_jobs

    if match_config_location and cfg:
        from app.worker.job_filters import (
            _check_experience_level,
            _check_degree_eligibility,
            extract_user_degree_rank,
        )
        user_deg_rank = extract_user_degree_rank(prof)

        # The config filter (geo matching + degree regex over full descriptions)
        # costs ~175 ms per 500 jobs. Its result only changes when the jobs, the
        # config or the profile change, so cache the kept IDs under that signature.
        sig = (
            str(user.id), status, len(jobs), hash(tuple(j.id for j in jobs)),
            cfg.updated_at, getattr(prof, "updated_at", None),
        )
        cached = _CFG_FILTER_CACHE.get(str(user.id))
        if cached and cached[0] == sig:
            kept_ids = cached[1]
        else:
            desc_by_id = (
                {j.id: getattr(j, "description", None) for j in jobs}
                if need_description
                else {}
            )

            def _filter_by_cfg(items):
                kept = set()
                for j in items:
                    # allow_network=False: never geocode job places while the user
                    # waits (12 s after a restart); see location_matcher's cache note.
                    if (cfg.location or cfg.remote_only) and not location_matches_config(
                        j.location, cfg.location, remote_only=bool(cfg.remote_only),
                        allow_network=False,
                    )[0]:
                        continue
                    if cfg.experience_levels and not _check_experience_level(
                        j.experience_years, cfg, j.job_title or ""
                    )[0]:
                        continue
                    desc_text = desc_by_id.get(j.id) or j.description_snippet or ""
                    if not _check_degree_eligibility(j.job_title or "", desc_text, user_deg_rank)[0]:
                        continue
                    kept.add(j.id)
                return kept
            kept_ids = await asyncio.to_thread(_filter_by_cfg, jobs)
            _CFG_FILTER_CACHE[str(user.id)] = (sig, kept_ids)
            if len(_CFG_FILTER_CACHE) > 500:
                _CFG_FILTER_CACHE.pop(next(iter(_CFG_FILTER_CACHE)))
        jobs = [j for j in jobs if j.id in kept_ids]

    return jobs, cfg


async def _recover_stale_applying(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Reset jobs stuck in 'applying' for >10 min (worker restart/crash) back to 'failed'."""
    from datetime import timedelta
    from sqlalchemy import or_, update
    cutoff = datetime.utcnow() - timedelta(minutes=10)
    res = await db.execute(
        update(QueuedJob)
        .where(
            QueuedJob.user_id == user_id,
            QueuedJob.status == "applying",
            or_(QueuedJob.processed_at.is_(None), QueuedJob.processed_at < cutoff),
        )
        .values(
            status="failed",
            error_message="Timed out in worker (restart/redeploy) — click Retry",
        )
    )
    if res.rowcount:
        await db.commit()


@router.get("/queue", response_model=list[QueuedJobResponse])
async def list_queue(
    status: str | None = None,
    limit: int = 50,
    include_pending: bool = False,
    match_config_location: bool = False,
    slim: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns the job queue. The Chrome extension polls this to find jobs to apply to.

    pending_enrichment jobs (ETL in-progress) are hidden by default so the user only
    sees jobs that have passed full config matching. Pass include_pending=true to see them.
    slim=true leaves out the full description (the dashboard uses /queue/page instead).
    """
    await _recover_stale_applying(db, current_user.id)
    jobs, _ = await _load_queue_rows(
        db, current_user, status, include_pending, match_config_location, limit=limit,
        need_description=not slim,
    )
    out = [_job_to_response(j, with_description=not slim) for j in jobs]
    return out


# ── /queue/page: server-side filter, sort and paging for the dashboard ──────

_CONFIG_LEVEL_MAP: dict[str, set[str]] = {
    # Mirrors CONFIG_LEVEL_MAP in frontend/src/lib/jobFilters.ts
    "entry": {"intern", "junior"},
    "junior": {"junior", "intern"},
    "internship": {"intern"},
    "mid": {"mid"},
    "associate": {"junior", "mid"},
    "senior": {"senior"},
    "lead": {"lead", "principal", "director", "manager"},
    "exec": {"director"},
}


def _job_level(j: QueuedJob) -> str:
    """
    Level shown for a job: a level the title states outright ("Senior …") first,
    then the stored level, then the years range, then other title words.
    The title check comes before the stored value because jobs saved before the
    resolve_level fix carry "junior" for senior titles with a "2-6 years" range.
    """
    from app.worker.job_filters import EXPLICIT_TITLE_LEVELS, detect_level, experience_to_level

    stated = detect_level(j.job_title or "")
    if stated in EXPLICIT_TITLE_LEVELS:
        return stated
    if j.job_level:
        return j.job_level
    if j.experience_years:
        lvl = experience_to_level(j.experience_years)
        if lvl != "other":
            return lvl
    return detect_level(j.job_title or "")


def _job_type(j: QueuedJob) -> str:
    import re as _re

    if j.job_type:
        return j.job_type
    t = (j.job_title or "").lower()
    if _re.search(r"\b(intern|internship|trainee|apprentice)\b", t):
        return "internship"
    if _re.search(r"\b(contract|contractor|freelance)\b", t):
        return "contract"
    if _re.search(r"\bpart.?time\b", t):
        return "part-time"
    return "full-time"


def _primary_city(loc: str | None) -> str:
    if not loc:
        return ""
    if "remote" in loc.lower():
        return "Remote"
    return loc.split(",")[0].strip()


def _salary_num(sal: str | None) -> float:
    import re as _re

    if not sal or _re.search(r"not\s+disclosed|n\.?a\.?|confidential", sal, _re.I):
        return -1
    m = _re.search(r"[\d.]+", sal.replace(",", ""))
    if not m:
        return -1
    try:
        n = float(m.group(0))
    except ValueError:
        return -1
    return n * 1000 if "lpa" in sal.lower() else n


class QueuePageResponse(BaseModel):
    items: list[QueuedJobResponse]
    total: int
    offset: int
    limit: int
    facets: dict


@router.get("/queue/page", response_model=QueuePageResponse)
async def queue_page(
    status: str = "queued",
    match_config_location: bool = True,
    q: str = "",
    source: str = "",
    location: str = "",
    verdict: str = "",
    level: str = "__config__",
    order: str = "best",
    offset: int = 0,
    limit: int = 20,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    One page of jobs for the dashboard.

    WHY: the dashboard used to download up to 500 full rows (2.5–4.7 MB with
    descriptions) on every load and filter them in the browser. This endpoint
    filters, sorts and pages on the server and returns slim rows (no full
    description), the total, and the facet values for the filter dropdowns.

    order: best (priority, then newest) | newest | score (AI match) | salary
    level: "__config__" (levels from the search config) | "" (all) | a level name
    status: a job status, or "" for every status except pending_enrichment
    """
    from app.services.cache import user_cache_get, user_cache_set
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    uid = str(current_user.id)
    cache_sub = f"{status}:{match_config_location}:{q}:{source}:{location}:{verdict}:{level}:{order}:{offset}:{limit}"
    cached = await user_cache_get(uid, "queue_page", cache_sub)
    if cached is not None:
        return cached

    status_arg = status or None
    base_sub = f"{status}:{match_config_location}"
    base = await user_cache_get(uid, "queue_base", base_sub)
    if base is None:
        jobs, cfg = await _load_queue_rows(
            db,
            current_user,
            status_arg,
            False,
            match_config_location and status == "queued",
            limit=800,
        )

        # Facets come from the full set, so dropdowns do not shrink as you filter.
        levels_by_id = {j.id: _job_level(j) for j in jobs}
        facets = {
            "sources": sorted({j.source for j in jobs if j.source}),
            "locations": sorted({c for c in (_primary_city(j.location) for j in jobs) if c}),
            "levels": sorted(set(levels_by_id.values())),
            "unscored": sum(1 for j in jobs if j.match_score is None),
        }

        cfg_levels = list(cfg.experience_levels or []) if cfg else []
        cfg_types = list(cfg.job_types or []) if cfg else []
        base_items = []
        for j in jobs:
            item_dict = _job_to_response(j, with_description=False).model_dump()
            item_dict["level"] = levels_by_id[j.id]
            item_dict["priority_score"] = j.priority_score
            item_dict["_job_type"] = _job_type(j)
            item_dict["_primary_city"] = _primary_city(j.location)
            item_dict["_fresh_ts"] = _freshness(j).timestamp()
            item_dict["_salary_num"] = _salary_num(j.salary_text)
            item_dict["_hay"] = " ".join([
                j.job_title or "", j.company_name or "", j.location or "",
                " ".join(j.skills or []),
            ]).lower()
            base_items.append(item_dict)

        base = {
            "items": base_items,
            "facets": facets,
            "cfg_levels": cfg_levels,
            "cfg_types": cfg_types,
        }
        await user_cache_set(uid, "queue_base", base, ttl_sec=90, subkey=base_sub)

    facets = base["facets"]
    allowed_levels: set[str] | None = None
    if level == "__config__":
        cfg_levels = base["cfg_levels"]
        if cfg_levels:
            allowed_levels = set().union(*(_CONFIG_LEVEL_MAP.get(l, {l}) for l in cfg_levels))
    cfg_types = set(base["cfg_types"])
    needle = q.strip().lower()

    def keep(item: dict) -> bool:
        lvl = item["level"]
        if level == "__config__":
            if allowed_levels and lvl != "other" and lvl not in allowed_levels:
                return False
        elif level and lvl != level:
            return False
        if cfg_types and item["_job_type"] not in cfg_types:
            return False
        if source and (item.get("source") or "") != source:
            return False
        if location and item["_primary_city"] != location:
            return False
        if verdict and item.get("match_verdict") != verdict:
            return False
        if needle and needle not in item["_hay"]:
            return False
        return True

    filtered = [it for it in base["items"] if keep(it)]

    if order == "newest":
        filtered.sort(key=lambda it: it["_fresh_ts"], reverse=True)
    elif order == "score":
        filtered.sort(
            key=lambda it: (it.get("match_score") is not None, it.get("match_score") or 0, it["_fresh_ts"]),
            reverse=True,
        )
    elif order == "salary":
        filtered.sort(key=lambda it: (it["_salary_num"], it["_fresh_ts"]), reverse=True)
    # "best": already priority_score DESC, COALESCE(posted_at, queued_at) DESC from SQL

    page_items = [
        QueuedJobResponse(**{k: v for k, v in it.items() if not k.startswith("_")})
        for it in filtered[offset: offset + limit]
    ]
    resp = QueuePageResponse(items=page_items, total=len(filtered), offset=offset, limit=limit, facets=facets)
    await user_cache_set(uid, "queue_page", resp.model_dump(), ttl_sec=90, subkey=cache_sub)
    return resp


class QueueStatusSyncRequest(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=200)


@router.post("/queue/statuses", status_code=200)
async def sync_queue_statuses(
    body: QueueStatusSyncRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Lightweight status-only sync for already-cached job IDs."""
    parsed_ids: list[uuid.UUID] = []
    for raw in body.ids[:200]:
        try:
            parsed_ids.append(uuid.UUID(raw))
        except (ValueError, TypeError):
            continue
    if not parsed_ids:
        return {"statuses": {}}

    rows = (
        await db.execute(
            select(
                QueuedJob.id,
                QueuedJob.status,
                QueuedJob.error_message,
                QueuedJob.match_score,
                QueuedJob.match_verdict,
                QueuedJob.match_reason,
            )
            .where(QueuedJob.user_id == current_user.id)
            .where(QueuedJob.id.in_(parsed_ids))
        )
    ).all()
    return {
        "statuses": {
            str(r.id): {
                "status": r.status,
                "apply_step": None,
                "error_message": r.error_message,
                "match_score": r.match_score,
                "match_verdict": r.match_verdict,
                "match_reason": r.match_reason,
            }
            for r in rows
        }
    }


@router.post("/queue/bulk", status_code=200)
async def bulk_queue_jobs(
    body: BulkQueueRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Extension submits a batch of discovered jobs.

    Applies the same dedup + filter pipeline as the Celery worker so
    extension-found jobs and worker-found jobs never produce duplicates.
    """
    import uuid as _uuid
    from datetime import datetime as _dt
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from app.worker.job_filters import expand_keywords, infer_user_categories, is_garbage_title
    from app.worker.queue_utils import (
        build_seen_state_async, job_fingerprint, passes_search_filters,
    )

    cfg_result = await db.execute(
        select(JobSearchConfig).where(JobSearchConfig.user_id == current_user.id)
    )
    cfg = cfg_result.scalar_one_or_none()
    blacklist = {c.lower() for c in (cfg.company_blacklist or [])} if cfg else set()
    expanded_kw = expand_keywords([k.lower() for k in (cfg.keywords or [])]) if cfg else set()
    exp_levels = list(cfg.experience_levels or []) if cfg else []
    user_cats = infer_user_categories(expanded_kw)

    seen = await build_seen_state_async(db, current_user.id)

    added = 0
    skipped = 0
    for item in body.jobs:
        if not item.job_url:
            skipped += 1
            continue
        if is_garbage_title(item.job_title or ""):
            skipped += 1
            continue
        if not passes_search_filters(
            item.job_title, item.company_name, blacklist, expanded_kw, exp_levels, user_cats
        ):
            skipped += 1
            continue
        if (
            seen.is_url_seen(item.job_url)
            or seen.is_fingerprint_seen(item.job_title or "", item.company_name or "", item.location or "")
            or seen.is_title_dup(item.job_title, item.company_name)
        ):
            skipped += 1
            continue

        result = await db.execute(
            pg_insert(QueuedJob.__table__).values(
                id=_uuid.uuid4(),
                user_id=current_user.id,
                job_url=item.job_url,
                job_title=item.job_title,
                company_name=item.company_name,
                location=item.location,
                salary_text=item.salary_text,
                description_snippet=item.description_snippet,
                easy_apply=item.easy_apply,
                source=item.source,
                job_fingerprint=job_fingerprint(
                    item.job_title or "", item.company_name or "", item.location or ""
                ),
                status="queued",
                enrich_status="done",  # extension already visited the page in the browser
                queued_at=_dt.utcnow(),
            ).on_conflict_do_nothing(index_elements=["user_id", "job_url"])
        )
        seen.add(item.job_url, item.job_title or "", item.company_name or "", item.location or "")
        if result.rowcount:
            added += 1
        else:
            skipped += 1

    await db.commit()
    return {"added": added, "skipped": skipped}


async def _compute_queue_stats(current_user: User, db: AsyncSession) -> QueueStats:
    from app.services.cache import user_cache_get, user_cache_set
    uid = str(current_user.id)
    cached = await user_cache_get(uid, "queue_stats")
    if cached is not None:
        return QueueStats(**cached)

    async def _fetch_counts() -> dict[str, int]:
        rows = (
            await db.execute(
                select(QueuedJob.status, func.count())
                .where(QueuedJob.user_id == current_user.id)
                .group_by(QueuedJob.status)
            )
        ).all()
        c: dict[str, int] = {
            "queued": 0, "applying": 0, "done": 0,
            "failed": 0, "skipped": 0, "paused": 0, "pending_enrichment": 0,
        }
        for st, n in rows:
            if st in c:
                c[st] = n
        return c

    counts = await _fetch_counts()
    if counts["applying"] > 0:
        await _recover_stale_applying(db, current_user.id)
        counts = await _fetch_counts()

    total = sum(counts.values())
    resp = QueueStats(total=total, **counts)
    await user_cache_set(uid, "queue_stats", resp.model_dump(), ttl_sec=45)
    return resp


@router.get("/queue/stats", response_model=QueueStats)
async def queue_stats(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _compute_queue_stats(current_user, db)


@router.get("/queue/{job_id}", response_model=QueuedJobResponse)
async def get_queued_job(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """One job with its full description — loaded only when the UI needs it."""
    job = await _get_job(job_id, current_user.id, db)
    r = _job_to_response(job)
    r.level = _job_level(job)
    r.priority_score = job.priority_score
    return r


@router.get("/blocked-fields")
async def get_blocked_fields(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns all unique field questions blocking paused jobs.
    Displayed in the dashboard so the user can add Q&A pairs to unblock them.
    """
    from app.services.cache import user_cache_get, user_cache_set
    uid = str(current_user.id)
    cached = await user_cache_get(uid, "blocked_fields")
    if cached is not None:
        return cached

    result = await db.execute(
        select(QueuedJob)
        .options(load_only(QueuedJob.id, QueuedJob.blocked_fields))
        .where(
            QueuedJob.user_id == current_user.id,
            QueuedJob.status == "paused",
            QueuedJob.blocked_fields.isnot(None),
        )
    )
    paused = result.scalars().all()

    from app.models.profile import QAPair, UserProfile
    from app.agent.orchestrator import _try_profile, _try_qa
    from app.services.qa_dedup import canonical_intent, questions_equivalent

    prof = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == current_user.id))
    ).scalar_one_or_none()
    qa_pairs = (
        (await db.execute(select(QAPair).where(QAPair.profile_id == prof.id))).scalars().all()
        if prof
        else []
    )

    def _infer_hints(q_text: str, ftype: str, opts: list[str], suggested: str) -> tuple[str, list[str], str]:
        ql = q_text.lower()
        out_opts = list(opts)
        out_sugg = suggested
        out_type = ftype
        if not out_opts:
            if any(k in ql for k in ("arbitration", "agreement", "acknowledge", "consent", "terms", "policy", "collaborating with ai", "discover what makes us")):
                out_opts = ["Yes", "No"]
                if out_type == "text":
                    out_type = "radio"
            elif "programming language" in ql:
                out_opts = ["Python", "JavaScript", "TypeScript", "Java", "C++", "Go"]
                if out_type == "text":
                    out_type = "dropdown"
        if not out_sugg and prof:
            if any(k in ql for k in ("learn more about you", "linkedin", "website", "portfolio", "profile")):
                out_sugg = prof.linkedin_url or prof.github_url or ""
            elif "github" in ql:
                out_sugg = prof.github_url or ""
            elif "earliest" in ql or "start working" in ql or "notice" in ql:
                out_sugg = "Immediately"
            elif "deadline" in ql or "timeline" in ql:
                out_sugg = "None"
        return out_type, out_opts, out_sugg

    _NON_QUESTION_ERRORS = frozenset({
        "could not load application page",
        "request timed out",
        "extension error",
    })
    by_q: dict[str, dict] = {}
    unresolved_job_ids: set = set()
    for job in paused:
        seen_intents_in_job: set[str] = set()
        for raw_field in (job.blocked_fields or []):
            if isinstance(raw_field, dict):
                q_text = str(raw_field.get("question") or raw_field.get("label") or "").strip()
                ftype = str(raw_field.get("field_type") or "text")
                opts = [str(o) for o in (raw_field.get("options") or []) if str(o).strip()]
                is_req = bool(raw_field.get("required")) or q_text.rstrip().endswith("*")
                sugg = str(raw_field.get("suggested_answer") or "").strip()
            else:
                q_text = str(raw_field).strip()
                ftype, opts, is_req, sugg = "text", [], q_text.rstrip().endswith("*"), ""

            if not q_text or q_text.lower() in _NON_QUESTION_ERRORS:
                continue

            # Skip questions already answered by the user's Profile or saved Q&A
            prof_ans = _try_profile(q_text, prof, current_user.email)
            if prof_ans and prof_ans.confidence >= 0.75:
                continue
            qa_ans = _try_qa(q_text, qa_pairs)
            if qa_ans and qa_ans.confidence >= 0.75:
                continue

            unresolved_job_ids.add(job.id)
            ftype, opts, sugg = _infer_hints(q_text, ftype, opts, sugg)
            group_key = canonical_intent(q_text) or q_text.lower()
            matched_key = next(
                (k for k, existing in by_q.items() if k == group_key or questions_equivalent(existing["question"], q_text)),
                None,
            )
            if matched_key is None:
                by_q[group_key] = {
                    "question": q_text,
                    "job_count": 1,
                    "field_type": ftype,
                    "options": opts,
                    "required": is_req,
                    "suggested_answer": sugg,
                }
                seen_intents_in_job.add(group_key)
            else:
                if matched_key not in seen_intents_in_job:
                    by_q[matched_key]["job_count"] += 1
                    seen_intents_in_job.add(matched_key)
                if opts and not by_q[matched_key]["options"]:
                    by_q[matched_key]["options"] = opts
                if sugg and not by_q[matched_key]["suggested_answer"]:
                    by_q[matched_key]["suggested_answer"] = sugg

    payload = {"blocked_questions": list(by_q.values()), "paused_job_count": len(unresolved_job_ids)}
    await user_cache_set(uid, "blocked_fields", payload, ttl_sec=60)
    return payload


class DashboardSummaryResponse(BaseModel):
    applications: list[dict]
    stats: QueueStats
    blocked_questions_count: int
    paused_job_count: int
    auto_pilot_enabled: bool


@router.get("/dashboard", response_model=DashboardSummaryResponse)
async def get_dashboard_summary(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Single-round-trip summary for the Today / Home dashboard."""
    from app.models.application import Application
    from app.api.routes.history import _slim as _slim_application
    from app.services.cache import user_cache_get, user_cache_set

    uid = str(current_user.id)
    cached = await user_cache_get(uid, "dashboard")
    if cached is not None:
        return cached

    apps = (
        await db.execute(
            select(Application)
            .where(Application.user_id == current_user.id)
            .order_by(desc(Application.created_at))
            .limit(100)
            .options(defer(Application.ai_answers))
        )
    ).scalars().all()

    stats = await _compute_queue_stats(current_user, db)

    if stats.paused > 0:
        blocked = await get_blocked_fields(current_user=current_user, db=db)
        blocked_count = len(blocked.get("blocked_questions") or [])
        paused_count = int(blocked.get("paused_job_count") or 0)
    else:
        blocked_count = 0
        paused_count = 0

    autopilot = (
        await db.execute(
            select(JobSearchConfig.auto_pilot_enabled).where(
                JobSearchConfig.user_id == current_user.id
            )
        )
    ).scalar_one_or_none()

    payload = {
        "applications": [_slim_application(a) for a in apps],
        "stats": stats.model_dump(),
        "blocked_questions_count": blocked_count,
        "paused_job_count": paused_count,
        "auto_pilot_enabled": bool(autopilot),
    }
    await user_cache_set(uid, "dashboard", payload, ttl_sec=45)
    return payload


class ResolveBlockedFieldBody(BaseModel):
    question: str


@router.post("/blocked-fields/resolve")
async def resolve_blocked_field(
    body: ResolveBlockedFieldBody,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Remove an answered question from paused jobs' blocked_fields.
    Jobs whose blocked_fields become empty are moved back to 'queued'.
    """
    from app.services.qa_dedup import questions_equivalent

    target = body.question.strip()
    if not target:
        return {"resolved_jobs": 0, "unblocked_jobs": 0, "unblocked_job_ids": []}

    result = await db.execute(
        select(QueuedJob)
        .options(load_only(QueuedJob.id, QueuedJob.blocked_fields))
        .where(
            QueuedJob.user_id == current_user.id,
            QueuedJob.status == "paused",
            QueuedJob.blocked_fields.isnot(None),
        )
    )
    paused = result.scalars().all()
    resolved_jobs = 0
    unblocked_jobs = 0
    unblocked_job_ids: list[str] = []
    for job in paused:
        fields = list(job.blocked_fields or [])
        remaining = [
            f for f in fields
            if not questions_equivalent(
                str((f.get("question") or f.get("label")) if isinstance(f, dict) else (f or "")).strip(),
                target,
            )
        ]
        if len(remaining) == len(fields):
            continue
        resolved_jobs += 1
        if remaining:
            job.blocked_fields = remaining
        else:
            job.blocked_fields = None
            job.status = "queued"
            job.error_message = None
            unblocked_jobs += 1
            unblocked_job_ids.append(str(job.id))

    if resolved_jobs:
        await db.commit()
        from app.services.cache import invalidate_user_cache
        await invalidate_user_cache(str(current_user.id))
    return {
        "resolved_jobs": resolved_jobs,
        "unblocked_jobs": unblocked_jobs,
        "unblocked_job_ids": unblocked_job_ids,
    }


@router.post("/queue/{job_id}/applying")
async def mark_job_applying(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Called by the extension auto-pilot just before it opens a job tab."""
    job = await _get_job(job_id, current_user.id, db)
    if job.status == "queued":
        # Stamps the claim time — the worker sweeper requeues 'applying' jobs
        # stranded over an hour (extension crashed / tab killed mid-apply).
        mark_claimed(job)
        await db.commit()
    return {"status": job.status, "id": job_id}


@router.post("/queue/{job_id}/done")
async def mark_job_done(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Called by the Chrome extension after it successfully submits a job application."""
    job = await _get_job(job_id, current_user.id, db)
    already_done = job.status == "done"
    job.status = "done"
    job.processed_at = datetime.utcnow()
    if not already_done:
        # Atomic increment with the day reset in the same UPDATE — two tabs that
        # call /done at the same time both count, and a NULL reset date is safe.
        await db.execute(consume_slot_stmt(current_user.id))
    await db.commit()
    return {"status": "done", "id": job_id}


@router.post("/queue/{job_id}/failed")
async def mark_job_failed(
    job_id: str,
    reason: str = "Unknown error",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    job = await _get_job(job_id, current_user.id, db)
    job.status = "failed"
    job.error_message = reason
    job.processed_at = datetime.utcnow()
    await db.commit()
    return {"status": "failed", "id": job_id}


@router.post("/queue/{job_id}/skipped")
async def mark_job_skipped(
    job_id: str,
    reason: str = "Skipped by user",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Deliberate user skip from the copilot review banner. Distinct from /failed:
    a skip is a choice, not an error — keeps the history dashboard honest.
    """
    job = await _get_job(job_id, current_user.id, db)
    job.status = "skipped"
    job.error_message = reason
    job.processed_at = datetime.utcnow()
    await db.commit()
    return {"status": "skipped", "id": job_id}


@router.post("/queue/{job_id}/paused")
async def mark_job_paused(
    job_id: str,
    body: PauseJobRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Called by the extension auto-pilot when one or more required fields could not
    be answered. Stores the blocking field labels so the user can add Q&A answers.
    The job stays paused until the user answers the questions and retries.
    """
    job = await _get_job(job_id, current_user.id, db)
    job.status = "paused"
    job.blocked_fields = body.blocked_fields
    job.error_message = body.error_message
    job.processed_at = datetime.utcnow()
    await db.commit()
    return {"status": "paused", "id": job_id, "blocked_fields": body.blocked_fields}


@router.post("/queue/{job_id}/retry")
async def retry_paused_job(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Move a paused or failed job back to 'queued' so the auto-pilot will try again.
    """
    job = await _get_job(job_id, current_user.id, db)
    if job.status not in ("paused", "failed"):
        raise HTTPException(status_code=400, detail="Only paused or failed jobs can be retried.")
    job.status = "queued"
    job.blocked_fields = None
    job.error_message = None
    job.processed_at = None
    await db.commit()
    return {"status": "queued", "id": job_id}


class BulkAutoApplyRequest(BaseModel):
    ids: list[str]


async def _remaining_apply_slots(user: User, db: AsyncSession) -> int:
    """Planning read of today's free apply slots (the task reserves atomically)."""
    cfg = (
        await db.execute(select(JobSearchConfig).where(JobSearchConfig.user_id == user.id))
    ).scalar_one_or_none()
    max_daily = cfg.max_daily_applies if cfg else DEFAULT_MAX_DAILY
    return remaining_slots(user.daily_apply_count, user.last_apply_reset, max_daily)


@router.post("/queue/{job_id}/auto-apply")
async def trigger_cloud_auto_apply(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger server-side headless AI Auto-Apply for a queued job.
    Works from mobile or desktop without the Chrome extension.
    """
    job = await _get_job(job_id, current_user.id, db)
    stale_applying = (
        job.status == "applying"
        and job.processed_at is not None
        and (datetime.utcnow() - job.processed_at).total_seconds() > 300
    )
    if job.status not in ("queued", "paused", "failed") and not stale_applying:
        raise HTTPException(status_code=400, detail=f"Job is already '{job.status}'.")

    if await _remaining_apply_slots(current_user, db) <= 0:
        raise HTTPException(
            status_code=429,
            detail="Daily apply limit reached. The job stays queued for the next run.",
        )

    mark_claimed(job)
    await db.commit()
    from app.services.cache import invalidate_user_cache
    await invalidate_user_cache(str(current_user.id))
    task = _send("cloud_auto_apply_task", str(job.id), str(current_user.id))
    return {"status": "applying", "id": job_id, "task_id": task.id}


@router.post("/queue/auto-apply-bulk")
async def trigger_cloud_auto_apply_bulk(
    body: BulkAutoApplyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Trigger server-side headless AI Auto-Apply for multiple selected jobs."""

    parsed_ids: list[uuid.UUID] = []
    for raw in body.ids[:25]:
        try:
            parsed_ids.append(uuid.UUID(raw))
        except ValueError:
            pass
    if not parsed_ids:
        raise HTTPException(status_code=400, detail="No valid job IDs provided.")

    res = await db.execute(
        select(QueuedJob).where(
            QueuedJob.user_id == current_user.id,
            QueuedJob.id.in_(parsed_ids),
            QueuedJob.status.in_(["queued", "paused", "failed"]),
        )
    )
    jobs = res.scalars().all()
    # Keep the caller's selection order, then send only as many jobs as there
    # are slots left today. Each task still reserves its slot atomically; this
    # cap only stops us from claiming jobs that would be turned away.
    order = {jid: i for i, jid in enumerate(parsed_ids)}
    jobs = sorted(jobs, key=lambda j: order.get(j.id, len(order)))
    remaining = await _remaining_apply_slots(current_user, db)
    dispatched: list[str] = []
    for job in jobs[:remaining]:
        mark_claimed(job)
        dispatched.append(str(job.id))
    deferred = [str(j.id) for j in jobs[remaining:]]
    await db.commit()
    from app.services.cache import invalidate_user_cache
    await invalidate_user_cache(str(current_user.id))

    for jid in dispatched:
        _send("cloud_auto_apply_task", jid, str(current_user.id))

    return {
        "dispatched": len(dispatched),
        "ids": dispatched,
        "deferred": len(deferred),
        "deferred_ids": deferred,
        "remaining_today": max(0, remaining - len(dispatched)),
    }


@router.post("/queue/{job_id}/tailor-resume")
async def tailor_resume_for_queued_job(
    job_id: str,
    save_to_library: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a job-specific tailored resume from the user's base/best resume for
    this queued job's description. Optionally saves it to SavedResumes.
    """
    from app.models.profile import UserProfile, SavedResume, LLMSettings
    from app.services.resume_tailor import pick_source_resume, tailor_resume_for_job

    job = await _get_job(job_id, current_user.id, db)
    pres = await db.execute(select(UserProfile).where(UserProfile.user_id == current_user.id))
    profile = pres.scalar_one_or_none()
    overleaf_tex = ((profile.structured_data or {}).get("overleaf_template") or "") if profile else ""
    if not profile or (not (profile.resume_text or "").strip() and not overleaf_tex.strip()):
        raise HTTPException(status_code=400, detail="Upload your base resume or Overleaf .tex template in My Resume first.")

    sres = await db.execute(select(SavedResume).where(SavedResume.profile_id == profile.id))
    saved_resumes = sres.scalars().all()

    job_desc = job.description or job.description_snippet or ""
    base_text = profile.resume_text or ""
    if overleaf_tex.strip():
        # The uploaded template is the resume to edit: its plain text is the source.
        chosen_text = ""
        chosen_label = (profile.structured_data or {}).get("overleaf_filename") or "Overleaf Template"
    elif base_text or saved_resumes:
        # Pick the source only. Tailoring happens once, below (this used to
        # tailor twice: inside select_best_resume_for_apply and again here).
        chosen_text, chosen_label, _ = pick_source_resume(
            saved_resumes=saved_resumes,
            base_resume_text=base_text,
            resume_mode=getattr(profile, "resume_mode", "auto_select"),
            job_title=job.job_title or "",
            job_description=job_desc,
        )
        chosen_text = chosen_text or base_text
    else:
        chosen_text, chosen_label = "", "Profile Resume"

    cfg = (
        await db.execute(select(JobSearchConfig).where(JobSearchConfig.user_id == current_user.id))
    ).scalar_one_or_none()
    llm_cfg = (
        await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    ).scalar_one_or_none()

    tailored = await tailor_resume_for_job(
        chosen_text,
        job_title=job.job_title or "",
        company_name=job.company_name or "",
        job_description=job_desc,
        overleaf_tex=overleaf_tex or None,
        search_keywords=list(cfg.keywords or []) if cfg else [],
        llm_settings=llm_cfg,
        profile_meta={
            "full_name": profile.full_name or "",
            "email": current_user.email or "",
            "phone": profile.phone or "",
            "location": profile.location or "",
            "linkedin_url": profile.linkedin_url or "",
            "github_url": profile.github_url or "",
        },
    )

    saved_id: str | None = None
    if save_to_library and tailored["tailored_text"]:
        label = f"{(job.job_title or 'Role')[:50]} — {(job.company_name or 'Company')[:30]}".strip(" —")
        new_sr = SavedResume(
            profile_id=profile.id,
            label=label,
            target_role=job.job_title,
            resume_text=tailored["tailored_text"],
            structured_data={"overleaf_tex": tailored["tailored_tex"]} if tailored.get("tailored_tex") else None,
            is_default=False,
        )
        db.add(new_sr)
        await db.commit()
        await db.refresh(new_sr)
        saved_id = str(new_sr.id)

    return {
        "job_id": job_id,
        "selected_source": chosen_label,
        "before_score": tailored["before_score"],
        "after_score": tailored["after_score"],
        "matched_keywords": tailored["matched_keywords"],
        "missing_keywords": tailored.get("missing_keywords", []),
        "used_ai": tailored["used_ai"],
        "used_overleaf_template": tailored.get("used_overleaf_template", False),
        "tailored_text": tailored["tailored_text"],
        "tailored_tex": tailored.get("tailored_tex", ""),
        "saved_resume_id": saved_id,
        # Job skills the candidate has, in the order the resume now leads with.
        "target_keywords": tailored.get("target_keywords", []),
        # Skills taken out of the Skills section (not needed for this job / filler).
        "removed_skills": tailored.get("removed_skills", []),
        # Skills or numbers the AI tried to add that the source resume does not support.
        "blocked_terms": tailored.get("blocked_terms", []),
    }


class TailorPdfRequest(BaseModel):
    tex_source: str | None = None
    plain_text: str | None = None


@router.post("/queue/{job_id}/tailor-resume/pdf")
async def export_tailored_resume_pdf(
    job_id: str,
    body: TailorPdfRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Compile tailored Overleaf .tex or plain text into a downloadable ATS-ready PDF."""
    import re as _re
    from fastapi.responses import Response
    from app.services.tex_pdf import compile_tex_or_text_to_pdf

    job = await _get_job(job_id, current_user.id, db)
    if not (body.tex_source or "").strip() and not (body.plain_text or "").strip():
        raise HTTPException(status_code=400, detail="Provide tex_source or plain_text to generate PDF.")

    pdf_bytes = await compile_tex_or_text_to_pdf(body.tex_source, body.plain_text)
    slug = _re.sub(r"[^a-zA-Z0-9_-]+", "_", f"{job.company_name or 'resume'}_{job.job_title or 'tailored'}").strip("_")[:60]
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{slug or "tailored_resume"}.pdf"'},
    )


@router.delete("/queue/clear")
async def clear_queue(
    status: str = "done",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete completed/failed/skipped jobs from the queue to keep it clean."""
    allowed = {"done", "failed", "skipped", "paused"}
    if status not in allowed:
        raise HTTPException(status_code=400, detail=f"Can only clear: {allowed}")
    await db.execute(
        delete(QueuedJob).where(
            QueuedJob.user_id == current_user.id,
            QueuedJob.status == status,
        )
    )
    await db.commit()
    return {"cleared": status}


@router.delete("/queue/all")
async def clear_all_queue(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete every job in the queue regardless of status."""
    result = await db.execute(
        delete(QueuedJob).where(QueuedJob.user_id == current_user.id)
    )
    await db.commit()
    return {"deleted": result.rowcount}


@router.delete("/queue/{job_id}")
async def delete_job(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a single job from the queue regardless of status."""
    job = await _get_job(job_id, current_user.id, db)
    await db.delete(job)
    await db.commit()
    return {"deleted": job_id}


class BulkDeleteRequest(BaseModel):
    ids: list[str]


@router.delete("/queue")
async def bulk_delete_jobs(
    body: BulkDeleteRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete multiple jobs by ID regardless of status."""
    import uuid as _uuid
    parsed = []
    for raw in body.ids:
        try:
            parsed.append(_uuid.UUID(raw))
        except ValueError:
            pass
    result = await db.execute(
        delete(QueuedJob).where(
            QueuedJob.user_id == current_user.id,
            QueuedJob.id.in_(parsed),
        )
    )
    await db.commit()
    return {"deleted": result.rowcount}


# ─── Manual trigger ───────────────────────────────────────────────────────────

@router.get("/search-status")
async def get_search_status(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return live background search & enrichment status for the current user."""
    import asyncio
    from app.services.search_flags import is_search_active

    async def _fetch_db():
        cfg_row = (
            await db.execute(select(JobSearchConfig).where(JobSearchConfig.user_id == current_user.id))
        ).scalar_one_or_none()
        count_rows = (
            await db.execute(
                select(QueuedJob.status, func.count(QueuedJob.id))
                .where(QueuedJob.user_id == current_user.id)
                .where(QueuedJob.status.in_(["queued", "pending_enrichment"]))
                .group_by(QueuedJob.status)
            )
        ).all()
        return cfg_row, count_rows

    (cfg, rows), searching = await asyncio.gather(
        _fetch_db(),
        asyncio.to_thread(is_search_active, str(current_user.id)),
    )
    counts = {status: cnt for status, cnt in rows}

    return {
        "searching": searching,
        "pending_enrichment": counts.get("pending_enrichment", 0),
        "queued": counts.get("queued", 0),
        "last_run_at": cfg.last_run_at.isoformat() if cfg and cfg.last_run_at else None,
        "platforms": (cfg.platforms or ["linkedin"]) if cfg else [],
        "enabled": bool(cfg.enabled) if cfg else False,
    }


def _send(task_name: str, *args, **kwargs):
    """
    Queue a worker task by name. Importing app.worker.tasks here loaded every
    scraper into the web process (slow first request, more memory on 512 MB).
    task_routes in celery_app still pick the right queue.
    """
    from app.worker.celery_app import celery_app
    return celery_app.send_task(f"app.worker.tasks.{task_name}", args=list(args), kwargs=kwargs)


SEARCH_COOLDOWN_MIN = 10
POST_SCAN_COOLDOWN_MIN = 30


def search_cooldown_minutes_left(last_run_at: datetime | None, now: datetime | None = None) -> int:
    """Minutes until a manual search is allowed again (0 = allowed now)."""
    if last_run_at is None:
        return 0
    now = now or datetime.utcnow()
    elapsed = (now - last_run_at).total_seconds()
    left = SEARCH_COOLDOWN_MIN * 60 - elapsed
    return 0 if left <= 0 else max(1, int(left // 60) + (1 if left % 60 else 0))


@router.post("/trigger")
async def trigger_search(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Manually fire a search across all configured platforms now."""
    result = await db.execute(
        select(JobSearchConfig).where(JobSearchConfig.user_id == current_user.id)
    )
    cfg = result.scalar_one_or_none()
    if not cfg:
        raise HTTPException(status_code=400, detail="No search config saved yet.")
    if not cfg.keywords:
        raise HTTPException(status_code=400, detail="Search config has no keywords.")

    from app.services.search_flags import mark_search_active, is_search_active

    # Do not scrape the same boards again and again. Found jobs are saved, so
    # a second search minutes later only adds load (and LinkedIn 429s).
    if is_search_active(str(current_user.id)):
        raise HTTPException(
            status_code=409,
            detail="A search is already running. New jobs show up here as they are found.",
        )
    wait_min = search_cooldown_minutes_left(cfg.last_run_at)
    if wait_min > 0:
        raise HTTPException(
            status_code=429,
            detail=(
                "JobBuddy searched a few minutes ago and saved what it found. "
                f"You can search again in {wait_min} min."
            ),
        )

    mark_search_active(str(current_user.id))
    task = _send("search_all_platforms_task", str(current_user.id))
    platforms = cfg.platforms or ["linkedin"]

    return {
        "task_id": task.id,
        "status": "queued",
        "platforms": platforms,
        "message": f"Searching {', '.join(p.title() for p in platforms)} — check /jobs/queue in a minute.",
    }


@router.post("/scan-careers")
async def scan_career_pages(
    category: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger scraping of configured career page URLs, optionally filtered by category.
    Uses AI/ATS APIs to extract job listings from career sites.
    """
    result = await db.execute(
        select(JobSearchConfig).where(JobSearchConfig.user_id == current_user.id)
    )
    cfg = result.scalar_one_or_none()
    if not cfg:
        raise HTTPException(status_code=400, detail="No search config saved yet.")
    urls = extract_career_page_urls(cfg.career_page_urls, category=category)
    if not urls:
        raise HTTPException(
            status_code=400,
            detail=f"No career page URLs configured for category '{category}'." if category else "No career page URLs configured. Add them in Search Config.",
        )
    if not cfg.keywords:
        raise HTTPException(status_code=400, detail="Add search keywords so we know which roles to look for.")

    task = _send("scan_career_pages_task", str(current_user.id), category=category)

    return {
        "task_id": task.id,
        "status": "queued",
        "category": category or "All",
        "urls": urls,
        "message": f"Scanning {len(urls)} career page(s){f' in {category}' if category else ''}. Check /jobs/queue in a moment.",
    }


@router.post("/scan-posts")
async def scan_post_sources(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger the ETL pipeline that searches LinkedIn posts and Google Forms
    for job openings. Also scrapes configured LinkedIn profiles and YouTube channels.

    Uses Google X-Ray search (past 24h) — finds posts and forms before they hit
    major job boards.
    """
    result = await db.execute(
        select(JobSearchConfig).where(JobSearchConfig.user_id == current_user.id)
    )
    cfg = result.scalar_one_or_none()
    if not cfg:
        raise HTTPException(status_code=400, detail="No search config saved yet.")
    if not cfg.keywords:
        raise HTTPException(status_code=400, detail="Add search keywords first.")

    # Each post scan spends ~10 SerpAPI calls per keyword: allow one per 30 min.
    from app.services.search_flags import redis_client as _redis_client
    cooldown_key = f"jobbuddy:posts_scanned:{current_user.id}"
    try:
        r = _redis_client()
        ttl = r.ttl(cooldown_key)
        if ttl and ttl > 0:
            raise HTTPException(
                status_code=429,
                detail=f"Posts were scanned recently. You can scan them again in {max(1, ttl // 60)} min.",
            )
        r.set(cooldown_key, "1", ex=POST_SCAN_COOLDOWN_MIN * 60)
    except HTTPException:
        raise
    except Exception:
        pass  # Redis down: do not block the scan
    task = _send("scan_post_sources_task", str(current_user.id))

    from app.models.profile import LLMSettings
    llm_res = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    llm_cfg = llm_res.scalar_one_or_none()
    has_serpapi = bool(llm_cfg and llm_cfg.encrypted_serpapi_key)
    has_li_cookie = bool(llm_cfg and llm_cfg.encrypted_linkedin_cookie)

    sources = []
    if cfg.linkedin_post_sources:
        auth_note = " (authenticated)" if has_li_cookie else " (unauthenticated — add LinkedIn cookie for better results)"
        sources += [f"LinkedIn Profile: {u.split('/in/')[-1].split('/')[0]}{auth_note}" for u in cfg.linkedin_post_sources]
    if cfg.youtube_sources:
        sources += [f"YouTube: {u}" for u in cfg.youtube_sources]
    if has_serpapi:
        sources += ["LinkedIn posts (X-Ray, 24h)", "Google Forms (past week)"]

    warnings = []
    if not has_serpapi:
        warnings.append(
            "SerpAPI key not configured — LinkedIn post X-Ray and Google Forms search are skipped. "
            "Get a free key at serpapi.com (100 searches/month) and add it in Search Config → Google Jobs."
        )
    if cfg.linkedin_post_sources and not has_li_cookie:
        warnings.append(
            "LinkedIn session cookie (li_at) not set — profile activity scraping uses Google X-Ray only. "
            "Add your li_at cookie in Settings → Search Config for authenticated scraping."
        )
    warning = " | ".join(warnings) if warnings else None

    return {
        "task_id": task.id,
        "status": "queued",
        "sources": sources,
        "message": f"Scanning {len(sources)} source(s) for job posts." if sources else "No sources to scan — add SerpAPI key or LinkedIn profiles.",
        "warning": warning,
        "serpapi_configured": has_serpapi,
    }


# ─── ATS scraper endpoint ─────────────────────────────────────────────────────

class AnalyzeATSRequest(BaseModel):
    url: str
    job_id: str | None = None   # optional — used to associate result with a queued job


class AnalyzeATSResponse(BaseModel):
    url: str
    page_title: str | None
    visible_text: str           # truncated to 6000 chars for LLM context
    form_fields: list[dict]
    rendered_with_playwright: bool


@router.post("/analyze-ats", response_model=AnalyzeATSResponse)
async def analyze_ats_page(
    body: AnalyzeATSRequest,
    current_user: User = Depends(get_current_user),
):
    """
    Scrape an external ATS page and return its visible text + form fields.

    Called by the Chrome extension when auto-pilot opens an external Apply URL.
    The extension sends the URL here; the backend renders it (using Playwright for
    JS-heavy SPAs like Workday/Greenhouse) and returns structured form fields so
    the AI can pre-compute answers before the content script fills the DOM.

    The visible_text is truncated to 6000 chars — enough context for the LLM
    without blowing the token budget.
    """
    import asyncio
    import re
    from app.services.scraper import fetch_page_async, extract_form_fields
    from bs4 import BeautifulSoup

    try:
        result = await fetch_page_async(body.url)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch ATS page: {exc}")

    if not result.ok:
        raise HTTPException(status_code=502, detail="ATS page could not be fetched")

    # Extract <title>
    soup = BeautifulSoup(result.html, "lxml")
    title_tag = soup.find("title")
    page_title = title_tag.get_text(strip=True) if title_tag else None

    form_fields = extract_form_fields(result.html)
    visible_text = result.visible_text[:6000]

    return AnalyzeATSResponse(
        url=body.url,
        page_title=page_title,
        visible_text=visible_text,
        form_fields=form_fields,
        rendered_with_playwright=result.used_playwright,
    )


# ─── Helpers ──────────────────────────────────────────────────────────────────

async def _get_job(job_id: str, user_id: uuid.UUID, db: AsyncSession) -> QueuedJob:
    try:
        parsed_id = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid job ID")
    result = await db.execute(
        select(QueuedJob).where(
            QueuedJob.id == parsed_id,
            QueuedJob.user_id == user_id,
        )
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Queued job not found")
    return job


def _normalize_blocked_fields(raw: list | None) -> list[str] | None:
    if not raw:
        return None
    out: list[str] = []
    for item in raw:
        if isinstance(item, dict):
            q = str(item.get("question") or item.get("label") or "").strip()
            if q:
                out.append(q)
        elif isinstance(item, str) and item.strip():
            out.append(item.strip())
    return out or None


def _job_to_response(j: QueuedJob, with_description: bool = True) -> QueuedJobResponse:
    return QueuedJobResponse(
        id=str(j.id),
        job_url=j.job_url,
        job_title=j.job_title,
        company_name=j.company_name,
        location=j.location,
        status=j.status,
        queued_at=j.queued_at.isoformat(),
        salary_text=j.salary_text,
        description_snippet=j.description_snippet,
        easy_apply=j.easy_apply if j.easy_apply is not None else True,
        source=j.source,
        blocked_fields=_normalize_blocked_fields(j.blocked_fields),
        error_message=j.error_message,
        match_score=j.match_score,
        match_reason=j.match_reason,
        match_verdict=j.match_verdict,
        skills=j.skills,
        experience_years=j.experience_years,
        job_level=j.job_level,
        job_type=j.job_type,
        description=j.description if with_description else None,
        enrich_status=j.enrich_status,
        posted_at=(lambda d: d.isoformat() if d else None)(getattr(j, "posted_at", None)),
    )


# ─── Match analysis ───────────────────────────────────────────────────────────

class MatchAnalysisResponse(BaseModel):
    score: int
    verdict: str       # "apply" | "maybe" | "skip"
    reason: str
    missing: list[str] = []


@router.post("/queue/{job_id}/match", response_model=MatchAnalysisResponse)
async def analyze_job_match(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Use the user's LLM to score how well this job fits their profile.
    Saves the result on the QueuedJob row for future display.
    """
    from app.models.profile import UserProfile, LLMSettings
    from app.services.job_match import MatchScoringError, score_job_match

    job = await _get_job(job_id, current_user.id, db)

    profile_res = await db.execute(
        select(UserProfile).where(UserProfile.user_id == current_user.id)
    )
    profile = profile_res.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=400, detail="Complete your profile first")

    llm_res = await db.execute(
        select(LLMSettings).where(LLMSettings.user_id == current_user.id)
    )
    llm_cfg = llm_res.scalar_one_or_none()
    if not llm_cfg or not llm_cfg.encrypted_api_key:
        raise HTTPException(status_code=400, detail="Configure an LLM API key in Settings first")

    try:
        result = await score_job_match(job, profile, llm_cfg)
    except MatchScoringError as exc:
        status = 400 if "API key" in str(exc) else 500
        raise HTTPException(status_code=status, detail=str(exc))
    score, verdict, reason, missing = result.score, result.verdict, result.reason, result.missing

    # Persist on the job row
    job.match_score = score
    job.match_reason = reason
    job.match_verdict = verdict
    await db.commit()

    return MatchAnalysisResponse(score=score, verdict=verdict, reason=reason, missing=missing)


@router.get("/pool/stats")
async def get_job_pool_stats(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return summary metrics for the shared internal job pool and pagination cursors."""
    from app.models.job_search import PooledJob, SearchCursor

    total_pooled = (await db.execute(select(func.count(PooledJob.id)))).scalar() or 0
    enriched_pooled = (
        await db.execute(
            select(func.count(PooledJob.id)).where(PooledJob.is_enriched == True)  # noqa: E712
        )
    ).scalar() or 0
    active_cursors = (await db.execute(select(func.count(SearchCursor.id)))).scalar() or 0
    return {
        "total_pooled_jobs": int(total_pooled),
        "enriched_jobs": int(enriched_pooled),
        "active_cursors": int(active_cursors),
    }
