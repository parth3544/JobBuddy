"""
AccioJobs placement portal scraper.

Portal:  https://placement.acciojob.com/jobs/?category=ON_CAMPUS&filter=ALL
API:     https://9gqagpugtm.ap-south-1.awsapprunner.com  (AWS App Runner, NestJS)

Auth:    Custom header  acciojob-dps-token: <jwt>
         NOT Authorization: Bearer, NOT a cookie.

Response shape of /v2/job-drive/job-drives:
  {
    "ONGOING":       [...drives],   ← we take these
    "PRE_QUALIFIED": [...drives],   ← and these
    "CLOSED":        [...drives],   ← skip
    "APPLIED":       [...drives],   ← skip
    "ACCIOJOB_ONLY": [...drives],   ← skip
  }

Drive fields used:
  id, name (company), customRole/role (title), salaryRange, jobLocations,
  skills, jobDescription, shortLink (apply URL), deadline, numPositions,
  isRegistrationOpen, roleType, dpsUserJobDriveStatus.

HOW TO GET THE TOKEN:
  1. Log in to placement.acciojob.com in Chrome.
  2. DevTools → Network tab → XHR/Fetch filter → refresh the page.
  3. Click any request to 9gqagpugtm.ap-south-1.awsapprunner.com.
  4. In Request Headers, copy the value of "acciojob-dps-token".
  5. Settings → AccioJobs Session Token → paste.

Token lifetime: ~1 year (encoded in the JWT exp field).
"""
from __future__ import annotations

import logging
import random
import time
from typing import NamedTuple

import httpx

from app.worker.browser_headers import chrome_json_headers

logger = logging.getLogger(__name__)

PORTAL_URL   = "https://placement.acciojob.com/jobs/?category=ON_CAMPUS&filter=ALL"
_API_BASE    = "https://9gqagpugtm.ap-south-1.awsapprunner.com"
_DRIVES_PATH = "/v2/job-drive/job-drives"

# Only surface drives that are open for applications
_ACTIVE_BUCKETS = {"ONGOING", "PRE_QUALIFIED"}


class JobListing(NamedTuple):
    url: str
    title: str
    company: str
    location: str
    salary: str = ""
    description: str = ""
    score: float = 0.0


def _format_salary(salary_range: dict | None) -> str:
    if not isinstance(salary_range, dict):
        return ""
    lo  = salary_range.get("min") or ""
    hi  = salary_range.get("max") or ""
    note = salary_range.get("comment") or ""
    if lo and hi:
        return f"₹{lo}–₹{hi} LPA{' (' + note + ')' if note else ''}"
    if lo:
        return f"₹{lo}+ LPA"
    if note:
        return note
    return ""


def _format_location(job_locations: list) -> str:
    if not isinstance(job_locations, list):
        return ""
    names = []
    for loc in job_locations:
        if isinstance(loc, dict):
            names.append(loc.get("city") or loc.get("name") or loc.get("location") or "")
        elif isinstance(loc, str):
            names.append(loc)
    return ", ".join(n for n in names if n)


def _format_skills(skills: list) -> str:
    if not isinstance(skills, list):
        return ""
    names = []
    for s in skills:
        if isinstance(s, dict):
            names.append(s.get("name") or s.get("skill") or "")
        elif isinstance(s, str):
            names.append(s)
    return ", ".join(n for n in names if n)


def _score_job(
    drive: dict,
    keywords: list[str],
    location: str | None,
    experience_levels: list[str],
) -> float:
    from app.worker.google_jobs_scraper import _location_score
    from app.worker.job_filters import expand_keywords, level_matches_config

    score = 0.0
    title    = drive.get("title", "")
    combined = f"{title} {drive.get('description', '')} {drive.get('skills_text', '')}".lower()

    expanded = expand_keywords([k.lower() for k in keywords])
    matched  = sum(1 for kw in expanded if kw in combined)
    score   += min(40.0, matched * 5.0)

    if location:
        score += _location_score(drive.get("location", ""), location)

    if experience_levels and title:
        if level_matches_config(title, experience_levels):
            score += 10.0
        else:
            score -= 15.0

    # Bonus: registration still open
    if drive.get("isRegistrationOpen"):
        score += 5.0

    return score


def _parse_drive(raw: dict) -> dict:
    """Flatten a raw drive dict into a normalised scoring dict."""
    title    = raw.get("customRole") or raw.get("role") or "Job Opening"
    company  = raw.get("name") or ""
    location = _format_location(raw.get("jobLocations") or [])
    salary   = _format_salary(raw.get("salaryRange"))
    if not salary:
        # Fallback to stipend
        stip = raw.get("stipend") or (raw.get("stipendDetails") or {}).get("range") or ""
        salary = str(stip) if stip else ""

    desc       = raw.get("jobDescription") or raw.get("assessmentDescription") or ""
    skills_txt = _format_skills(raw.get("skills") or [])
    apply_url  = raw.get("shortLink") or f"{PORTAL_URL}&jobDriveId={raw.get('id', '')}"

    return {
        "id":               raw.get("id", ""),
        "title":            str(title),
        "company":          str(company),
        "location":         str(location),
        "salary":           str(salary),
        "description":      str(desc)[:500],
        "skills_text":      skills_txt,
        "url":              apply_url,
        "isRegistrationOpen": bool(raw.get("isRegistrationOpen")),
        "raw":              raw,
    }


def search_jobs(
    keywords: list[str],
    location: str | None = None,
    max_results: int = 50,
    experience_levels: list[str] | None = None,
    session_token: str | None = None,
    start_page: int = 1,
    _delay: bool = True,
) -> list[JobListing]:
    """
    Scrape AccioJobs placement drives using the authenticated API.

    Without session_token returns [] — discovery falls back to Chrome extension.

    Args:
        keywords:          Search terms for scoring.
        location:          Preferred location for scoring.
        max_results:       Hard cap on returned listings.
        experience_levels: For score adjustment.
        session_token:     JWT value from Settings → AccioJobs Session Token.
        _delay:            Set False in tests.
    """
    if _delay:
        time.sleep(random.uniform(1.0, 2.0))

    headers = chrome_json_headers(
        referer=PORTAL_URL,
        origin="https://placement.acciojob.com",
    )
    # Auth is a custom header — not Authorization and not a cookie.
    # The public endpoint still returns ONGOING/PRE_QUALIFIED drives without a token.
    if session_token:
        headers["acciojob-dps-token"] = session_token

    try:
        resp = httpx.get(
            f"{_API_BASE}{_DRIVES_PATH}",
            params={"page": str(max(1, start_page))},
            headers=headers,
            timeout=20.0,
            follow_redirects=True,
        )
        if resp.status_code in (401, 403) and session_token:
            logger.warning(
                "AccioJobs: token rejected (HTTP %d) — falling back to public drives. "
                "Re-extract from DevTools → Network → 9gqagpugtm… host → acciojob-dps-token header.",
                resp.status_code,
            )
            headers.pop("acciojob-dps-token", None)
            resp = httpx.get(
                f"{_API_BASE}{_DRIVES_PATH}",
                params={"page": str(max(1, start_page))},
                headers=headers,
                timeout=20.0,
                follow_redirects=True,
            )
    except Exception as exc:
        logger.warning("AccioJobs: request failed: %s", exc)
        return []

    if resp.status_code in (401, 403):
        logger.warning(
            "AccioJobs: token rejected (HTTP %d). "
            "Re-extract from DevTools → Network → 9gqagpugtm… host → acciojob-dps-token header.",
            resp.status_code,
        )
        return []
    if resp.status_code != 200:
        logger.warning("AccioJobs: unexpected HTTP %d", resp.status_code)
        return []

    try:
        data = resp.json()
    except Exception as exc:
        logger.warning("AccioJobs: JSON parse error: %s", exc)
        return []

    # Collect ONGOING + PRE_QUALIFIED drives only
    raw_drives: list[dict] = []
    seen_ids: set[str] = set()

    if isinstance(data, dict):
        for bucket in _ACTIVE_BUCKETS:
            for drive in (data.get(bucket) or []):
                drive_id = drive.get("id") or drive.get("_id") or ""
                if drive_id in seen_ids:
                    continue
                seen_ids.add(drive_id)
                raw_drives.append(_parse_drive(drive))
        logger.info(
            "AccioJobs: buckets=%s ongoing=%d pre_qualified=%d closed=%d applied=%d",
            list(data.keys()),
            len(data.get("ONGOING") or []),
            len(data.get("PRE_QUALIFIED") or []),
            len(data.get("CLOSED") or []),
            len(data.get("APPLIED") or []),
        )
    elif isinstance(data, list):
        for drive in data:
            drive_id = drive.get("id") or drive.get("_id") or ""
            if drive_id not in seen_ids:
                seen_ids.add(drive_id)
                raw_drives.append(_parse_drive(drive))

    if not raw_drives:
        logger.info("AccioJobs: no active drives returned")
        return []

    # Score and sort
    for d in raw_drives:
        d["_score"] = _score_job(d, keywords, location, list(experience_levels or []))
    raw_drives.sort(key=lambda d: d["_score"], reverse=True)

    results = []
    for d in raw_drives[:max_results]:
        logger.debug(
            "AccioJobs KEEP score=%.1f: %r @ %r salary=%r loc=%r open=%s",
            d["_score"], d["title"], d["company"], d["salary"],
            d["location"], d["isRegistrationOpen"],
        )
        results.append(JobListing(
            url=d["url"],
            title=d["title"],
            company=d["company"],
            location=d["location"],
            salary=d["salary"],
            description=d["description"],
            score=d["_score"],
        ))

    logger.info("AccioJobs: returning %d active drives", len(results))
    return results
