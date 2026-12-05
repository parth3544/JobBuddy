"""
Shared rate limiter — routes opt in with @limiter.limit("N/minute").

WHY KEY BY USER?
Keying only by IP lets one user dodge the limit from a second network, and it
makes users behind one NAT or proxy (an office, a campus, Render's own proxy
layer) share one budget. When the request carries a valid JWT we key by the
user ID; public routes (login, register, /ats/check) still key by IP.

WHY REDIS?
The default store is process memory. Each uvicorn worker and each container
then keeps its own count, so N processes allow N x the limit, and a restart
resets it. Redis gives one shared count. If Redis is down, slowapi falls back
to memory instead of failing every request.

There must be ONE Limiter instance. A second instance in a route module
(apply.py had one) keeps its own counts and ignores this configuration.
"""
import threading
import time

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings
from app.services.auth import decode_token

_IP_LOCK = threading.Lock()
_IP_BUCKETS: dict[str, tuple[float, int]] = {}


def real_client_ip(request: Request) -> str:
    """Extract the caller's real IP behind Vercel/Render proxies."""
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    for hdr in ("cf-connecting-ip", "x-real-ip"):
        val = (request.headers.get(hdr) or "").strip()
        if val:
            return val
    return get_remote_address(request) or "unknown"


def ip_only_key(request: Request) -> str:
    return f"ip:{real_client_ip(request)}"


def user_or_ip_key(request: Request) -> str:
    auth = request.headers.get("authorization") or ""
    scheme, _, token = auth.partition(" ")
    if scheme.lower() == "bearer" and token:
        user_id = decode_token(token.strip())
        if user_id:
            return f"user:{user_id}"
    return f"ip:{real_client_ip(request)}"


def check_global_ip_rate_limit(ip: str, limit: int = 120, window_sec: int = 60) -> bool:
    """Return True if the IP is within its per-window request budget, False if throttled."""
    try:
        from app.services.search_flags import redis_client
        r = redis_client()
        bucket = int(time.time() // window_sec)
        key = f"jb:rl:global:{ip}:{bucket}"
        count = r.incr(key)
        if count == 1:
            r.expire(key, window_sec + 5)
        return int(count) <= limit
    except Exception:
        now = time.monotonic()
        with _IP_LOCK:
            if len(_IP_BUCKETS) > 5000:
                _IP_BUCKETS.clear()
            exp, cnt = _IP_BUCKETS.get(ip, (0.0, 0))
            if now >= exp:
                _IP_BUCKETS[ip] = (now + window_sec, 1)
                return True
            cnt += 1
            _IP_BUCKETS[ip] = (exp, cnt)
            return cnt <= limit


limiter = Limiter(
    key_func=user_or_ip_key,
    storage_uri=settings.redis_url,
    in_memory_fallback_enabled=True,
)
