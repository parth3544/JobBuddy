"""
Realistic Chrome 124 request headers for scraping.

Without the Sec-CH-UA-* Client Hints headers, the request fingerprint
immediately shows a non-browser client — LinkedIn, Google, and Indeed all
use these to distinguish real Chrome from httpx/requests/curl.

All fields match a Windows 11 x64 Chrome 124.0.6367.208 session.
"""
from __future__ import annotations

import importlib.util
import random

_HAS_BROTLI = bool(
    importlib.util.find_spec("brotli") or importlib.util.find_spec("brotlicffi")
)
_ACCEPT_ENCODING = "gzip, deflate, br" if _HAS_BROTLI else "gzip, deflate"

# Three distinct Chrome fingerprints — rotated per request to avoid
# fingerprint-level rate limiting that matches on exact header values.
_FINGERPRINTS = [
    {
        # Windows 11, Chrome 124
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Sec-CH-UA":                   '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
        "Sec-CH-UA-Mobile":            "?0",
        "Sec-CH-UA-Platform":          '"Windows"',
        "Sec-CH-UA-Platform-Version":  '"15.0.0"',
        "Sec-CH-UA-Architecture":      '"x86"',
        "Sec-CH-UA-Bitness":           '"64"',
        "Sec-CH-UA-Model":             '""',
        "Sec-CH-UA-Wow64":             "?0",
        "Sec-CH-UA-Full-Version-List": (
            '"Chromium";v="124.0.6367.208", '
            '"Google Chrome";v="124.0.6367.208", '
            '"Not-A.Brand";v="99.0.0.0"'
        ),
    },
    {
        # macOS 14 Sonoma, Chrome 124
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Sec-CH-UA":                   '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
        "Sec-CH-UA-Mobile":            "?0",
        "Sec-CH-UA-Platform":          '"macOS"',
        "Sec-CH-UA-Platform-Version":  '"14.4.1"',
        "Sec-CH-UA-Architecture":      '"arm"',
        "Sec-CH-UA-Bitness":           '"64"',
        "Sec-CH-UA-Model":             '""',
        "Sec-CH-UA-Wow64":             "?0",
        "Sec-CH-UA-Full-Version-List": (
            '"Chromium";v="124.0.6367.208", '
            '"Google Chrome";v="124.0.6367.208", '
            '"Not-A.Brand";v="99.0.0.0"'
        ),
    },
    {
        # Windows 10, Chrome 124
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Sec-CH-UA":                   '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
        "Sec-CH-UA-Mobile":            "?0",
        "Sec-CH-UA-Platform":          '"Windows"',
        "Sec-CH-UA-Platform-Version":  '"10.0.0"',
        "Sec-CH-UA-Architecture":      '"x86"',
        "Sec-CH-UA-Bitness":           '"64"',
        "Sec-CH-UA-Model":             '""',
        "Sec-CH-UA-Wow64":             "?0",
        "Sec-CH-UA-Full-Version-List": (
            '"Chromium";v="124.0.6367.208", '
            '"Google Chrome";v="124.0.6367.208", '
            '"Not-A.Brand";v="99.0.0.0"'
        ),
    },
]


def chrome_headers(
    accept: str = "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    referer: str | None = None,
    origin: str | None = None,
    extra: dict | None = None,
) -> dict[str, str]:
    """
    Return a complete set of Chrome 124 request headers with randomised fingerprint.
    Pass accept="application/json" for JSON API calls.
    """
    fp = random.choice(_FINGERPRINTS)
    headers: dict[str, str] = {
        **fp,
        "Accept":          accept,
        "Accept-Language": "en-US,en;q=0.9",
        # Only advertise encodings httpx can actually decode in this environment.
        "Accept-Encoding": _ACCEPT_ENCODING,
        "Connection":      "keep-alive",
        "DNT":             "1",
        "Sec-Fetch-Dest":  "document",
        "Sec-Fetch-Mode":  "navigate",
        "Sec-Fetch-Site":  "none" if not referer else "same-origin",
        "Sec-Fetch-User":  "?1",
        "Upgrade-Insecure-Requests": "1",
        "Priority":        "u=0, i",
    }
    if referer:
        headers["Referer"] = referer
    if origin:
        headers["Origin"] = origin
        headers["Sec-Fetch-Site"] = "same-origin"
    if extra:
        headers.update(extra)
    return headers


def chrome_json_headers(referer: str | None = None, origin: str | None = None) -> dict[str, str]:
    """Headers for XHR/fetch JSON API calls (Accept: application/json, no Sec-Fetch-User)."""
    h = chrome_headers(
        accept="application/json, text/plain, */*",
        referer=referer,
        origin=origin,
    )
    h["Sec-Fetch-Dest"] = "empty"
    h["Sec-Fetch-Mode"] = "cors"
    h.pop("Sec-Fetch-User", None)
    h.pop("Upgrade-Insecure-Requests", None)
    h.pop("Priority", None)
    return h
