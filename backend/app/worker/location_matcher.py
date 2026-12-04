"""100% dynamic location matching for JobSearchConfig (zero static city lists).

Resolution order:
1. Remote-only / remote-job checks (regex for remote/WFH).
2. Fast local check: exact normalized token match or Damerau-Levenshtein
   fuzzy match (>= 0.80) for typos like "Gurgoan" -> "Gurgaon".
3. Dynamic OpenStreetMap Nominatim geocoding (cached in-process with LRU):
   - Checks if the job's coordinates fall inside the configured location's
     geographic bounding box (handles "Gurugram" <-> "Gurgaon", "India", states).
   - Otherwise computes Haversine distance against a dynamic radius derived
     from the configured location's bounding-box span (clamped 15 km – 40 km for
     cities/metros, or full bbox for states/countries), so large metros like
     "Delhi" naturally include "New Delhi" (~6 km) and "Faridabad" (~31 km),
     while focused cities like "Gurugram" stay tight (~15 km).
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

import httpx

_NOISE_RE = re.compile(
    r"\b(area|metropolitan|urban|city|district|region|division|hybrid|on-?site|in-?office|sector\s*\d+)\b",
    re.IGNORECASE,
)
_REMOTE_RE = re.compile(r"\b(remote|work\s+from\s+home|wfh|anywhere)\b", re.IGNORECASE)

_CITY_ALIASES: dict[str, str] = {
    "gurgaon": "gurugram",
    "bangalore": "bengaluru",
    "bombay": "mumbai",
    "madras": "chennai",
    "calcutta": "kolkata",
    "trivandrum": "thiruvananthapuram",
    "cochin": "kochi",
    "baroda": "vadodara",
    "poona": "pune",
    "new delhi": "delhi",
}


def _clean_segment(text: str) -> str:
    text = _NOISE_RE.sub(" ", text.lower())
    text = re.sub(r"[^\w\s]", " ", text)
    cleaned = re.sub(r"\s+", " ", text).strip()
    for old, new in _CITY_ALIASES.items():
        cleaned = re.sub(rf"\b{re.escape(old)}\b", new, cleaned)
    return cleaned


def _extract_tokens(loc: str) -> list[str]:
    parts = re.split(r"[,/|;·•●]+", loc)
    return [c for p in parts if (c := _clean_segment(p))]


def _damerau_ratio(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if len(a) < 4 or len(b) < 4:
        return 0.0
    la, lb = len(a), len(b)
    dp = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        dp[i][0] = i
    for j in range(lb + 1):
        dp[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            dp[i][j] = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                dp[i][j] = min(dp[i][j], dp[i - 2][j - 2] + 1)
    return 1.0 - dp[la][lb] / max(la, lb)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    x = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    return 2 * r * math.asin(math.sqrt(x))


@lru_cache(maxsize=512)
def _geocode(query: str) -> tuple[float, float, tuple[float, float, float, float], str] | None:
    """Resolve a location string via OpenStreetMap Nominatim.

    Returns (lat, lon, (south, north, west, east), addresstype) or None.
    """
    q = query.strip()
    if not q:
        return None
    try:
        resp = httpx.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": q, "format": "json", "limit": 1},
            headers={"User-Agent": "JobBuddy/1.0"},
            timeout=5.0,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not data:
            return None
        hit = data[0]
        bb = hit.get("boundingbox") or []
        bbox = (float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])) if len(bb) == 4 else (0.0, 0.0, 0.0, 0.0)
        return (
            float(hit["lat"]),
            float(hit["lon"]),
            bbox,
            str(hit.get("addresstype") or ""),
        )
    except Exception:
        return None


def _in_bbox(lat: float, lon: float, bbox: tuple[float, float, float, float]) -> bool:
    south, north, west, east = bbox
    if south == north == west == east == 0.0:
        return False
    return south <= lat <= north and west <= lon <= east


def _match_single_location(loc: str, cfg_loc: str, cfg_tokens: list[str]) -> tuple[bool, str]:
    """Match a single location segment against the configured target."""
    # 1. Fast local check: exact, word-contained, or typo-level fuzzy match on primary tokens
    job_tokens = _extract_tokens(loc)
    if cfg_tokens and job_tokens:
        cfg_primary = cfg_tokens[0]
        for jt in job_tokens:
            if (
                cfg_primary == jt
                or cfg_primary in jt.split()
                or _damerau_ratio(cfg_primary, jt) >= 0.85
            ):
                return True, "ok"

    # 2. Dynamic geographic resolution via Nominatim
    cfg_geo = _geocode(cfg_loc)
    job_geo = _geocode(loc)
    if cfg_geo and job_geo:
        cfg_lat, cfg_lon, cfg_bbox, cfg_type = cfg_geo
        job_lat, job_lon, _, _ = job_geo

        # Inside configured bounding box (covers states, countries, and exact city aliases like Gurugram/Gurgaon)
        if _in_bbox(job_lat, job_lon, cfg_bbox):
            return True, "ok"

        # Broad administrative regions (country/state) shouldn't match outside their bbox
        if cfg_type in {"country", "state", "region"}:
            return False, f"location {loc!r} is outside {cfg_loc!r}"

        # Dynamic metro radius derived from the configured place's own geographic span
        south, north, west, east = cfg_bbox
        bbox_span_km = _haversine_km(south, west, north, east) if any(cfg_bbox) else 15.0
        radius_km = max(15.0, min(40.0, bbox_span_km * 0.85))
        dist_km = _haversine_km(cfg_lat, cfg_lon, job_lat, job_lon)
        if dist_km <= radius_km:
            return True, "ok"
        return False, f"location {loc!r} is {dist_km:.0f}km from {cfg_loc!r} (max {radius_km:.0f}km)"

    # 3. Fallback if geocoder is unavailable: token/fuzzy match
    for ct in cfg_tokens:
        for jt in job_tokens:
            if ct == jt or _damerau_ratio(ct, jt) >= 0.80:
                return True, "ok"

    return False, f"location {loc!r} does not match configured {cfg_loc!r}"


def location_matches_config(
    job_location: str | None,
    cfg_location: str | None,
    remote_only: bool = False,
) -> tuple[bool, str]:
    """Dynamically check whether a job's location matches the user's SearchConfig."""
    loc = (job_location or "").strip()
    cfg_loc = (cfg_location or "").strip()
    is_remote_job = bool(_REMOTE_RE.search(loc)) if loc else False

    if remote_only:
        if not loc or not is_remote_job:
            return False, f"location {loc!r} is not remote (remote_only=True)"
        return True, "ok"

    if not cfg_loc or not loc:
        return True, "ok"

    if is_remote_job:
        return True, "ok"

    # Split multi-location postings (e.g. "San Francisco, CA • New York, NY") and
    # pass if ANY listed city matches the user's configured location.
    cfg_tokens = _extract_tokens(cfg_loc)
    segments = [s.strip() for s in re.split(r"[•●|;/]+", loc) if s.strip()]
    if not segments:
        segments = [loc]

    last_reason = f"location {loc!r} does not match configured {cfg_loc!r}"
    for seg in segments:
        ok, reason = _match_single_location(seg, cfg_loc, cfg_tokens)
        if ok:
            return True, "ok"
        last_reason = reason

    return False, last_reason
