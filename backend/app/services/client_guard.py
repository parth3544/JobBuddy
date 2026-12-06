"""
Request-client & origin guard to prevent direct API abuse from Postman, curl,
and automated scripts outside the JobBuddy web app and Chrome extension.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from app.config import settings

BLOCKED_API_CLIENT_UAS = (
    "postmanruntime",
    "insomnia",
    "curl/",
    "httpie",
    "python-requests",
    "python-urllib",
    "go-http-client",
    "axios/",
    "node-fetch",
    "undici",
)

GUARDED_API_PREFIXES = (
    "/auth",
    "/settings",
    "/profile",
    "/jobs",
    "/apply",
    "/history",
    "/chat",
    "/gmail",
    "/telegram",
    "/ats",
)

GUARD_EXEMPT_PATHS = (
    "/health",
    "/gmail/callback",
    "/extension/download",
    "/extension/info",
)


def is_allowed_origin(origin_or_referer: str) -> bool:
    if not origin_or_referer:
        return False
    try:
        parsed = urlparse(origin_or_referer)
        origin = f"{parsed.scheme}://{parsed.netloc}".rstrip("/") if parsed.scheme and parsed.netloc else ""
    except Exception:
        return False
    if not origin:
        return False
    allowed = {o.rstrip("/") for o in settings.get_cors_origins()}
    if origin in allowed:
        return True
    return bool(re.match(settings.get_cors_origin_regex(), origin))


def check_api_client_allowed(path: str, method: str, headers: dict[str, str]) -> str | None:
    """
    Return an error detail string if the request should be blocked (403), else None.
    """
    if not settings.block_api_clients or method.upper() == "OPTIONS":
        return None
    low_path = path.lower()
    if low_path in GUARD_EXEMPT_PATHS or low_path.startswith("/telegram/webhook/"):
        return None

    lower_headers = {k.lower(): v for k, v in headers.items()}
    ua = (lower_headers.get("user-agent") or "").lower()
    if any(sig in ua for sig in BLOCKED_API_CLIENT_UAS):
        return "Direct API client access is not permitted."

    if ua != "testclient" and any(low_path.startswith(p) for p in GUARDED_API_PREFIXES):
        origin = lower_headers.get("origin") or ""
        referer = lower_headers.get("referer") or ""
        sec_fetch_site = (lower_headers.get("sec-fetch-site") or "").lower()
        is_ext = origin.startswith("chrome-extension://") and is_allowed_origin(origin)
        is_same_origin_browser = sec_fetch_site == "same-origin"
        is_allowed_browser_origin = (
            (is_allowed_origin(origin) or is_allowed_origin(referer))
            and sec_fetch_site in ("same-origin", "same-site", "cross-site", "")
        )
        if not (is_ext or is_same_origin_browser or is_allowed_browser_origin):
            return "Direct API access outside the web app is not permitted."

    return None
