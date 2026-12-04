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
from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings
from app.services.auth import decode_token


def user_or_ip_key(request: Request) -> str:
    auth = request.headers.get("authorization") or ""
    scheme, _, token = auth.partition(" ")
    if scheme.lower() == "bearer" and token:
        user_id = decode_token(token.strip())
        if user_id:
            return f"user:{user_id}"
    return f"ip:{get_remote_address(request)}"


limiter = Limiter(
    key_func=user_or_ip_key,
    storage_uri=settings.redis_url,
    in_memory_fallback_enabled=True,
)
