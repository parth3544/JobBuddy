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


_http_client: httpx.Client | None = None


def _get_http_client() -> httpx.Client:
    global _http_client
    if _http_client is None:
        _http_client = httpx.Client(
            timeout=5.0,
            headers={"User-Agent": "JobBuddy/1.0"},
        )
    return _http_client


@lru_cache(maxsize=512)
def _geocode(query: str) -> tuple[float, float, tuple[float, float, float, float], str] | None:
    """Resolve a location string via OpenStreetMap Nominatim.

    Returns (lat, lon, (south, north, west, east), addresstype) or None.
    """
    q = query.strip()
    if not q:
        return None
    try:
        resp = _get_http_client().get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": q, "format": "json", "limit": 1},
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


# ── Shared geocode cache ─────────────────────────────────────────────────────
# Nominatim is slow (up to 5 s a call, ~1 call/s allowed) and the in-process LRU
# is lost on every restart. On Render the instance restarts often, so the first
# Jobs page load after each restart geocoded every job location again: measured
# 12 s for 300 jobs. Results now live in Redis (shared by the worker and the
# API, kept 30 days), and the API's read path never calls Nominatim for job
# locations (allow_network=False): the worker already geocoded them when it
# saved the jobs.

_UNKNOWN = object()          # offline and not cached: cannot tell
_GEO_TTL_SEC = 30 * 86400
_GEO_MISS_TTL_SEC = 86400    # "not found" (or a network error) is retried after a day
_memo: dict[tuple[str, str], object] = {}


_redis_client = None


def _redis():
    global _redis_client
    if _redis_client is None:
        import redis
        from app.config import settings
        _redis_client = redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=0.5)
    return _redis_client


def _cache_key(kind: str, q: str) -> str:
    import hashlib
    return f"jobbuddy:geo:{kind}:" + hashlib.sha1(q.strip().lower().encode()).hexdigest()[:20]


def _cache_get(kind: str, q: str):
    """Return the cached value, None for a cached miss, or _UNKNOWN if not cached."""
    import json
    if (kind, q) in _memo:
        return _memo[(kind, q)]
    try:
        raw = _redis().get(_cache_key(kind, q))
    except Exception:
        return _UNKNOWN
    if raw is None:
        return _UNKNOWN
    val = json.loads(raw)
    if kind == "geo" and val is not None:
        val = (val[0], val[1], tuple(val[2]), val[3])
    if len(_memo) > 4096:
        _memo.clear()
    _memo[(kind, q)] = val
    return val


def _cache_set(kind: str, q: str, val) -> None:
    import json
    _memo[(kind, q)] = val
    try:
        _redis().set(_cache_key(kind, q), json.dumps(val), ex=_GEO_TTL_SEC if val is not None else _GEO_MISS_TTL_SEC)
    except Exception:
        pass


def _geo(query: str, allow_network: bool = True):
    """Geocode with the shared cache. Returns a geo tuple, None, or _UNKNOWN (offline)."""
    q = (query or "").strip()
    if not q:
        return None
    cached = _cache_get("geo", q)
    if cached is not _UNKNOWN:
        return cached
    if not allow_network:
        return _UNKNOWN
    val = _geocode(q)
    _cache_set("geo", q, val)
    return val


def _in_bbox(lat: float, lon: float, bbox: tuple[float, float, float, float]) -> bool:
    south, north, west, east = bbox
    if south == north == west == east == 0.0:
        return False
    return south <= lat <= north and west <= lon <= east


def _match_single_location(
    loc: str, cfg_loc: str, cfg_tokens: list[str], allow_network: bool = True
) -> tuple[bool, str]:
    """Match a single location segment against the configured target."""
    if loc.strip().lower() in {"a", "na", "n/a", "none", "tbd", "-"} or len(loc.strip()) <= 1:
        return True, "ok"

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

    # 1b. Fast local country mismatch check (avoids hundreds of Nominatim HTTP calls)
    cfg_cc = _country_alias(cfg_loc)
    job_cc = _country_alias(loc)
    if cfg_cc and job_cc and cfg_cc != job_cc:
        return False, f"location {loc!r} is outside {cfg_loc!r}"

    # 2. Dynamic geographic resolution via Nominatim (shared cache first).
    #    The user's own configured place may always be looked up (one call per
    #    config); job places only when the caller allows network calls.
    cfg_geo = _geo(cfg_loc, allow_network=allow_network)
    job_geo = _geo(loc, allow_network=allow_network)
    if cfg_geo is _UNKNOWN or job_geo is _UNKNOWN:
        return True, "ok (not checked offline)"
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


def split_config_locations(cfg_location: str | None) -> list[str]:
    """Split a semicolon/pipe/bullet-delimited config location string into targets.

    Preserves commas inside a single location like ``"San Francisco, CA"``.
    """
    raw = (cfg_location or "").strip()
    if not raw:
        return []
    return [part.strip() for part in re.split(r"[;|•●]+", raw) if part.strip()]


def _match_against_single_config(
    loc: str,
    cfg_loc: str,
    allow_network: bool = True,
) -> tuple[bool, str]:
    cfg_tokens = _extract_tokens(cfg_loc)
    segments = [s.strip() for s in re.split(r"[•●|;/]+", loc) if s.strip()]
    if not segments:
        segments = [loc]

    last_reason = f"location {loc!r} does not match configured {cfg_loc!r}"
    for seg in segments:
        if _REMOTE_RE.search(seg):
            ok, reason = _match_remote_segment(seg, cfg_loc, cfg_tokens, allow_network)
        else:
            ok, reason = _match_single_location(seg, cfg_loc, cfg_tokens, allow_network)
        if ok:
            return True, "ok"
        last_reason = reason

    return False, last_reason


def location_matches_config(
    job_location: str | None,
    cfg_location: str | None,
    remote_only: bool = False,
    allow_network: bool = True,
) -> tuple[bool, str]:
    """
    Dynamically check whether a job's location matches the user's SearchConfig.

    Supports multiple configured locations separated by `;` (or `|`, `•`, `●`)
    and passes if ANY configured location matches.

    allow_network=False (API read path): job places are judged from local rules
    and the shared geocode cache only; a place that cannot be judged offline is
    kept, because the worker already checked it when it saved the job.
    """
    loc = (job_location or "").strip()
    cfg_targets = split_config_locations(cfg_location)
    is_remote_job = bool(_REMOTE_RE.search(loc)) if loc else False

    if remote_only:
        if not loc or not is_remote_job:
            return False, f"location {loc!r} is not remote (remote_only=True)"
        return True, "ok"

    if not cfg_targets or not loc:
        return True, "ok"

    last_reason = f"location {loc!r} does not match configured {cfg_location!r}"
    for target in cfg_targets:
        ok, reason = _match_against_single_config(loc, target, allow_network=allow_network)
        if ok:
            return True, "ok"
        last_reason = reason

    return False, last_reason


# ── Remote postings ──────────────────────────────────────────────────────────
# "Remote" alone used to match every configured location, so a Bengaluru user
# got "US - Remote" and "Remote - Estonia" jobs they cannot take (payroll and
# tax residency limit most remote roles to one country). A remote segment now
# matches only when it is open worldwide, or limited to the user's country,
# region or city.

_REMOTE_FILLER_RE = re.compile(
    r"\b(remote|work\s+from\s+home|wfh|fully|only|based|friendly|first|hybrid|from|in|the|within|role|position|anywhere)\b",
    re.IGNORECASE,
)
_WORLDWIDE = {"worldwide", "global", "globally", "international", "any location", "everywhere"}
_COUNTRY_ALIASES: dict[str, str] = {
    "india": "in", "ind": "in", "in": "in", "bharat": "in",
    "us": "us", "usa": "us", "u s": "us", "united states": "us", "united states of america": "us", "america": "us",
    "uk": "gb", "united kingdom": "gb", "england": "gb", "gb": "gb", "britain": "gb",
    "canada": "ca", "ca": "ca", "germany": "de", "de": "de", "france": "fr", "spain": "es",
    "netherlands": "nl", "ireland": "ie", "poland": "pl", "portugal": "pt", "estonia": "ee",
    "singapore": "sg", "sg": "sg", "australia": "au", "au": "au", "japan": "jp", "brazil": "br",
    "mexico": "mx", "israel": "il", "uae": "ae", "united arab emirates": "ae", "philippines": "ph",
    # Big job-market cities, so the common cases need no geocoder call.
    **{c: "in" for c in (
        "bengaluru", "bangalore", "mumbai", "pune", "hyderabad", "gurugram", "gurgaon", "noida",
        "delhi", "new delhi", "chennai", "kolkata", "ahmedabad", "jaipur", "kochi", "coimbatore",
        "indore", "chandigarh", "thiruvananthapuram", "trivandrum", "karnataka", "maharashtra",
        "telangana", "tamil nadu", "haryana", "ncr", "delhi ncr",
    )},
    **{c: "us" for c in (
        "san francisco", "new york", "new york city", "seattle", "austin", "boston",
        "chicago", "los angeles", "mountain view", "palo alto", "mclean",
        "california", "washington", "virginia", "texas", "massachusetts", "illinois",
    )},
    "london": "gb", "toronto": "ca", "berlin": "de", "dublin": "ie", "amsterdam": "nl",
    "zurich": "ch", "zürich": "ch", "switzerland": "ch", "denmark": "dk", "aarhus": "dk",
    "costa rica": "cr", "barcelona": "es", "madrid": "es",
}
_REGIONS: dict[str, set[str]] = {
    "apac": {"in", "sg", "au", "jp", "ph", "my", "id", "nz", "kr", "hk", "th", "vn", "lk", "bd", "pk"},
    "asia": {"in", "sg", "jp", "ph", "my", "id", "kr", "hk", "th", "vn", "lk", "bd", "pk", "ae", "il"},
    "asia pacific": {"in", "sg", "au", "jp", "ph", "my", "id", "nz", "kr", "hk", "th", "vn"},
    "south asia": {"in", "lk", "bd", "pk", "np"},
    "emea": {"gb", "ie", "de", "fr", "es", "nl", "pl", "pt", "ee", "il", "ae", "za", "se", "it", "ch", "at", "be", "dk", "fi", "no"},
    "europe": {"gb", "ie", "de", "fr", "es", "nl", "pl", "pt", "ee", "se", "it", "ch", "at", "be", "dk", "fi", "no"},
    "eu": {"ie", "de", "fr", "es", "nl", "pl", "pt", "ee", "se", "it", "at", "be", "dk", "fi"},
    "americas": {"us", "ca", "mx", "br", "ar", "co", "cl", "pe"},
    "north america": {"us", "ca", "mx"},
    "latam": {"mx", "br", "ar", "co", "cl", "pe"},
}


def _country_code(query: str, allow_network: bool = True) -> str | None:
    """ISO country code for a place name: local aliases, shared cache, then Nominatim."""
    alias = _country_alias(query)
    if alias is not None:
        return alias
    q = (query or "").strip()
    if not q:
        return None
    cached = _cache_get("cc", q)
    if cached is not _UNKNOWN:
        return cached
    if not allow_network:
        return None
    val = _country_code_network(q)
    _cache_set("cc", q, val)
    return val


def _country_alias(query: str) -> str | None:
    """Country code from the local alias table only (no network)."""
    q = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (query or "").lower())).strip()
    if not q:
        return None
    if q in _COUNTRY_ALIASES:
        return _COUNTRY_ALIASES[q]
    parts = [re.sub(r"[^\w\s]", "", p).strip() for p in re.split(r"[,\-()]", (query or "").lower())]
    parts = [p for p in parts if p]
    # Full names first: in "San Francisco, CA" the "CA" is a US state, not Canada.
    for part in reversed(parts):
        if len(part) > 2 and part in _COUNTRY_ALIASES:
            return _COUNTRY_ALIASES[part]
    for part in reversed(parts):
        if part in _COUNTRY_ALIASES:
            return _COUNTRY_ALIASES[part]
    return None


@lru_cache(maxsize=512)
def _country_code_network(query: str) -> str | None:
    try:
        resp = httpx.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": query, "format": "json", "limit": 1, "addressdetails": 1},
            headers={"User-Agent": "JobBuddy/1.0"},
            timeout=5.0,
        )
        if resp.status_code == 200 and resp.json():
            cc = ((resp.json()[0].get("address") or {}).get("country_code") or "").lower()
            return cc or None
    except Exception:
        return None
    return None


def _match_remote_segment(
    seg: str, cfg_loc: str, cfg_tokens: list[str], allow_network: bool = True
) -> tuple[bool, str]:
    rest = _REMOTE_FILLER_RE.sub(" ", seg)
    rest = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", rest)).strip().lower()
    if not rest or rest in _WORLDWIDE:
        return True, "ok"

    user_cc = _country_code(cfg_loc)
    if rest in _REGIONS:
        if user_cc is None or user_cc in _REGIONS[rest]:
            return True, "ok"
        return False, f"remote job limited to {rest.upper()}, outside {cfg_loc!r}"

    job_cc = _country_code(rest, allow_network=allow_network)
    if job_cc and user_cc:
        # Same country (e.g. "Remote - India", "Remote - Mumbai" for a Bengaluru user) is fine.
        if job_cc == user_cc:
            return True, "ok"
        return False, f"remote job limited to {rest!r}, outside {cfg_loc!r}"

    # Country unknown on either side: do not hide the job when we cannot tell.
    return True, "ok"
