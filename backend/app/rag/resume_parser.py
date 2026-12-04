"""
Resume Structured Parser — extracts structured fields from plain resume text
using regex heuristics. No LLM needed, no API cost.

Why regex-first?
  - Instantaneous (no API call)
  - Deterministic
  - Covers 90%+ of resumes with standard formatting
  - Reduces tokens sent to the LLM in subsequent calls by pre-populating
    profile fields that the agent would otherwise have to search for

Usage:
    from app.rag.resume_parser import parse_resume
    result = parse_resume(resume_text)
    # result.name, result.email, result.phone, result.skills, ...
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class ParsedResume:
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    skills: list[str] = field(default_factory=list)
    summary: str | None = None
    # Estimated total years of experience (derived from date ranges in work history)
    years_of_experience: int | None = None


def parse_resume(text: str) -> ParsedResume:
    """
    Extract structured fields from plain resume text.
    All fields are best-effort; missing/unparseable fields return None/[].
    """
    result = ParsedResume()
    lines = [l.strip() for l in text.split("\n") if l.strip()]

    result.email = _extract_email(text)
    result.phone = _extract_phone(text)
    result.linkedin_url = _extract_linkedin(text)
    result.github_url = _extract_github(text)
    result.name = _extract_name(lines)
    result.location = _extract_location(text, lines)
    result.skills = _extract_skills(text)
    result.summary = _extract_summary(text)
    result.years_of_experience = _estimate_years_of_experience(text)

    return result


# ─── Field extractors ─────────────────────────────────────────────────────────

def _extract_email(text: str) -> str | None:
    m = re.search(r"[\w.+\-]+@[\w\-]+\.[a-zA-Z]{2,}", text)
    return m.group() if m else None


def _extract_phone(text: str) -> str | None:
    patterns = [
        # +1 (555) 123-4567 or +91 98765 43210
        r"\+?[\d]{1,3}[\s\-]?\(?\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}",
        # 10-digit US number: 5551234567 or 555-123-4567
        r"\b\d{3}[\s.\-]\d{3}[\s.\-]\d{4}\b",
        # 10 digits together
        r"\b\d{10}\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text)
        if m:
            candidate = m.group().strip()
            # Reject year-like values (4 digits alone)
            digits_only = re.sub(r"\D", "", candidate)
            if len(digits_only) >= 10:
                return candidate
    return None


def _extract_linkedin(text: str) -> str | None:
    m = re.search(
        r"(?:linkedin\.com/in/|linkedin\.com/profile/)([A-Za-z0-9\-_]+)",
        text, re.IGNORECASE,
    )
    if m:
        return f"https://linkedin.com/in/{m.group(1)}"
    return None


def _extract_github(text: str) -> str | None:
    m = re.search(r"github\.com/([A-Za-z0-9\-_]+)", text, re.IGNORECASE)
    if m:
        username = m.group(1)
        # Ignore common path segments that aren't usernames
        if username.lower() not in {"repos", "issues", "pull", "blob", "tree"}:
            return f"https://github.com/{username}"
    return None


def _extract_name(lines: list[str]) -> str | None:
    """
    The name is usually the very first non-empty line of a resume.
    We validate it looks like a name: 2–4 words, no digits, no special chars.
    """
    for line in lines[:6]:
        # Skip lines that look like contact info or section headers
        if re.search(r"[@/|0-9\[\]]", line):
            continue
        if len(line) > 60 or len(line) < 3:
            continue
        words = line.split()
        if 1 <= len(words) <= 5:
            # Each word should start with a capital (name-like)
            if all(w[0].isupper() for w in words if len(w) > 1):
                return line
    return None


def _extract_location(text: str, lines: list[str]) -> str | None:
    """
    Match "City, ST" pattern (two-letter state code) in the first 8 lines.
    Many resumes put contact info on a single pipe-separated line:
    "email | phone | City, ST | linkedin" — we split on "|" and check each segment.
    """
    pattern = r"\b([A-Z][a-zA-Z\s]{1,25}),\s*([A-Z]{2})\b"
    for line in lines[:8]:
        if "http" in line.lower():
            continue
        # For pipe-separated contact lines, check each segment independently
        segments = [s.strip() for s in line.split("|")] if "|" in line else [line]
        for seg in segments:
            if "@" in seg:
                continue
            m = re.search(pattern, seg)
            if m:
                return m.group().strip()
    return None


SKILL_LABEL_RE = re.compile(r"^[A-Za-z][A-Za-z &/+\-]{1,30}:\s*")


def _extract_skills(text: str) -> list[str]:
    """
    Look for a skills / technologies / stack section and parse the contents.
    """
    # Find the section
    section_match = re.search(
        r"(?:^|\n)(?:skills?|technical skills?|technologies?|tech stack|core competencies)"
        r"[:\s]*\n(.*?)(?:\n\n|\n(?=[A-Z][A-Z\s]{3,}\n)|\Z)",
        text, re.IGNORECASE | re.DOTALL,
    )
    if not section_match:
        return []

    raw = section_match.group(1)
    # Split on common delimiters
    items = re.split(r"[,|•·\n]+", raw)
    skills = []
    for item in items:
        # Remove bullets and extra whitespace
        s = re.sub(r"^[\s\-•·]+", "", item).strip()
        # Drop a sub-label like "Languages:" / "Frameworks/Libraries:" — it was
        # kept as part of the first skill ("Languages: Java") and became a job
        # search keyword.
        s = SKILL_LABEL_RE.sub("", s).strip()
        if 1 < len(s) < 50 and not re.search(r"^\d+$", s):
            skills.append(s)

    return skills[:40]  # Cap to avoid noise


def _extract_summary(text: str) -> str | None:
    """
    Extract the professional summary / objective paragraph.
    """
    m = re.search(
        r"(?:^|\n)(?:summary|professional summary|objective|about me|profile)"
        r"[:\s]*\n(.*?)(?:\n\n|\n(?=[A-Z][A-Z\s]{3,}\n)|\Z)",
        text, re.IGNORECASE | re.DOTALL,
    )
    if m:
        summary = m.group(1).strip()
        if len(summary) > 30:
            return summary[:600]
    return None


def _estimate_years_of_experience(text: str) -> int | None:
    """
    Scan the resume for 4-digit years and estimate total experience span.
    Simple heuristic: max_year - min_year from work history.
    """
    years = [int(y) for y in re.findall(r"\b(20[0-2]\d|19[8-9]\d)\b", text)]
    if len(years) < 2:
        return None
    span = max(years) - min(years)
    # Sanity check: ignore unrealistic spans
    if 0 < span <= 50:
        return span
    return None
