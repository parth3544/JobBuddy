"""
Job enricher — ETL Transform step.

After a scraper (Extract) discovers a job URL with basic data, this module
visits the actual job detail page and extracts structured fields:
  - skills:          list of matched technology/skill keywords
  - salary:          normalized salary text (replaces search-result snippet)
  - experience:      required years as a string ("2-5 years", "3+ years")
  - job_type:        "full-time" | "part-time" | "contract" | "internship"
  - location:        enriched location (may be more specific than search result)
  - description:     full job description text (truncated to 8000 chars)

The Load step (`enrich_queued_job_task` in tasks.py) then re-applies search
config filters against this richer data before marking the job as "queued".

Extraction order (each stage fills in what the previous couldn't):
  1. Source-specific BS4 parsers (Naukri, Internshala, Wellfound)
  2. Generic visible-text extraction with regex patterns
  3. Skill vocabulary matching across the full description text
"""
from __future__ import annotations

import json
import re
import logging
from typing import TypedDict

import httpx
from bs4 import BeautifulSoup, Tag

logger = logging.getLogger(__name__)

# ─── Typed result ─────────────────────────────────────────────────────────────

class EnrichedJob(TypedDict, total=False):
    skills: list[str]
    salary: str | None
    experience: str | None    # "2-5 years", "3+ years", "fresher"
    job_type: str | None      # "full-time" | "part-time" | "contract" | "internship"
    location: str | None
    description: str | None   # full description, ≤8000 chars


# ─── Skill vocabulary ─────────────────────────────────────────────────────────
# Matched case-insensitively with whole-word boundaries.
# Ordered from longest to shortest to prefer "next.js" over "js".

_SKILLS: list[str] = [
    # Languages
    "python", "javascript", "typescript", "java", "golang", "go", "rust",
    "c++", "c#", "ruby", "php", "kotlin", "swift", "scala", "r", "matlab",
    "perl", "haskell", "elixir", "erlang", "dart", "lua", "objective-c",
    # Frontend frameworks
    "react native", "react", "vue.js", "vue", "angular", "svelte",
    "next.js", "nextjs", "nuxt.js", "nuxt", "gatsby", "remix",
    "redux", "mobx", "zustand", "recoil",
    # Backend frameworks
    "fastapi", "django", "flask", "express", "nestjs", "spring boot", "spring",
    "rails", "laravel", "gin", "fiber", "echo", "actix", "phoenix",
    "asp.net", ".net core", ".net", "node.js", "nodejs",
    # Styling
    "tailwind css", "tailwind", "bootstrap", "material ui", "chakra ui",
    "sass", "scss", "less", "styled-components",
    # Databases
    "postgresql", "postgres", "mysql", "mariadb", "mongodb", "redis",
    "elasticsearch", "sqlite", "oracle", "ms sql", "sql server",
    "dynamodb", "cassandra", "neo4j", "influxdb", "clickhouse",
    "supabase", "firebase", "fauna",
    # Cloud & DevOps
    "amazon web services", "aws", "google cloud platform", "google cloud", "gcp",
    "microsoft azure", "azure", "docker", "kubernetes", "k8s", "terraform",
    "ansible", "puppet", "chef", "helm", "istio", "prometheus", "grafana",
    "cloudflare", "vercel", "netlify", "heroku", "digitalocean",
    "github actions", "gitlab ci", "circle ci", "jenkins", "travis ci",
    # Data & ML
    "machine learning", "deep learning", "natural language processing", "nlp",
    "computer vision", "llm", "generative ai", "gen ai",
    "pandas", "numpy", "scikit-learn", "tensorflow", "pytorch", "keras",
    "apache spark", "spark", "apache kafka", "kafka", "airflow", "dbt",
    "tableau", "power bi", "looker", "metabase", "superset",
    "langchain", "hugging face", "transformers",
    # Messaging / APIs
    "graphql", "rest", "grpc", "websocket", "rabbitmq", "celery",
    "nginx", "apache", "oauth", "jwt", "openapi", "swagger",
    # Testing
    "jest", "pytest", "cypress", "selenium", "playwright", "junit",
    # Methodologies
    "microservices", "event-driven", "serverless", "agile", "scrum",
    # Tools
    "git", "github", "gitlab", "jira", "confluence", "linux", "bash",
    "postman", "figma", "storybook",
]

# Build a single alternation regex for efficient matching
_SKILL_RE = re.compile(
    r'\b(' + '|'.join(re.escape(s) for s in sorted(_SKILLS, key=len, reverse=True)) + r')\b',
    re.IGNORECASE,
)


def _normalize_location(location: str | None) -> str | None:
    """
    Normalize a location string to 'City, Region' format.
    Returns None if input is empty/None.
    """
    if not location:
        return None
    loc = location.strip()
    # Remote signals
    if re.search(r'\bremote\b|\bwork\s+from\s+home\b|\bwfh\b|\bvirtual\b', loc, re.IGNORECASE):
        return "Remote"
    # Remove redundant country suffixes (keep city + state/region)
    loc = re.sub(r',?\s*Republic\s+Of\s+India', '', loc, flags=re.IGNORECASE)
    loc = re.sub(r',?\s*\bIN\b$', '', loc, flags=re.IGNORECASE)
    loc = re.sub(r',?\s*India$', '', loc, flags=re.IGNORECASE)
    # Normalize Gurugram ↔ Gurgaon
    loc = re.sub(r'\bGurugram\b', 'Gurgaon', loc, flags=re.IGNORECASE)
    # Collapse extra spaces and trailing commas
    loc = re.sub(r'\s+', ' ', loc).strip().strip(',').strip()
    return loc or None


def _extract_skills(text: str) -> list[str]:
    """Return unique skills found in text, preserving canonical casing."""
    found: dict[str, str] = {}  # lower → canonical
    canonical = {s.lower(): s for s in _SKILLS}
    for m in _SKILL_RE.finditer(text):
        key = m.group(1).lower()
        if key not in found:
            found[key] = canonical.get(key, m.group(1))
    return list(found.values())


# ─── Salary regex ─────────────────────────────────────────────────────────────

_SALARY_PATTERNS: list[re.Pattern] = [
    # Indian: ₹2-4 LPA, 2-4 Lacs PA, 12L-18L, "Not Disclosed"
    re.compile(
        r'(?:₹|Rs\.?\s*|INR\s*)[\d,]+(?:\.\d+)?\s*[-–to]+\s*[\d,]+(?:\.\d+)?\s*'
        r'(?:L(?:acs?|akhs?)?|K|k)?(?:\s*(?:PA|LPA|CTC|per\s*annum|per\s*year))?',
        re.IGNORECASE,
    ),
    re.compile(
        r'[\d,]+(?:\.\d+)?\s*[-–to]+\s*[\d,]+(?:\.\d+)?\s*'
        r'(?:L(?:acs?|akhs?)?|LPA|lpa|lacs?\s*per\s*annum)',
        re.IGNORECASE,
    ),
    # USD: $90,000-$120,000 / $90k-$120k
    re.compile(
        r'\$\s*[\d,]+(?:\.\d+)?[kK]?\s*[-–to]+\s*\$?\s*[\d,]+(?:\.\d+)?[kK]?'
        r'(?:\s*(?:per\s*year|annually|\/yr|\/year))?',
        re.IGNORECASE,
    ),
    # Monthly with currency: ₹25K–₹35K a month, ₹15,000-25,000/month, $3,000/month
    re.compile(
        r'(?:₹|\$|Rs\.?\s*)[\d,]+(?:\.\d+)?[kKmM]?\s*(?:[-–]\s*(?:₹|\$|Rs\.?\s*)?[\d,]+(?:\.\d+)?[kKmM]?)?\s*'
        r'(?:per\s*month|/\s*month|a\s*month)',
        re.IGNORECASE,
    ),
    # Monthly without currency: 20k/month, 20,000 per month, 20k per month
    re.compile(
        r'\b[\d,]+(?:\.\d+)?[kK]\s*(?:[-–]\s*[\d,]+(?:\.\d+)?[kK])?\s*'
        r'(?:per\s*month|/\s*month|a\s*month)\b',
        re.IGNORECASE,
    ),
]


def _clean_salary(raw: str | None) -> str | None:
    """Normalize scraped salary text and strip duplicated spans or trailing nav noise."""
    if not raw:
        return None
    s = re.sub(r'\s+', ' ', raw).strip()
    # Strip trailing Internshala/card noise accidentally concatenated into salary containers
    s = re.split(r'(?:Work from Home|Internship in\b|full[- ]?time\b|part[- ]?time\b)', s, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    # Deduplicate concatenated salary spans like "₹ 3,00,000 - 4,00,000₹ 3,00,000 - 4,00,000 /year"
    dup_m = re.match(r'^((?:₹|Rs\.?|\$)\s*[\d,.]+\s*[-–]\s*[\d,.]+)\s*(.+)$', s)
    if dup_m:
        first_part, rest = dup_m.group(1).strip(), dup_m.group(2).strip()
        if rest.startswith(first_part[:6]) or "₹" in rest or "$" in rest:
            s = rest
    return s or None


def _extract_salary(text: str) -> str | None:
    for pat in _SALARY_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(0).strip()
    # Check "not disclosed" / "competitive" as fallback signals
    if re.search(r'\bnot\s+disclosed\b|\bconfidential\b', text, re.IGNORECASE):
        return "Not Disclosed"
    return None


# ─── Experience regex ─────────────────────────────────────────────────────────

_EXP_RE = re.compile(
    # G1, G2: explicit range  "2-5 years", "3–7 yrs", "3 to 5 years"
    r'(\d+)\s*(?:[-–]|\bto\b)\s*(\d+)\s*(?:years?|yrs?)\b'
    # G3: N+ pattern  "10+ years of experience"
    r'|(\d+)\s*\+\s*(?:years?|yrs?)\s*(?:of\s*)?(?:experience|exp)?\b'
    # G4: "minimum / min / at least / more than / over / greater than / no less than N years"
    r'|(?:minimum|min\.?|at\s+least|more\s+than|over|greater\s+than|no\s+less\s+than)\s*(\d+)\s*(?:years?|yrs?)\b'
    # G5: "N years or more / minimum / plus / and above / experience required"
    r'|(\d+)\s*(?:years?|yrs?)\s*(?:or\s+more|minimum|min\.?|plus|\+|and\s+above)\b'
    # G6: plain "N years of [software engineering] experience"
    r'|(\d+)\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[\w-]+\s+){0,3}(?:experience|exp)\b'
    # fresher / zero-experience / entry-level (no capture group)
    r'|(?:freshers?|0\s*years?\s*(?:of\s*)?experience|entry[- ]?level|new\s+grad(?:uate)?)',
    re.IGNORECASE,
)

_NON_REQ_EXP_CONTEXT = re.compile(
    r'\b(founded|ago|sabbatical|anniversary|vesting|cliff|warranty|established|since)\b',
    re.IGNORECASE,
)
_PREFERRED_EXP_CONTEXT = re.compile(
    r'\b(preferred|nice\s+to\s+have|bonus|plus|ideal(?:ly)?)\b',
    re.IGNORECASE,
)


def _match_to_exp_tuple(m: re.Match) -> tuple[int, str]:
    """Return (min_years, formatted_label) for a single _EXP_RE match."""
    if m.group(1) and m.group(2):
        return int(m.group(1)), f"{m.group(1)}-{m.group(2)} years"
    if m.group(3):
        return int(m.group(3)), f"{m.group(3)}+ years"
    if m.group(4):
        return int(m.group(4)), f"Min {m.group(4)} years"
    if m.group(5):
        return int(m.group(5)), f"{m.group(5)}+ years"
    if m.group(6):
        return int(m.group(6)), f"{m.group(6)}+ years"
    return 0, "Fresher"


def _extract_experience(text: str) -> str | None:
    if not text:
        return None
    required_hits: list[tuple[int, str]] = []
    preferred_hits: list[tuple[int, str]] = []
    for m in _EXP_RE.finditer(text):
        ctx_start = max(0, m.start() - 60)
        ctx_end = min(len(text), m.end() + 60)
        ctx = text[ctx_start:ctx_end]
        if _NON_REQ_EXP_CONTEXT.search(ctx):
            continue
        item = _match_to_exp_tuple(m)
        if _PREFERRED_EXP_CONTEXT.search(ctx):
            preferred_hits.append(item)
        else:
            required_hits.append(item)

    pool = required_hits or preferred_hits
    if not pool:
        return None
    # Prefer the strongest minimum requirement (avoids an early "1 year" perk masking "4+ years")
    return max(pool, key=lambda x: x[0])[1]


# ─── Job type regex ───────────────────────────────────────────────────────────

_JOBTYPE_RE = re.compile(
    r'\b(full[- ]?time|part[- ]?time|contract|freelance|intern(?:ship)?|temporary|permanent)\b',
    re.IGNORECASE,
)

_JOBTYPE_NORM = {
    "full-time": "full-time", "fulltime": "full-time", "full time": "full-time",
    "part-time": "part-time", "parttime": "part-time", "part time": "part-time",
    "contract": "contract", "freelance": "contract",
    "internship": "internship", "intern": "internship",
    "temporary": "contract", "permanent": "full-time",
}


def _extract_job_type(text: str) -> str | None:
    m = _JOBTYPE_RE.search(text)
    if m:
        raw = m.group(1).lower().replace(" ", "-")
        return _JOBTYPE_NORM.get(raw, raw)
    return None


# ─── Generic text extractor ───────────────────────────────────────────────────

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Accept-Encoding": "gzip, deflate, br",
}


def _visible_text(html: str) -> str:
    """Strip scripts/styles, return plain text from HTML."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "meta", "head"]):
        tag.decompose()
    return " ".join(soup.get_text(separator=" ").split())


def _looks_binary(text: str) -> bool:
    """
    True if the body is clearly not text — an undecoded compressed response,
    a PDF, etc. Storing such bodies as descriptions corrupts the UI.
    Real HTML/text is overwhelmingly ASCII; binary blobs decode to ~50% non-ASCII.
    """
    if not text:
        return False
    sample = text[:4000]
    non_ascii = sum(1 for ch in sample if ord(ch) > 127 or (ord(ch) < 32 and ch not in "\t\n\r"))
    return non_ascii / len(sample) > 0.2


def _fetch_html_with_status(url: str, timeout: int = 15) -> tuple[str | None, int | None]:
    """Fetch a page. Returns (text, http_status); text is None when unusable."""
    try:
        with httpx.Client(headers=_BROWSER_HEADERS, timeout=timeout, follow_redirects=True) as client:
            resp = client.get(url)
            status = resp.status_code
            if status >= 400:
                logger.warning("enrich fetch HTTP %d for %s", status, url)
                return None, status
            ctype = resp.headers.get("content-type", "")
            if ctype and not any(t in ctype for t in ("text/", "html", "xml", "json")):
                logger.warning("enrich fetch non-text content-type %r for %s", ctype, url)
                return None, status
            if _looks_binary(resp.text):
                logger.warning("enrich fetch returned binary body for %s — discarded", url)
                return None, status
            return resp.text, status
    except Exception as exc:
        logger.warning("enrich fetch failed %s: %s", url, exc)
        return None, None


def _fetch_html(url: str, timeout: int = 15) -> str | None:
    return _fetch_html_with_status(url, timeout)[0]


# ─── Closed / expired detection ───────────────────────────────────────────────
# Signals that a posting is no longer accepting applications. Checked against
# the first ~3k chars of visible text (header/banner area).

_CLOSED_SIGNALS = [
    r'\bno\s+longer\s+(?:accepting|taking|reviewing)\s+(?:applications?|responses?)\b',
    r'\bnot\s+accepting\s+(?:any\s+more\s+)?(?:applications?|responses?)\b',
    r'\bapplications?\s+(?:are\s+|is\s+)?closed\b',
    r'\bthis\s+(?:job|position|role|listing|opening|vacancy)\s+(?:has\s+been\s+|is\s+)?(?:closed|filled|expired|deactivated)\b',
    r'\bposition\s+(?:has\s+been\s+)?filled\b',
    r'\bjob\s+(?:has\s+)?expired\b',
    r'\bapplication\s+deadline\s+(?:has\s+)?passed\b',
    r'\bsorry,?\s+this\s+(?:job|position)\s+is\s+no\s+longer\s+available\b',
    r'\bthis\s+(?:job|listing)\s+is\s+no\s+longer\s+active\b',
    r'\bhiring\s+(?:for\s+this\s+\w+\s+)?is\s+(?:closed|complete|over)\b',
    r'\bthe\s+form\s+.{0,40}\s+is\s+no\s+longer\s+accepting\b',
]
_CLOSED_RE = re.compile("|".join(_CLOSED_SIGNALS), re.IGNORECASE)


def detect_closed(visible_text: str) -> bool:
    """True if page text clearly says the posting is closed/expired."""
    if not visible_text:
        return False
    return bool(_CLOSED_RE.search(visible_text[:3000]))


def check_job_closed(url: str, timeout: int = 15) -> bool | None:
    """
    Lightweight re-validation for already-queued jobs.

    Returns True (confirmed closed / dead link), False (looks open),
    or None (couldn't determine — network error, auth wall, etc.).
    """
    if "linkedin.com" in url:
        return None  # auth-walled; guest fetch can't tell open from closed
    html, status = _fetch_html_with_status(url, timeout=timeout)
    if status in (404, 410):
        return True
    if html is None:
        return None
    return detect_closed(_visible_text(html))


# ─── Source-specific parsers ──────────────────────────────────────────────────

def _parse_naukri(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    out: dict = {}

    # Skills
    skill_tags = soup.select(".key-skill span, #keySkillDiv span, .chipWrapper span")
    if skill_tags:
        out["skills_raw"] = [s.get_text(strip=True) for s in skill_tags if s.get_text(strip=True)]

    # Salary
    sal = soup.select_one(".salary-text, [data-id='salaryLabel']")
    if sal:
        out["salary_raw"] = sal.get_text(strip=True)

    # Experience
    exp = soup.select_one(".exp-text, [data-id='experienceLabel']")
    if exp:
        out["exp_raw"] = exp.get_text(strip=True)

    # Description
    desc = soup.select_one("#job-description, .dang-inner-html, .job-desc")
    if desc:
        out["desc_raw"] = desc.get_text(separator=" ", strip=True)

    # Location
    loc = soup.select_one(".loc span, [data-id='locLabel']")
    if loc:
        out["loc_raw"] = loc.get_text(strip=True)

    return out


def _parse_internshala(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    for noise in soup.select("nav, footer, header, aside, [class*='footer'], [class*='nav'], [class*='breadcrumb'], [class*='similar'], [class*='related']"):
        noise.decompose()
    out: dict = {}

    # Skills
    skill_tags = soup.select(".round_tabs span, .skills_section span, .skill-chip")
    if skill_tags:
        out["skills_raw"] = [s.get_text(strip=True) for s in skill_tags if s.get_text(strip=True)]

    # Stipend / salary (internships show stipend, full-time shows CTC)
    stip = soup.select_one(".stipend, .salary, [class*='ctc'], [class*='stipend']")
    if stip:
        cleaned = _clean_salary(stip.get_text(" ", strip=True))
        if cleaned:
            out["salary_raw"] = cleaned

    # Experience — look for the structured detail row, NOT .duration (that's internship length)
    # Internshala detail rows follow pattern: label div + value div inside .detail-row or similar
    for detail_row in soup.select(".detail-row, .job-detail-item, [class*='detail_item']"):
        label_el = detail_row.select_one("[class*='label'], [class*='heading'], dt, strong, b")
        value_el = detail_row.select_one("[class*='value'], [class*='content'], dd")
        if not label_el or not value_el:
            continue
        label = label_el.get_text(strip=True).lower().rstrip(":")
        if any(x in label for x in ("experience", "exp", "year")):
            out["exp_raw"] = value_el.get_text(strip=True)

    # Description — try both internship and full-time job selectors
    desc = soup.select_one(
        "#about-the-internship, #about-the-job, "
        ".about-internship, .about-job, "
        ".job_description, .internship_details, "
        "[class*='job-description'], [class*='about-section'], "
        "[id*='job-desc'], [id*='about']"
    )
    if desc:
        # Strip login prompts and "earn certifications" ads embedded in the description block
        for noise in desc.select("[class*='login'], [class*='signup'], [class*='certification'], [class*='register']"):
            noise.decompose()
        out["desc_raw"] = desc.get_text(separator=" ", strip=True)[:6000]

    return out


def _parse_wellfound(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    out: dict = {}

    # Compensation
    comp = soup.select_one("[class*='compensation'], [class*='salary']")
    if comp:
        out["salary_raw"] = comp.get_text(strip=True)

    # Description
    desc = soup.select_one("[class*='jobDescription'], [class*='description']")
    if desc:
        out["desc_raw"] = desc.get_text(separator=" ", strip=True)

    return out


def _parse_indeed(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    out: dict = {}

    desc = soup.select_one("#jobDescriptionText, .jobsearch-jobDescriptionText")
    if desc:
        out["desc_raw"] = desc.get_text(separator=" ", strip=True)

    sal = soup.select_one("[class*='salary'], [data-testid='jobsearch-JobInfoHeader-salary']")
    if sal:
        out["salary_raw"] = sal.get_text(strip=True)

    return out


_LINKEDIN_SENIORITY_MAP: dict[str, str] = {
    "internship": "Internship",
    "entry level": "0-2 years",
    "associate": "1-3 years",
    "mid-senior level": "3-6 years",
    "director": "8+ years",
    "executive": "10+ years",
}


def _linkedin_guest_url(url: str) -> str | None:
    """Convert a LinkedIn job view URL to the public guest jobPosting endpoint."""
    m = re.search(r'-(\d{7,})(?:[/?#]|$)', url) or re.search(r'/jobs/view/(\d+)', url)
    if not m:
        return None
    return f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{m.group(1)}"


def _parse_linkedin(html: str) -> dict:
    """Parse LinkedIn guest jobPosting HTML for description, seniority, and job type."""
    soup = BeautifulSoup(html, "lxml")
    out: dict = {}

    desc = soup.select_one(".show-more-less-html__markup, .description__text")
    if desc:
        for noise in desc.select("script, style, button"):
            noise.decompose()
        text = desc.get_text(separator=" ", strip=True)
        if text:
            out["desc_raw"] = text[:8000]

    for item in soup.select(".description__job-criteria-item"):
        header = item.select_one(".description__job-criteria-subheader")
        val = item.select_one(".description__job-criteria-text")
        if not header or not val:
            continue
        label = header.get_text(strip=True).lower()
        value = val.get_text(strip=True)
        if not value or value.lower() == "not applicable":
            continue
        if "seniority" in label:
            out["exp_raw"] = _LINKEDIN_SENIORITY_MAP.get(value.lower(), value)
        elif "employment type" in label:
            out["job_type_raw"] = value

    return out


# ─── Generic label-aware extractor ───────────────────────────────────────────
# Reads HTML structure before falling back to flat regex.
# Priority: JSON-LD → <dl>/<dt>/<dd> → <table> → bold/strong inline labels →
#           adjacent sibling pairs → flat-text regex.

_SALARY_LABELS = frozenset({
    "salary", "compensation", "pay", "ctc", "cost to company", "package",
    "stipend", "remuneration", "annual salary", "salary range", "salary band",
    "pay range", "offered salary", "base salary", "total compensation",
    "pay scale", "fixed salary", "gross salary", "annual pay", "lpa",
})
_EXP_LABELS = frozenset({
    "experience", "experience required", "years of experience", "exp",
    "required experience", "minimum experience", "work experience",
    "experience needed", "years required", "professional experience",
    "total experience", "relevant experience",
})
_LOC_LABELS = frozenset({
    "location", "office location", "work location", "city", "place of work",
    "job location", "work city", "working location", "site", "office",
    "base location", "work from",
})
_JOBTYPE_LABELS = frozenset({
    "job type", "employment type", "work type", "type of employment",
    "contract type", "job category", "employment", "work arrangement",
    "type", "schedule", "shift type",
})


def _norm_label(s: str) -> str:
    return re.sub(r'[^a-z0-9 ]', '', s.strip().lower())


def _label_to_field(label: str) -> str | None:
    """Map a normalised label string to a parsed-dict key."""
    for token in _SALARY_LABELS:
        if token in label:
            return "salary_raw"
    for token in _EXP_LABELS:
        if token in label:
            return "exp_raw"
    for token in _LOC_LABELS:
        if token in label:
            return "loc_raw"
    for token in _JOBTYPE_LABELS:
        if token in label:
            return "job_type_raw"
    return None


def _parse_jsonld(soup: BeautifulSoup) -> dict:
    """Extract fields from schema.org/JobPosting JSON-LD blocks."""
    out: dict = {}
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            raw = script.string or ""
            data = json.loads(raw)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        if data.get("@type") not in ("JobPosting", "JobPosition"):
            continue

        # Description
        if not out.get("desc_raw") and data.get("description"):
            out["desc_raw"] = re.sub(r"<[^>]+>", " ", str(data["description"]))[:8000]

        # Employment type
        if not out.get("job_type_raw") and data.get("employmentType"):
            et = data["employmentType"]
            out["job_type_raw"] = et if isinstance(et, str) else " ".join(et)

        # Location
        if not out.get("loc_raw"):
            loc = data.get("jobLocation") or {}
            if isinstance(loc, list):
                loc = loc[0] if loc else {}
            addr = loc.get("address") or {}
            if isinstance(addr, dict):
                city = addr.get("addressLocality", "")
                region = addr.get("addressRegion", "")
                country = addr.get("addressCountry", "")
                loc_str = ", ".join(p for p in [city, region, country] if p)
                if loc_str:
                    out["loc_raw"] = loc_str
            elif isinstance(addr, str) and addr:
                out["loc_raw"] = addr

        # Salary
        if not out.get("salary_raw"):
            bs = data.get("baseSalary") or {}
            if isinstance(bs, dict):
                val = bs.get("value") or {}
                if isinstance(val, dict):
                    lo = val.get("minValue", "")
                    hi = val.get("maxValue", "")
                    value = val.get("value", "")
                    cur = (bs.get("currency") or "")
                    if lo and hi:
                        out["salary_raw"] = f"{cur}{lo}-{hi}"
                    elif value:
                        out["salary_raw"] = f"{cur}{value}"
            elif isinstance(bs, str) and bs:
                out["salary_raw"] = bs

        # Experience requirements
        if not out.get("exp_raw"):
            er = data.get("experienceRequirements") or {}
            if isinstance(er, dict):
                months = er.get("monthsOfExperience")
                if months:
                    yrs = int(months) // 12
                    out["exp_raw"] = f"{yrs}+ years" if yrs else "Fresher"
            elif isinstance(er, str) and er:
                out["exp_raw"] = er
        break  # first JobPosting block is enough
    return out


def _parse_labeled_html(soup: BeautifulSoup) -> dict:
    """
    Structural extraction: definition lists → tables → inline bold/strong labels
    → adjacent sibling pairs.  Fills in what JSON-LD didn't cover.
    """
    out: dict = {}

    def _set(field: str, value: str) -> None:
        if field and value and not out.get(field):
            out[field] = value.strip()

    # ── 1. <dl> / <dt> / <dd> ────────────────────────────────────────────────
    for dt in soup.find_all("dt"):
        label = _norm_label(dt.get_text())
        field = _label_to_field(label)
        if not field:
            continue
        dd = dt.find_next_sibling("dd")
        if dd:
            _set(field, dd.get_text(separator=" ", strip=True))

    # ── 2. <table> rows: first cell = label, second cell = value ─────────────
    for tr in soup.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        label = _norm_label(cells[0].get_text())
        field = _label_to_field(label)
        if field:
            _set(field, cells[1].get_text(separator=" ", strip=True))

    # ── 3. <strong> / <b> inline labels: "<strong>Salary:</strong> £40k" ─────
    for tag in soup.find_all(["strong", "b", "label", "span"]):
        label = _norm_label(tag.get_text())
        field = _label_to_field(label)
        if not field:
            continue
        # Value is the next sibling text node or next element
        nxt = tag.next_sibling
        if nxt and isinstance(nxt, str) and nxt.strip():
            _set(field, nxt.strip().lstrip(":").strip())
        elif nxt and hasattr(nxt, "get_text"):
            _set(field, nxt.get_text(strip=True))  # type: ignore[union-attr]
        else:
            parent_text = (tag.parent or tag).get_text(separator=" ", strip=True)
            suffix = parent_text[len(tag.get_text()):].lstrip(":").strip()
            if suffix:
                _set(field, suffix)

    # ── 4. Adjacent sibling divs/spans: label div followed by value div ───────
    for el in soup.find_all(["div", "li", "span", "p"]):
        children = [c for c in el.children if isinstance(c, Tag)]
        if len(children) < 2:
            continue
        label = _norm_label(children[0].get_text())
        field = _label_to_field(label)
        if field:
            _set(field, children[1].get_text(separator=" ", strip=True))

    return out


def _parse_generic_labels(html: str) -> dict:
    """
    Full generic structured extraction pipeline.
    Returns parsed dict in the same format as source-specific parsers.
    """
    soup = BeautifulSoup(html, "lxml")

    # JSON-LD first (most reliable when present)
    out = _parse_jsonld(soup)

    # Strip navigation, header, footer, and sidebars before DOM label/description extraction
    for noise in soup.select("nav, footer, header, aside, [class*='footer'], [class*='nav'], [class*='breadcrumb']"):
        noise.decompose()

    # DOM label traversal fills in whatever JSON-LD missed
    labeled = _parse_labeled_html(soup)
    for k, v in labeled.items():
        if v and not out.get(k):
            out[k] = v

    # Job description: prefer a clearly scoped block over full-page text
    if not out.get("desc_raw"):
        desc_el = soup.select_one(
            "[class*='description'], [class*='job-detail'], [class*='jobDetail'], "
            "[class*='job_description'], [class*='posting-description'], "
            "[id*='description'], [id*='job-detail'], "
            "article, [role='main'], main"
        )
        if desc_el:
            # Remove nav/footer noise and style/script tags inside the selected block
            for noise in desc_el.select(
                "style, script, nav, footer, header, aside, "
                "[class*='related'], [class*='sidebar']"
            ):
                noise.decompose()
            out["desc_raw"] = desc_el.get_text(separator=" ", strip=True)[:8000]

    return out


_SOURCE_PARSERS = {
    "naukri": _parse_naukri,
    "internshala": _parse_internshala,
    "wellfound": _parse_wellfound,
    "indeed": _parse_indeed,
    "linkedin": _parse_linkedin,
}


# ─── Main enrichment function ─────────────────────────────────────────────────

def enrich_job(
    url: str,
    source: str,
    existing_description: str | None = None,
    existing_salary: str | None = None,
    existing_experience: str | None = None,
    timeout: int = 15,
    pre_fetched_html: str | None = None,
) -> EnrichedJob:
    """
    Fetch the job detail page and return structured enriched data.

    Falls back gracefully: if the page can't be fetched, extracts skills from
    existing_description and existing_salary to still return something useful.

    Pass pre_fetched_html to skip the fetch step (e.g. when the caller already
    used a Playwright-capable scraper to get the fully rendered HTML).
    """
    result: EnrichedJob = {}
    html: str | None = pre_fetched_html  # use caller-supplied HTML if provided

    if html is None:
        fetch_url = _linkedin_guest_url(url) if "linkedin.com" in url else url
        if fetch_url:
            html, http_status = _fetch_html_with_status(fetch_url, timeout=timeout)
            if http_status in (404, 410):
                # Dead link — the posting was taken down. Don't queue noise.
                result["closed"] = True
                logger.info("enrich_job CLOSED (HTTP %d): %s", http_status, url[:80])
                return result

    # ── 1. Source-specific parser (highest precision for known sites) ─────────
    parsed: dict = {}
    if html and source in _SOURCE_PARSERS:
        try:
            parsed = _SOURCE_PARSERS[source](html)
        except Exception as exc:
            logger.debug("source parser %s failed: %s", source, exc)

    # ── 2. Generic label-aware parser (fills in whatever source parser missed) ─
    if html:
        try:
            generic = _parse_generic_labels(html)
            for key, val in generic.items():
                if val and not parsed.get(key):
                    parsed[key] = val
        except Exception as exc:
            logger.debug("generic label parser failed: %s", exc)

    # ── 3. Full visible text (fallback for regex patterns) ────────────────────
    full_text = ""
    if html:
        full_text = _visible_text(html)
    elif existing_description:
        full_text = existing_description

    # ── Skills ────────────────────────────────────────────────────────────────
    # Use ONLY the job description for skill extraction — not the full page.
    # Full page includes navigation, related-jobs sidebars, and footer links
    # which cause keyword stuffing (e.g. "machine learning" appearing on a PHP job).
    skill_source = parsed.get("desc_raw") or existing_description or full_text

    if parsed.get("skills_raw"):
        # Source parser found explicit skill chips — trust them first
        skills = list(dict.fromkeys(parsed["skills_raw"]))  # dedup preserving order
        # Augment with skills found in the description (not full page)
        if skill_source:
            for s in _extract_skills(skill_source):
                if s.lower() not in {x.lower() for x in skills}:
                    skills.append(s)
        result["skills"] = skills[:30]
    elif skill_source:
        result["skills"] = _extract_skills(skill_source)[:30]
    else:
        result["skills"] = []

    # ── Salary ────────────────────────────────────────────────────────────────
    # Priority: labeled field (JSON-LD / DOM label) → regex on desc → regex on full page
    raw_salary = _clean_salary(parsed.get("salary_raw")) or ""
    if raw_salary and raw_salary.lower() not in ("not disclosed", ""):
        result["salary"] = raw_salary
    else:
        desc_text = parsed.get("desc_raw") or existing_description or ""
        result["salary"] = _clean_salary(
            _extract_salary(desc_text)
            or _extract_salary(full_text)
            or _extract_salary(existing_salary or "")
        )

    # ── Experience ────────────────────────────────────────────────────────────
    # Priority: caller-supplied > labeled field (highest signal) > scoped description
    # NEVER fall back to full page text — nav/footer contains "Fresher Jobs" links
    # which cause false-positive "Fresher" matches on senior-level job pages.
    if existing_experience:
        result["experience"] = existing_experience
    else:
        raw_exp = parsed.get("exp_raw") or ""
        if raw_exp:
            result["experience"] = _extract_experience(raw_exp) or raw_exp
        else:
            desc_text = parsed.get("desc_raw") or existing_description or ""
            result["experience"] = _extract_experience(desc_text)

    # ── Job type ──────────────────────────────────────────────────────────────
    if "internshala.com" in url:
        if "/job/detail/" in url:
            result["job_type"] = "full-time"
            if not result.get("experience") and ("/fresher-" in url.lower() or "fresher" in url.lower()):
                result["experience"] = "Fresher"
        elif "/internship/detail/" in url:
            result["job_type"] = "internship"
            # Internshala internship listings are always fresher/entry-level
            if not result.get("experience"):
                result["experience"] = "Fresher"
        else:
            jt_text = parsed.get("job_type_raw") or full_text or existing_description or ""
            result["job_type"] = _extract_job_type(jt_text)
    else:
        raw_jt = parsed.get("job_type_raw") or ""
        if raw_jt:
            result["job_type"] = _extract_job_type(raw_jt) or _extract_job_type(full_text or "")
        else:
            jt_text = full_text or existing_description or ""
            result["job_type"] = _extract_job_type(jt_text)

    # ── Location ──────────────────────────────────────────────────────────────
    if parsed.get("loc_raw"):
        result["location"] = _normalize_location(parsed["loc_raw"])

    # ── Description ───────────────────────────────────────────────────────────
    # Prefer: source/generic scoped block → full visible text (noisier) → snippet
    raw_desc = parsed.get("desc_raw") or full_text or existing_description or ""
    result["description"] = raw_desc[:8000] if raw_desc else None

    # Final experience pass: if desc_raw was set by the generic parser AFTER the
    # experience check above, try it now (avoids a second pass in most cases).
    if not result.get("experience") and parsed.get("desc_raw") and not (parsed.get("exp_raw") or existing_description):
        result["experience"] = _extract_experience(parsed["desc_raw"])

    # ── Closed / expired detection ────────────────────────────────────────────
    # If the page clearly says the job is no longer accepting applications,
    # signal the caller to skip it instead of queuing.
    if detect_closed(full_text or ""):
        result["closed"] = True
        logger.info("enrich_job CLOSED (application closed): %s", url[:80])

    logger.debug(
        "enrich_job %s → skills=%d salary=%r exp=%r job_type=%r closed=%r",
        url, len(result.get("skills", [])), result.get("salary"),
        result.get("experience"), result.get("job_type"), result.get("closed"),
    )
    return result


# passes_enriched_filters and parse_salary_num live in job_filters (single responsibility).
# Import them here only for backward compatibility with any direct callers.
from app.worker.job_filters import passes_enriched_filters, parse_salary_num  # noqa: F401, E402
