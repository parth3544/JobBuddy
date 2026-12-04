"""
"Search running" flag per user, in Redis — shared by the API and the worker.

WHY A SEPARATE MODULE
These helpers lived in app/worker/tasks.py. The API imported them from there,
which loaded the whole worker (every scraper, Playwright helpers, the agent)
into the web process on the first /jobs/search-status call: ~0.5 s for that
request and tens of MB of memory on a 512 MB host. The API dispatches worker
tasks by name instead (celery_app.send_task), so it never imports tasks.py.
"""
from __future__ import annotations

import threading

from app.config import settings

# Long enough to cover a full career-page scan. The key is deleted as soon as
# the last task finishes; the TTL only matters when a worker dies mid-search.
SEARCH_ACTIVE_TTL_SEC = 900

_client = None
_client_lock = threading.Lock()


def redis_client():
    """One pooled client per process (a new client per call opened a new connection)."""
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                import redis
                _client = redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=1.5)
    return _client


def _key(user_id: str) -> str:
    return f"jobbuddy:searching:{user_id}"


def mark_search_active(user_id: str, count: int = 1) -> None:
    try:
        redis_client().set(_key(user_id), max(1, count), ex=SEARCH_ACTIVE_TTL_SEC)
    except Exception:
        pass


def decrement_search_active(user_id: str) -> None:
    try:
        r = redis_client()
        if r.exists(_key(user_id)):
            if r.decr(_key(user_id)) <= 0:
                r.delete(_key(user_id))
    except Exception:
        pass


def is_search_active(user_id: str) -> bool:
    try:
        val = redis_client().get(_key(user_id))
        return bool(val and int(val) > 0)
    except Exception:
        return False
