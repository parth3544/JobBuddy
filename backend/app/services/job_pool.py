"""Shared internal job pool & search pagination cursor service.

Prevents redundant external scrapes when multiple users share similar search
configs, caches shared enrichment metadata across users, and tracks per-query
pagination cursors so subsequent searches explore deeper pages rather than
repeating page 1 endlessly.
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.job_search import PooledJob, QueuedJob, SearchCursor
from app.models.profile import UserProfile
from app.worker.queue_utils import (
    SeenState,
    build_seen_state,
    canonical_url,
    job_fingerprint,
)

logger = logging.getLogger(__name__)

DEFAULT_FRESHNESS_HOURS = 3
DEFAULT_MAX_PAGES = 5
POOL_RETENTION_DAYS = 30


def _get_field(item: Any, *names: str, default=None):
    for name in names:
        if isinstance(item, dict):
            if name in item and item[name] is not None:
                return item[name]
        else:
            val = getattr(item, name, None)
            if val is not None:
                return val
    return default


def _parse_posted_at(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt.replace(tzinfo=None)
        except ValueError:
            return None
    return None


def compute_search_signature(
    source: str,
    keywords: list[str],
    location: str | None = None,
    remote_only: bool = False,
    search_days: int = 7,
    extra_url: str | None = None,
) -> str:
    """Compute a deterministic 64-char SHA-256 signature for a search config/query."""
    norm_kws = sorted({k.strip().lower() for k in (keywords or []) if k and k.strip()})
    norm_loc = (location or "").strip().lower()
    norm_source = (source or "").strip().lower()
    norm_extra = canonical_url(extra_url.strip()) if extra_url else ""
    payload = json.dumps(
        {
            "source": norm_source,
            "keywords": norm_kws,
            "location": norm_loc,
            "remote_only": bool(remote_only),
            "search_days": int(search_days or 7),
            "extra_url": norm_extra,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def upsert_pooled_jobs(
    db: Session,
    listings: list[Any],
    source: str,
) -> tuple[int, list[PooledJob]]:
    """
    Insert or refresh scraped listings in the shared `pooled_jobs` table.
    Deduplicates within the batch and against existing rows by `canonical_url`.
    Preserves any existing `is_enriched=True` fields.
    Returns `(new_count, pooled_rows)`.
    """
    now = datetime.utcnow()
    deduped: list[tuple[str, Any]] = []
    seen_batch: set[str] = set()

    for item in listings or []:
        raw_url = (_get_field(item, "url", "job_url", default="") or "").strip()
        if not raw_url:
            continue
        canon = canonical_url(raw_url)[:1000]
        if canon in seen_batch:
            continue
        seen_batch.add(canon)
        deduped.append((canon, item))

    if not deduped:
        return 0, []

    canon_urls = [c for c, _ in deduped]
    existing_rows = (
        db.execute(select(PooledJob).where(PooledJob.canonical_url.in_(canon_urls)))
        .scalars()
        .all()
    )
    existing_by_canon = {row.canonical_url: row for row in existing_rows}

    new_count = 0
    result_rows: list[PooledJob] = []

    for canon, item in deduped:
        raw_url = (_get_field(item, "url", "job_url", default="") or "").strip()[:1000]
        title = (_get_field(item, "title", "job_title", default="") or "").strip()
        company = (_get_field(item, "company", "company_name", default="") or "").strip()
        location = (_get_field(item, "location", default="") or "").strip()
        salary = (_get_field(item, "salary", "salary_text", default="") or "").strip()[:255] or None
        snippet = (_get_field(item, "description", "description_snippet", default="") or "").strip()
        exp = (_get_field(item, "experience", "experience_years", default="") or "").strip()[:100] or None
        posted_at = _parse_posted_at(_get_field(item, "posted_at"))
        fp = job_fingerprint(title, company, location) if title else None
        from_ats = bool(_get_field(item, "from_ats", default=False))

        existing = existing_by_canon.get(canon)
        if existing is not None:
            existing.last_seen_at = now
            if posted_at and not existing.posted_at:
                existing.posted_at = posted_at
            if not existing.is_enriched:
                if title and not existing.job_title:
                    existing.job_title = title
                if company and not existing.company_name:
                    existing.company_name = company
                if location and not existing.location:
                    existing.location = location
                if salary and not existing.salary_text:
                    existing.salary_text = salary
                if snippet and (not existing.description_snippet or len(snippet) > len(existing.description_snippet)):
                    existing.description_snippet = snippet[:8000]
                if exp and not existing.experience_years:
                    existing.experience_years = exp
            result_rows.append(existing)
            continue

        row = PooledJob(
            id=uuid.uuid4(),
            canonical_url=canon,
            job_url=raw_url or canon,
            job_fingerprint=fp,
            job_title=title or None,
            company_name=company or None,
            location=location or None,
            salary_text=salary,
            description_snippet=snippet[:2000] if snippet else None,
            easy_apply=(source == "linkedin"),
            source=source,
            experience_years=exp,
            description=snippet[:8000] if (from_ats and snippet) else None,
            is_enriched=bool(from_ats and snippet and len(snippet) >= 80),
            enriched_at=now if (from_ats and snippet and len(snippet) >= 80) else None,
            posted_at=posted_at,
            first_seen_at=now,
            last_seen_at=now,
        )
        db.add(row)
        existing_by_canon[canon] = row
        result_rows.append(row)
        new_count += 1

    db.flush()
    return new_count, result_rows


def sync_enrichment_to_pool(
    db: Session,
    job_url: str,
    enriched: dict[str, Any] | None = None,
    is_closed: bool = False,
) -> None:
    """Persist enrichment output back onto the shared `PooledJob` row."""
    if not job_url:
        return
    canon = canonical_url(job_url.strip())[:1000]
    pooled = db.execute(
        select(PooledJob).where(PooledJob.canonical_url == canon)
    ).scalar_one_or_none()
    if not pooled:
        return

    now = datetime.utcnow()
    pooled.is_closed = bool(is_closed)
    if enriched and not is_closed:
        if enriched.get("skills"):
            pooled.skills = list(enriched["skills"])
        if enriched.get("experience"):
            pooled.experience_years = str(enriched["experience"])[:100]
        if enriched.get("job_type"):
            pooled.job_type = str(enriched["job_type"])[:50]
        if enriched.get("description"):
            pooled.description = str(enriched["description"])[:8000]
        if enriched.get("salary") and not pooled.salary_text:
            pooled.salary_text = str(enriched["salary"])[:255]
        if enriched.get("location"):
            pooled.location = str(enriched["location"])
        if pooled.job_title and pooled.experience_years:
            from app.worker.job_filters import resolve_level
            pooled.job_level = resolve_level(pooled.job_title, pooled.experience_years)
        pooled.is_enriched = True
        pooled.enriched_at = now
    elif is_closed:
        pooled.is_enriched = True
        pooled.enriched_at = now


def match_pool_jobs_for_user(
    db: Session,
    user_id: str,
    source: str,
    cfg: Any,
    seen: SeenState | None = None,
    limit: int = 200,
) -> tuple[list[str], int]:
    """
    Match unseen unique jobs from `pooled_jobs` against `cfg` and stage them
    into `queued_jobs` for `user_id`.

    Pre-enriched pool jobs go directly to `status="queued", enrich_status="done"`
    (skipping redundant detail-page HTTP fetches).
    Unenriched pool jobs go to `status="pending_enrichment"` and their IDs are
    returned so the caller can dispatch `enrich_queued_job_task`.

    Returns `(pending_enrichment_ids, ready_queued_count)`.
    """
    from app.worker.job_filters import (
        _check_degree_eligibility,
        category_excluded,
        expand_keywords,
        extract_user_degree_rank,
        infer_user_categories,
        is_garbage_title,
        level_matches_config,
        passes_enriched_filters,
        title_matches_keywords,
    )
    from app.worker.location_matcher import location_matches_config
    from app.worker.tasks import _compute_priority

    cutoff = datetime.utcnow() - timedelta(days=POOL_RETENTION_DAYS)
    pool_rows = (
        db.execute(
            select(PooledJob)
            .where(PooledJob.source == source)
            .where(PooledJob.is_closed == False)  # noqa: E712
            .where(PooledJob.last_seen_at >= cutoff)
            .order_by(PooledJob.posted_at.desc(), PooledJob.last_seen_at.desc())
            .limit(max(limit * 3, 300))
        )
        .scalars()
        .all()
    )
    if not pool_rows:
        return [], 0

    if seen is None:
        seen = build_seen_state(db, user_id)

    profile_row = db.execute(
        select(UserProfile).where(UserProfile.user_id == user_id)
    ).scalar_one_or_none()
    user_degree_rank = extract_user_degree_rank(profile_row)
    user_skills = (
        (profile_row.structured_data or {}).get("skills", [])
        if profile_row else []
    )

    blacklist = {c.lower() for c in (getattr(cfg, "company_blacklist", None) or [])}
    expanded_kw = expand_keywords([k.lower() for k in (getattr(cfg, "keywords", None) or [])])
    exp_levels = list(getattr(cfg, "experience_levels", None) or [])
    user_cats = infer_user_categories(expanded_kw)
    cfg_location = getattr(cfg, "location", None) or ""
    remote_only = bool(getattr(cfg, "remote_only", False))

    pending_ids: list[str] = []
    ready_count = 0
    user_uuid = uuid.UUID(str(user_id)) if not isinstance(user_id, uuid.UUID) else user_id
    dialect_name = getattr(getattr(db, "bind", None), "dialect", None)
    is_postgres = getattr(dialect_name, "name", "") == "postgresql"

    for pooled in pool_rows:
        if len(pending_ids) + ready_count >= limit:
            break

        title = pooled.job_title or ""
        company = pooled.company_name or ""
        listing_loc = pooled.location or ""

        if not pooled.job_url or is_garbage_title(title):
            continue
        if seen.is_url_seen(pooled.job_url) or seen.is_url_seen(pooled.canonical_url):
            continue
        if seen.is_fingerprint_seen(title, company, listing_loc):
            continue
        if company and company.lower() in blacklist:
            continue

        loc_ok, _ = location_matches_config(listing_loc, cfg_location, remote_only=remote_only)
        if not loc_ok:
            continue

        if title:
            if expanded_kw and not title_matches_keywords(title, expanded_kw):
                continue
            if exp_levels and not level_matches_config(title, exp_levels):
                continue
            deg_ok, _ = _check_degree_eligibility(
                title, pooled.description or pooled.description_snippet or "", user_degree_rank
            )
            if not deg_ok:
                continue
            if category_excluded(title, user_cats, expanded_kw):
                continue
            if seen.is_title_dup(title, company):
                continue

        if pooled.is_enriched:
            enriched_dict = {
                "description": pooled.description or "",
                "salary": pooled.salary_text or "",
                "experience": pooled.experience_years or "",
                "job_type": pooled.job_type or "",
                "skills": pooled.skills or [],
                "location": listing_loc,
            }
            passes, _ = passes_enriched_filters(
                enriched_dict,
                cfg,
                job_title=title,
                job_location=listing_loc,
                user_degree_rank=user_degree_rank,
            )
            if not passes:
                continue
            from app.services.eligibility_engine import evaluate_job_eligibility
            elig = evaluate_job_eligibility(
                title=title,
                location=listing_loc,
                description=pooled.description or pooled.description_snippet or "",
                cfg_location=cfg_location,
                cfg_experience_levels=exp_levels,
                cfg_keywords=list(getattr(cfg, "keywords", None) or []),
            )
            if elig.eligibility == "REJECT":
                continue

        priority = _compute_priority(
            easy_apply=bool(pooled.easy_apply),
            salary_text=pooled.salary_text or "",
            salary_min_cfg=getattr(cfg, "salary_min", None),
            source=source,
            title=title,
            expanded_kw=expanded_kw,
            job_location=listing_loc,
            cfg_location=cfg_location,
            remote_only=remote_only,
            company_name=company,
            description=pooled.description or pooled.description_snippet or "",
            user_skills=user_skills if isinstance(user_skills, list) else [],
            job_skills=pooled.skills or [],
            posted_at=pooled.posted_at,
        )

        new_id = uuid.uuid4()
        now = datetime.utcnow()
        status_val = "queued" if pooled.is_enriched else "pending_enrichment"
        enrich_status_val = "done" if pooled.is_enriched else "pending"

        values = dict(
            id=new_id,
            user_id=user_uuid,
            job_url=pooled.job_url,
            job_title=title or None,
            company_name=company or None,
            location=listing_loc or None,
            salary_text=pooled.salary_text,
            description_snippet=(pooled.description_snippet or "")[:300] or None,
            easy_apply=bool(pooled.easy_apply),
            source=source,
            status=status_val,
            enrich_status=enrich_status_val,
            skills=pooled.skills if pooled.is_enriched else None,
            experience_years=pooled.experience_years,
            job_level=pooled.job_level,
            job_type=pooled.job_type,
            description=pooled.description if pooled.is_enriched else None,
            enriched_at=pooled.enriched_at if pooled.is_enriched else None,
            job_fingerprint=pooled.job_fingerprint or job_fingerprint(title, company, listing_loc),
            priority_score=priority,
            queued_at=now,
            posted_at=pooled.posted_at,
        )

        inserted = False
        if is_postgres:
            from sqlalchemy.dialects.postgresql import insert as pg_insert
            res = db.execute(
                pg_insert(QueuedJob.__table__).values(**values).on_conflict_do_nothing(
                    index_elements=["user_id", "job_url"]
                )
            )
            inserted = (res.rowcount or 0) > 0
        else:
            existing_q = db.execute(
                select(QueuedJob.id)
                .where(QueuedJob.user_id == user_uuid)
                .where(QueuedJob.job_url == pooled.job_url)
            ).scalar_one_or_none()
            if existing_q is None:
                db.add(QueuedJob(**values))
                inserted = True

        if inserted:
            seen.add(pooled.job_url, title, company, listing_loc)
            if pooled.is_enriched:
                ready_count += 1
            else:
                pending_ids.append(str(new_id))

    if pending_ids or ready_count:
        db.flush()
    return pending_ids, ready_count


def acquire_scrape_plan(
    db: Session,
    signature: str,
    source: str,
    freshness_hours: int = DEFAULT_FRESHNESS_HOURS,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> tuple[bool, int]:
    """
    Decide whether an external scrape is needed for `signature` and which
    1-based `start_page` to scrape next.

    Returns `(should_scrape, start_page)`.
    """
    cursor = db.execute(
        select(SearchCursor).where(SearchCursor.signature == signature)
    ).scalar_one_or_none()

    if cursor is None:
        return True, 1

    page = max(1, min(cursor.next_page or 1, max_pages))
    if cursor.last_scraped_at is not None:
        age = datetime.utcnow() - cursor.last_scraped_at
        if age < timedelta(hours=freshness_hours):
            return False, page

    return True, page


def advance_search_cursor(
    db: Session,
    signature: str,
    source: str,
    scraped_count: int,
    new_pool_count: int,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> SearchCursor:
    """
    Record a completed scrape for `signature` and advance its pagination cursor.
    Wraps back to page 1 when the current page returns 0 results, yields 0 new
    jobs on a deep page (>1), or reaches `max_pages`.
    """
    now = datetime.utcnow()
    cursor = db.execute(
        select(SearchCursor).where(SearchCursor.signature == signature)
    ).scalar_one_or_none()

    if cursor is None:
        cursor = SearchCursor(
            id=uuid.uuid4(),
            signature=signature,
            source=source,
            next_page=1,
            last_scraped_at=now,
            last_new_jobs=0,
            total_scraped=0,
            updated_at=now,
        )
        db.add(cursor)

    current_page = max(1, cursor.next_page or 1)
    if scraped_count == 0 or current_page >= max_pages or (current_page > 1 and new_pool_count == 0):
        next_page = 1
    else:
        next_page = current_page + 1

    cursor.next_page = next_page
    cursor.last_scraped_at = now
    cursor.last_new_jobs = int(new_pool_count)
    cursor.total_scraped = int(cursor.total_scraped or 0) + int(scraped_count)
    cursor.updated_at = now
    db.flush()
    return cursor


def get_pool_stats(db: Session) -> dict[str, int]:
    """Return summary counts for the shared internal job pool."""
    total_pooled = db.execute(select(func.count(PooledJob.id))).scalar() or 0
    enriched_pooled = (
        db.execute(
            select(func.count(PooledJob.id)).where(PooledJob.is_enriched == True)  # noqa: E712
        ).scalar()
        or 0
    )
    active_cursors = db.execute(select(func.count(SearchCursor.id))).scalar() or 0
    return {
        "total_pooled_jobs": int(total_pooled),
        "enriched_jobs": int(enriched_pooled),
        "active_cursors": int(active_cursors),
    }
