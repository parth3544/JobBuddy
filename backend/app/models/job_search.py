import uuid
from datetime import datetime

from sqlalchemy import String, DateTime, Boolean, Integer, Text, ForeignKey, JSON, UniqueConstraint, SmallInteger, Index, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class JobSearchConfig(Base):
    """
    User's job search preferences. One row per user.
    The Celery beat task reads enabled=True rows and dispatches search tasks.
    """
    __tablename__ = "job_search_configs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True)

    keywords: Mapped[list] = mapped_column(JSON, default=list)            # ["python developer", "backend engineer"]
    location: Mapped[str] = mapped_column(String(255), nullable=True)    # "San Francisco, CA"
    remote_only: Mapped[bool] = mapped_column(Boolean, default=False)
    experience_levels: Mapped[list] = mapped_column(JSON, default=list)  # ["mid", "senior"]
    max_daily_applies: Mapped[int] = mapped_column(Integer, default=5)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    search_interval_hours: Mapped[int] = mapped_column(Integer, default=6)

    # Enhanced filters
    salary_min: Mapped[int] = mapped_column(Integer, nullable=True)       # Minimum annual salary (see salary_currency)
    salary_currency: Mapped[str] = mapped_column(String(10), nullable=True)  # "USD" | "INR" — None treated as "USD"
    job_types: Mapped[list] = mapped_column(JSON, default=list)           # ["full-time", "part-time", "contract"]
    company_blacklist: Mapped[list] = mapped_column(JSON, default=list)   # ["Company A", "Company B"] — never apply

    # Career page sources — extension/worker scrapes these for matching openings
    career_page_urls: Mapped[list] = mapped_column(JSON, default=list)    # ["https://careers.zomato.com/", ...]
    # Selected predefined career-page packages (None = all region-matching defaults)
    career_page_packages: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # Which platforms to search automatically (defaults to LinkedIn for backwards-compat)
    # Valid values: "linkedin", "indeed", "internshala", "naukri"
    # NOTE: If upgrading an existing DB, run:
    #   ALTER TABLE job_search_configs ADD COLUMN platforms JSON;
    platforms: Mapped[list | None] = mapped_column(JSON, nullable=True)   # None → ["linkedin"]

    # How many days back to search for jobs (passed to each scraper as search_days)
    search_days: Mapped[int] = mapped_column(Integer, default=7)

    # Job post sources — LinkedIn profiles and YouTube channels to monitor for job posts
    linkedin_post_sources: Mapped[list | None] = mapped_column(JSON, nullable=True)  # ["https://linkedin.com/in/person/..."]
    youtube_sources: Mapped[list | None] = mapped_column(JSON, nullable=True)        # ["https://youtube.com/@channel"]

    # Auto-pilot: extension auto-submits forms without user review
    auto_pilot_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_submit_delay: Mapped[int] = mapped_column(Integer, default=5)    # Seconds countdown before auto-submit
    # Smart autopilot guardrails (see app/services/autopilot_policy.py)
    autopilot_min_match_score: Mapped[int] = mapped_column(Integer, default=4, server_default="4")        # 1–5
    autopilot_allow_ai_answers: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    autopilot_company_cooldown_days: Mapped[int] = mapped_column(Integer, default=30, server_default="30")  # 0 = off

    last_run_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="search_config")


class QueuedJob(Base):
    """
    A job URL discovered by the search task, waiting to be applied to.

    State machine:
      pending_enrichment → queued → applying → done
                       ↘ skipped  (ETL filter rejected or daily limit reached)
                       ↘ failed
                       ↘ paused   (required field could not be answered — stored in blocked_fields)
    """
    __tablename__ = "queued_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "job_url", name="uq_queued_jobs_user_url"),
        # Same index as migration l2a3b4c5d6e7, declared here so a fresh database
        # (start.sh: create_all + stamp) gets it too. Serves the paged job list.
        Index(
            "ix_queued_jobs_user_status_priority",
            "user_id", "status", text("priority_score DESC"), text("queued_at DESC"),
        ),
        Index("ix_queued_jobs_user_enrich_queued", "user_id", "enrich_status", "queued_at"),
        Index("ix_queued_jobs_user_fp", "user_id", "job_fingerprint"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))

    job_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    job_title: Mapped[str] = mapped_column(Text, nullable=True)
    company_name: Mapped[str] = mapped_column(Text, nullable=True)
    location: Mapped[str] = mapped_column(Text, nullable=True)

    # Job details scraped during discovery
    salary_text: Mapped[str] = mapped_column(String(255), nullable=True)   # "£60,000 – £80,000" or "$120k"
    description_snippet: Mapped[str] = mapped_column(Text, nullable=True)  # First ~300 chars of job description
    easy_apply: Mapped[bool] = mapped_column(Boolean, default=True)        # False = requires external site
    source: Mapped[str] = mapped_column(String(100), nullable=True)        # "linkedin", "career_page", "manual"

    # Auto-pilot pause state — fields the AI couldn't answer (required, no Q&A match, no LLM)
    # List of field labels e.g. ["Do you have a valid driver's license?", "Expected CTC"]
    blocked_fields: Mapped[list] = mapped_column(JSON, nullable=True)

    # Task queue state
    status: Mapped[str] = mapped_column(String(50), default="queued")
    celery_task_id: Mapped[str] = mapped_column(String(255), nullable=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=True)

    # LLM match analysis — populated on demand via /jobs/queue/{id}/match
    match_score: Mapped[int] = mapped_column(Integer, nullable=True)      # 1–5
    match_reason: Mapped[str] = mapped_column(Text, nullable=True)        # short explanation
    match_verdict: Mapped[str] = mapped_column(String(20), nullable=True) # "apply" | "maybe" | "skip"

    # ETL enrichment — populated by enrich_queued_job_task after the detail page is fetched
    # Status: "pending" → "done" | "failed" | "skipped" (skipped = didn't match config after enrichment)
    skills: Mapped[list | None] = mapped_column(JSON, nullable=True)             # ["Python", "FastAPI", ...]
    experience_years: Mapped[str | None] = mapped_column(String(100), nullable=True)  # "2-5 years"
    job_level: Mapped[str | None] = mapped_column(String(30), nullable=True)     # "junior" | "mid" | "senior" | ...
    job_type: Mapped[str | None] = mapped_column(String(50), nullable=True)      # "full-time" | "contract" | ...
    description: Mapped[str | None] = mapped_column(Text, nullable=True)         # full job description (≤8000 chars)
    enrich_status: Mapped[str | None] = mapped_column(String(20), nullable=True)  # "pending" | "done" | "failed"
    enrich_attempts: Mapped[int] = mapped_column(Integer, default=0)              # retry budget — capped at 3
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Cross-platform dedup: first 16 hex chars of sha256(norm_title|norm_company|norm_location)
    job_fingerprint: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # Queue ordering: easy_apply(+30) + salary_match(+20) + keyword_exact(+15) + recency(+10) + ats_source(+5)
    priority_score: Mapped[int] = mapped_column(SmallInteger, default=0)

    queued_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    processed_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    # When the employer published the job (from the ATS API), naive UTC. Ranks fresh jobs first.
    posted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped["User"] = relationship(back_populates="queued_jobs")


class PooledJob(Base):
    """
    Shared internal job pool across all users.
    Scraped listings are stored here once (deduped by canonical_url & job_fingerprint)
    and matched per user into QueuedJob so multiple users with overlapping search
    configs don't trigger redundant external scrapes or duplicate detail fetches.
    """
    __tablename__ = "pooled_jobs"
    __table_args__ = (
        Index("ix_pooled_jobs_source_last_seen", "source", text("last_seen_at DESC")),
        Index("ix_pooled_jobs_fingerprint", "job_fingerprint"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    canonical_url: Mapped[str] = mapped_column(String(1000), unique=True, nullable=False)
    job_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    job_fingerprint: Mapped[str | None] = mapped_column(String(16), nullable=True)

    job_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    company_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    location: Mapped[str | None] = mapped_column(Text, nullable=True)
    salary_text: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    easy_apply: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(100), nullable=False)

    # Shared enrichment data (populated once, reused across all users)
    skills: Mapped[list | None] = mapped_column(JSON, nullable=True)
    experience_years: Mapped[str | None] = mapped_column(String(100), nullable=True)
    job_level: Mapped[str | None] = mapped_column(String(30), nullable=True)
    job_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_enriched: Mapped[bool] = mapped_column(Boolean, default=False)
    is_closed: Mapped[bool] = mapped_column(Boolean, default=False)
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    posted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SearchCursor(Base):
    """
    Shared search methodology + pagination cursor per normalized query signature.
    Prevents re-scraping identical queries within the freshness window and advances
    page offsets on subsequent runs so the same page-1 jobs don't repeat endlessly.
    """
    __tablename__ = "search_cursors"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    signature: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    next_page: Mapped[int] = mapped_column(Integer, default=1)
    last_scraped_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_new_jobs: Mapped[int] = mapped_column(Integer, default=0)
    total_scraped: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
