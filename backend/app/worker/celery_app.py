"""
Celery application instance.

WHY CELERY + REDIS?
  HTTP requests must respond in seconds — you can't scrape LinkedIn and run
  the AI agent inside a request handler. Celery decouples this: the API
  endpoint queues a message, a separate worker process picks it up and does
  the heavy lifting, even if that takes minutes.

  Redis is the "message bus": the API writes task messages to Redis,
  Celery workers read from it and execute tasks. Results are written back.

  Celery Beat is a scheduler (like cron) that fires tasks on a schedule
  without needing an external cron job.

QUEUES (run separate worker pools to prevent LLM calls from starving scrapers):
  discovery   — search_*_task, scan_career_pages_task, scan_post_sources_task
  enrichment  — enrich_queued_job_task
  ai          — process_queued_job_task (AI form-filling, LLM calls)

WORKER STARTUP (after docker compose up):
  # Single worker for dev (handles all queues):
  celery -A app.worker.celery_app worker -Q discovery,enrichment,ai --loglevel=info

  # Production (separate processes per queue type):
  celery -A app.worker.celery_app worker -Q discovery   -c 4 -n discovery@%h
  celery -A app.worker.celery_app worker -Q enrichment  -c 8 -n enrichment@%h
  celery -A app.worker.celery_app worker -Q ai          -c 2 -n ai@%h
  celery -A app.worker.celery_app beat   --loglevel=info
"""
import ssl
from celery import Celery
from celery.schedules import crontab

from app.config import settings
from app.log_redaction import install as install_log_redaction

install_log_redaction()  # httpx logs full URLs; SerpAPI keys were printed in plain text


def _celery_redis_url(url: str) -> str:
    if url.startswith("rediss://") and "ssl_cert_reqs=" not in url:
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}ssl_cert_reqs=CERT_REQUIRED"
    return url


_REDIS_URL = _celery_redis_url(settings.redis_url)
_SSL_OPTS = {"ssl_cert_reqs": ssl.CERT_REQUIRED} if _REDIS_URL.startswith("rediss://") else None

celery_app = Celery(
    "job_applier",
    broker=_REDIS_URL,
    backend=_REDIS_URL,
    include=["app.worker.tasks"],
)

celery_app.conf.update(
    **({"broker_use_ssl": _SSL_OPTS, "redis_backend_use_ssl": _SSL_OPTS} if _SSL_OPTS else {}),
    broker_connection_retry_on_startup=True,
    broker_transport_options={
        "visibility_timeout": 3600,
        "socket_keepalive": True,
        "health_check_interval": 30,
    },
    redis_socket_keepalive=True,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,          # Only ack after task completes (safer on crashes)
    worker_prefetch_multiplier=1, # One task at a time per worker (fair for long tasks)
    task_routes={
        "app.worker.tasks.search_all_users_task":     {"queue": "discovery"},
        "app.worker.tasks.search_all_platforms_task": {"queue": "discovery"},
        "app.worker.tasks.search_platform_task":      {"queue": "discovery"},
        "app.worker.tasks.search_linkedin_jobs_task": {"queue": "discovery"},
        "app.worker.tasks.scan_career_pages_task":    {"queue": "discovery"},
        "app.worker.tasks.scan_post_sources_task":    {"queue": "discovery"},
        "app.worker.tasks.enrich_queued_job_task":    {"queue": "enrichment"},
        "app.worker.tasks.requeue_stale_enrichment_task": {"queue": "enrichment"},
        "app.worker.tasks.revalidate_queued_jobs_task":   {"queue": "enrichment"},
        "app.worker.tasks.process_queued_job_task":   {"queue": "ai"},
        "app.worker.tasks.cloud_auto_apply_task":     {"queue": "ai"},
        "app.worker.tasks.auto_apply_scheduled_users_task": {"queue": "ai"},
    },
    beat_schedule={
        # Every hour: check which users are due for a search (respects each user's search_interval_hours)
        "periodic-job-search": {
            "task": "app.worker.tasks.search_all_users_task",
            "schedule": crontab(minute=0),
            "options": {"queue": "discovery"},
        },
        # Twice daily (09:00 & 21:00 UTC): auto-apply to top-ranked queued jobs for auto-pilot users
        "scheduled-auto-apply-twice-daily": {
            "task": "app.worker.tasks.auto_apply_scheduled_users_task",
            "schedule": crontab(hour="9,21", minute=0),
            "options": {"queue": "ai"},
        },
        # Every 15 min: re-dispatch jobs stuck in enrich_status='pending'
        # (lost task messages strand them in "Enriching…" forever otherwise)
        "requeue-stale-enrichment": {
            "task": "app.worker.tasks.requeue_stale_enrichment_task",
            "schedule": crontab(minute="*/15"),
            "options": {"queue": "enrichment"},
        },
        # Every 6h: skip queued jobs whose page now says closed/404, and
        # expire jobs queued over 30 days ago (stale noise)
        "revalidate-queued-jobs": {
            "task": "app.worker.tasks.revalidate_queued_jobs_task",
            "schedule": crontab(minute=30, hour="*/6"),
            "options": {"queue": "enrichment"},
        },
    },
)
