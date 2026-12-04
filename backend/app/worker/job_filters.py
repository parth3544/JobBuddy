"""
Job relevance filtering: keyword expansion, level detection, category exclusion.

Used by tasks.py (_queue_listings) and the ETL enrichment step.

FILTER PHILOSOPHY — hard gates first, soft scoring later:
  Location, experience level, and job type are HARD FILTERS.
  A job that mismatches any hard constraint is rejected immediately.
  Keyword relevance is a soft gate: we pass generic tech titles through
  even when the stack keyword isn't in the title, because "Software Engineer
  (Python)" listings often just say "Software Engineer" in the title.

  ETL pipeline:
    Queue time  — title keyword, level from title, category, foreign location
    Enrichment  — salary, job_type, experience years from description, location
  Both stages must agree before a job reaches status="queued".
"""
from __future__ import annotations

import re

# ── Role synonyms ─────────────────────────────────────────────────────────────
# Word → list of equivalent/related words used in job titles.
# Keeps the keyword match broad (e.g. "engineer" also matches "developer").

_ROLE_SYNONYMS: dict[str, list[str]] = {
    "engineer":   ["engineer", "developer", "dev", "programmer", "swe", "coder"],
    "developer":  ["developer", "engineer", "dev", "programmer", "swe", "coder"],
    "programmer": ["programmer", "developer", "engineer", "coder", "dev"],
    "dev":        ["dev", "developer", "engineer", "programmer"],
    "swe":        ["swe", "engineer", "developer"],
    "analyst":    ["analyst", "scientist", "researcher", "specialist"],
    "scientist":  ["scientist", "analyst", "researcher"],
    "designer":   ["designer", "ux", "ui"],
    "architect":  ["architect", "principal", "staff", "distinguished"],
    "manager":    ["manager", "lead", "director", "head", "vp"],
    "lead":       ["lead", "manager", "principal", "senior", "staff"],
    "intern":     ["intern", "internship", "trainee", "apprentice"],
    "data":       ["data", "analytics", "ml", "ai", "machine learning", "deep learning"],
    "frontend":   ["frontend", "front-end", "front end", "ui", "react", "vue", "angular"],
    "backend":    ["backend", "back-end", "back end", "server", "api", "microservice"],
    "fullstack":  ["fullstack", "full-stack", "full stack", "frontend", "backend"],
    "full":       ["full stack", "fullstack", "full-stack"],
    "mobile":     ["mobile", "android", "ios", "react native", "flutter"],
    "devops":     ["devops", "sre", "platform", "infrastructure", "cloud", "kubernetes", "k8s"],
    "security":   ["security", "appsec", "infosec", "cybersecurity", "penetration"],
    "product":    ["product", "pm", "po"],
    "qa":         ["qa", "quality assurance", "test", "testing", "qe", "sdet", "automation"],
    "ai":         ["ai", "machine learning", "ml", "llm", "deep learning", "nlp", "genai"],
    "cloud":      ["cloud", "aws", "azure", "gcp", "devops", "sre", "infrastructure"],
    "cyber":      ["cyber", "security", "infosec", "appsec", "penetration"],
    "game":       ["game", "unity", "unreal", "gameplay", "graphics"],
    "blockchain": ["blockchain", "web3", "smart contract", "solidity", "crypto"],
    "embedded":   ["embedded", "firmware", "iot", "rtos", "microcontroller"],
}

_STOP_WORDS = frozenset({
    "the", "a", "an", "and", "or", "for", "in", "at", "of", "to",
    "with", "on", "as", "is", "are", "be", "by", "from", "we", "our",
    "you", "your", "it", "its", "i", "am", "was", "were",
})

# When a user keyword is a multi-word phrase like "backend engineer", splitting
# it yields "backend" (useful) and "engineer" (too broad — matches every
# engineering title). These words are skipped when tokenising multi-word phrases;
# they are still allowed as standalone single-word keywords.
_BROAD_ROLE_WORDS = frozenset({
    "engineer", "developer", "dev", "programmer", "coder", "swe", "sde",
    "analyst", "scientist", "researcher", "specialist", "consultant",
    "manager", "director", "lead", "head", "principal", "architect",
    "associate", "senior", "junior", "staff", "officer", "executive",
    "professional", "expert", "generalist",
})

# ── Generic tech title bypass ─────────────────────────────────────────────────
# Titles matching this pass title_matches_keywords unconditionally — they are
# clearly software-engineering roles even when the stack word is absent from the
# title ("Software Engineer" listing for a Python job).
#
# IMPORTANT: each alternative must require at least a paired phrase, never a
# bare token like "engineer" or "developer" alone — those cause false positives
# ("Financial Engineering", "AI Solutions Architect").
_GENERIC_TECH_RE = re.compile(
    r'\b('
    r'software\s+(?:engineer|developer|dev|architect)|'
    r'(?:backend|back[-\s]end|server[-\s]side)\s+(?:engineer|developer|dev)|'
    r'(?:frontend|front[-\s]end|client[-\s]side)\s+(?:engineer|developer|dev)|'
    r'full[-\s]?stack\s+(?:engineer|developer|dev)|'
    r'(?:mobile|android|ios|flutter|react\s+native)\s+(?:engineer|developer|dev)|'
    r'(?:data|ml|machine\s+learning|ai|llm|nlp|generative\s+ai)\s+(?:engineer|scientist)|'
    r'(?:devops|sre|site\s+reliability|platform|cloud|infrastructure|security|appsec)\s+engineer|'
    r'(?:embedded|firmware|automation|qa)\s+(?:engineer|developer)|'
    r'(?:tech(?:nical)?\s+lead|tech\s+lead)|'
    r'swe\b|sde\b'
    r')\b',
    re.IGNORECASE,
)

# Specialized engineering domains must be backed by a matching user keyword —
# a "backend engineer" search must not surface QA/DevOps/Support/AI roles via
# the generic bypass. Plain "Software Engineer"/SWE/SDE always passes (the
# stack word usually lives in the description, not the title).
_SPECIALIZED_DOMAIN_KEYWORDS: list[tuple[re.Pattern, set[str]]] = [
    (re.compile(r'^(?:devops|sre|site\s+reliability|platform|cloud|infrastructure)', re.I),
     {"devops", "sre", "platform", "infrastructure", "cloud", "kubernetes", "k8s"}),
    (re.compile(r'^(?:security|appsec)', re.I),
     {"security", "appsec", "infosec", "cybersecurity", "cyber", "penetration"}),
    (re.compile(r'^(?:embedded|firmware)', re.I),
     {"embedded", "firmware", "iot", "rtos", "microcontroller"}),
    (re.compile(r'^(?:automation|qa)', re.I),
     {"qa", "test", "testing", "automation", "sdet", "qe", "quality assurance"}),
    (re.compile(r'^(?:data|ml|machine\s+learning|ai|llm|nlp|generative\s+ai)', re.I),
     {"data", "ml", "ai", "machine learning", "deep learning", "llm", "nlp", "genai", "analytics"}),
    (re.compile(r'^(?:mobile|android|ios|flutter|react\s+native)', re.I),
     {"mobile", "android", "ios", "flutter", "react native"}),
]


def _generic_bypass_allowed(matched_phrase: str, expanded: set[str]) -> bool:
    """True if the generic-tech match is in a domain the user's keywords cover."""
    phrase = matched_phrase.lower().strip()
    for domain_re, required_kw in _SPECIALIZED_DOMAIN_KEYWORDS:
        if domain_re.match(phrase):
            return bool(expanded & required_kw)
    return True  # software engineer / backend / frontend / fullstack / swe / sde / tech lead

# ── Garbage title detection ───────────────────────────────────────────────────
_GARBAGE_TOKENS = re.compile(
    r'\b(platformVersion|uaFullVersion|fullVersionList|userAgentData|'
    r'wow64|bitness|contentLength|httpOnly|maxBodyLength|maxContentLength|'
    r'accessControlAllow|xPoweredBy|secFetchDest|secFetchMode)\b',
    re.IGNORECASE,
)
_CAMEL_CASE_SPAM = re.compile(r'(?:[a-z][A-Z]){3,}')

# Test/demo/sample job postings that career page crawlers sometimes pick up
_TEST_LISTING_RE = re.compile(
    r'\b('
    r'easy\s+apply\s+test|dropdown\s+question|test\s+(?:job|posting|listing|role|position|vacancy)|'
    r'sample\s+(?:job|role|posting|position)|demo\s+(?:job|role|position)|'
    r'dummy\s+(?:job|role|position)|test\s+application|test\s+form'
    r')\b',
    re.IGNORECASE,
)


def is_garbage_title(title: str) -> bool:
    """True if the title is clearly a scraping artifact or a test/fake listing."""
    if not title or len(title) < 3:
        return True
    if len(title) > 200:
        return True
    if _GARBAGE_TOKENS.search(title):
        return True
    if _CAMEL_CASE_SPAM.search(title):
        return True
    if _TEST_LISTING_RE.search(title):
        return True
    words = title.split()
    if len(words) >= 5 and all(re.match(r'^[a-z][A-Za-z]+$', w) for w in words):
        has_job_word = any(w.lower() in {
            'engineer', 'developer', 'manager', 'analyst', 'designer',
            'architect', 'lead', 'senior', 'junior', 'intern', 'associate',
            'specialist', 'consultant', 'director', 'officer', 'head',
        } for w in words)
        if not has_job_word:
            return True
    return False


# ── Tech-role override for category exclusion ─────────────────────────────────
# If the title contains one of these, category_excluded returns False regardless
# of other signals.  Handles "Sales Engineer", "Financial Software Developer".
_TECH_ROLE_OVERRIDE_RE = re.compile(
    r'\b(software\s+engineer|software\s+developer|backend\s+engineer|'
    r'frontend\s+engineer|full.?stack\s+engineer|platform\s+engineer|'
    r'devops\s+engineer|data\s+engineer|systems?\s+engineer|'
    r'ml\s+engineer|cloud\s+engineer|swe|sde|programmer)\b',
    re.IGNORECASE,
)

# ── Explicit seniority signal ─────────────────────────────────────────────────
# level_matches_config only filters when the title carries one of these words.
# "Software Engineer" (no level word) passes through to the scoring layer.
_EXPLICIT_LEVEL_RE = re.compile(
    r'\b(senior|sr\.?|junior|jr\.?|lead|principal|staff|'
    r'intern|internship|trainee|director|vp|vice\s+president|'
    r'head\s+of|associate|entry.?level|graduate|fresher|new\s+grad|'
    r'distinguished|fellow|manager|mgr)\b',
    re.IGNORECASE,
)

# ── Category exclusion ────────────────────────────────────────────────────────
# Jobs clearly in unrelated fields are dropped when the user has no matching kw.
# Each entry: (label, set-of-phrases-that-signal-this-category)

_CATEGORY_BUCKETS: list[tuple[str, set[str]]] = [
    ("hr_recruiting",   {"hr", "human resources", "recruiter", "recruiting",
                         "talent acquisition", "people ops", "hrbp", "payroll", "benefits"}),
    ("sales_biz",       {"account executive", "account manager",
                         "business development", "bdm", "bdr", "sdr", "crm",
                         "customer success", "inside sales", "outside sales", "presales",
                         "sales manager", "sales director"}),
    ("marketing",       {"marketing manager", "seo specialist", "sem specialist",
                         "content writer", "copywriter", "brand manager",
                         "social media manager", "digital marketing",
                         "performance marketing", "media buyer", "campaign manager"}),
    ("finance_acct",    {"accountant", "accounting manager", "auditor", "cfo",
                         "controller", "bookkeeper", "tax consultant", "treasury",
                         "financial analyst", "investment banker", "equity research"}),
    ("legal",           {"lawyer", "attorney", "legal counsel", "paralegal",
                         "compliance officer", "contract manager", "legal advisor"}),
    ("ops_supply",      {"supply chain", "logistics manager", "warehouse manager",
                         "procurement manager", "purchasing manager",
                         "inventory manager", "facilities manager", "delivery executive"}),
    ("customer_support",{"customer support", "customer service", "helpdesk",
                         "call centre", "call center", "service desk", "support agent"}),
    ("healthcare",      {"doctor", "nurse", "pharmacist", "physician", "clinical",
                         "radiologist", "lab technician", "healthcare manager",
                         "therapist", "counsellor", "dentist", "surgeon"}),
    ("teaching",        {"teacher", "professor", "lecturer", "tutor", "faculty",
                         "curriculum designer", "instructional designer",
                         "stem mentor", "stem educator", "mentor", "instructor",
                         "academic coordinator", "education coordinator"}),
    ("design_creative", {"graphic designer", "graphic designing", "illustrator",
                         "animator", "video editor", "motion graphics", "photographer",
                         "art director", "creative director", "brand designer",
                         "ui designer", "ux designer", "visual designer"}),
]

# Country keywords that indicate the job is outside India.
# Used to filter international listings when the user's target is India.
_INDIA_COUNTRY_RE = re.compile(
    r'\b(india|delhi|mumbai|bengaluru|bangalore|hyderabad|chennai|kolkata|pune|'
    r'noida|gurgaon|gurugram|faridabad|ahmedabad|surat|jaipur|chandigarh|'
    r'ncr|india\b|\.in\b)\b',
    re.IGNORECASE,
)

_FOREIGN_COUNTRY_RE = re.compile(
    r'\b('
    # Country names / ISO codes
    r'united\s+states|united\s+kingdom|u\.s\.a?|u\.k\.|usa|uk|'
    r'netherlands|germany|singapore|canada|australia|japan|france|'
    r'switzerland|sweden|denmark|finland|norway|ireland|spain|'
    r'portugal|italy|poland|belgium|austria|czech\s+republic|romania|'
    # All 50 US state full names
    r'alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|'
    r'florida|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|'
    r'maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|'
    r'montana|nebraska|nevada|new\s+hampshire|new\s+mexico|north\s+carolina|'
    r'north\s+dakota|ohio|oklahoma|oregon|pennsylvania|rhode\s+island|'
    r'south\s+carolina|south\s+dakota|tennessee|texas|utah|vermont|'
    r'west\s+virginia|wisconsin|wyoming|'
    # Already-listed US states (kept for clarity)
    r'georgia|virginia|new\s+jersey|new\s+york(?:\s+city)?|washington\s+(?:dc?|state)|'
    # US state 2-letter codes (only in "City, ST" or standalone context)
    r'(?<=,\s)(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|KY|LA|ME|MD|MA|MI|MN|MS|MO|'
    r'MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)(?=\b|$)|'
    # Major non-India cities
    r'amsterdam|london|berlin|munich|paris|tokyo|sydney|toronto|melbourne|'
    r'zurich|barcelona|madrid|dubai|hong\s+kong|'
    # Major US cities not already caught by state name
    r'san\s+francisco|los\s+angeles|seattle|chicago|boston|austin|'
    r'mountain\s+view|palo\s+alto|santa\s+clara|sunnyvale|tampa|'
    r'cincinnati|cleveland|columbus|denver|phoenix|portland|minneapolis|'
    r'nashville|charlotte|jacksonville|indianapolis|memphis|louisville|'
    r'baltimore|milwaukee|albuquerque|tucson|fresno|sacramento|'
    r'kansas\s+city|omaha|raleigh|colorado\s+springs|virginia\s+beach|'
    r'covington|dayton|akron|toledo|pittsburgh|philadelphia|'
    # Explicit remote-but-foreign qualifiers
    r'remote\s*[-–]?\s*(?:us|uk|eu|europe|australia|canada|worldwide|global)|'
    r'worldwide|global\s+remote|work\s+from\s+anywhere|'
    # Regional buckets
    r'europe\s+only|us\s+only|emea|north\s+america\s+only'
    r')\b',
    re.IGNORECASE,
)


def location_is_foreign_for_config(job_location: str, cfg_location: str) -> bool:
    """
    True if the job's location is clearly outside the user's configured target.
    Only fires when the user has configured an India-based location — otherwise
    we don't know the user's country and can't reject on location alone.
    """
    if not job_location or not cfg_location:
        return False
    if not _INDIA_COUNTRY_RE.search(cfg_location.lower()):
        return False
    return bool(_FOREIGN_COUNTRY_RE.search(job_location))

# ── Seniority level ───────────────────────────────────────────────────────────

def experience_to_level(exp_str: str) -> str:
    """
    Convert an experience string to a seniority level.

    Design principles:
    - Classify by the MINIMUM requirement (lo end of a range), not the midpoint.
      "0-7 Yrs" means a fresher CAN apply → lo=0 → "intern".
      "5-8 Yrs" means you MUST have 5+ years → lo=5 → "senior".
    - Wide ranges (hi − lo > 5) span all levels; return "other" so we never
      false-reject a genuinely open posting.
    - "Fresher" / "0 years experience" → "intern" (not "other"); this lets
      strict mid/senior configs reject fresher-only posts correctly.

    Returns "other" only when the string is truly unparseable.
    """
    if not exp_str:
        return "other"
    text = exp_str.strip().lower()

    # Explicit fresher / zero-experience markers (must come before numeric search)
    if re.search(r'\b(fresher|freshers|no\s+experience\s+required|0\s+years?\s+exp)\b', text):
        return "junior"

    # Range: "2-5 years", "0 - 7 Yrs", "3–6 years", "3 to 5 years"
    m = re.search(r"(\d+)\s*(?:[-–]|\bto\b)\s*(\d+)", text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if hi - lo > 5:
            return "other"    # Too wide → company accepts all levels
        # Classify by minimum requirement (lo end)
        if lo <= 2:  return "junior"
        if lo <= 4:  return "mid"
        if lo <= 7:  return "senior"
        return "lead"

    # Single number: "3+ years", "Min 5 years", "7 years", "10+ yrs"
    m2 = re.search(r"(\d+)", text)
    if m2:
        yr = int(m2.group(1))
        if yr <= 2:  return "junior"
        if yr <= 4:  return "mid"
        if yr <= 7:  return "senior"
        return "lead"

    return "other"


def detect_level(title: str) -> str:
    """
    Classify a job title into a seniority bucket.

    Returns "other" only when there is genuinely no seniority signal — "Software
    Engineer" with no level qualifier is truly unspecified.  Numeric/roman-numeral
    levels and year-requirements embedded in the title ARE treated as hard signals.

    Seniority ladder (from low to high):
      intern → junior → mid → senior → lead → principal → director
    """
    if not title:
        return "other"
    t = title.lower()

    # "Member of Technical Staff" — "staff" here is part of the role name, not
    # a seniority signal. Normalise to "mts" so "MTS 3" hits the numeric level
    # checks and bare "MTS" stays unclassified instead of becoming "principal".
    t = re.sub(r'\bmember\s+of\s+(?:the\s+)?technical\s+staff\b', 'mts', t)

    # Explicit internship / co-op signals (kept distinct from entry-level full-time)
    if re.search(r'\b(intern|internship|co-?op)\b', t):
        return "intern"

    # Director / executive signals
    if re.search(r'\b(vp|vice\s+president|director|head\s+of|chief)\b', t):
        return "director"

    # Principal / staff signals
    if re.search(r'\b(principal|distinguished|fellow|staff)\b', t):
        return "principal"

    # Lead signals — "lead" as a role word is a hard seniority marker.
    # Excludes "lead generation" (sales noun, not a level).
    if re.search(r'\blead\b(?!\s+gen)', t) and not re.search(r'\bleads\b', t):
        return "lead"

    # Manager signals
    if re.search(r'\b(manager|mgr)\b', t):
        return "manager"

    # Senior signals
    if re.search(r'\b(senior|sr\.?)\b', t):
        return "senior"

    # Junior / entry / fresher / trainee signals
    if re.search(r'\b(junior|jr\.?|entry.?level|graduate|fresher|freshers|new\s+grad|trainee|apprentice)\b', t):
        return "junior"

    # Associate — intentionally kept separate: can mean junior OR mid at different companies
    if re.search(r'\bassociate\b', t):
        return "junior"

    # ── Numeric / Roman-numeral level indicators ─────────────────────────────
    # Industry standard: SDE-1/L3 ≈ junior, SDE-2/L4 ≈ mid, SDE-3/L5 ≈ senior
    # Pattern: optional prefix (sde, swe, l, e, ic, mts) + level number
    if re.search(r'\b(?:sde|swe|l|e|ic|mts)\s*[-–]?\s*[3456789]\b', t):
        return "senior"
    if re.search(r'\b(?:sde|swe|l|e|ic|mts)\s*[-–]?\s*2\b', t):
        return "mid"
    if re.search(r'\b(?:sde|swe|l|e|ic|mts)\s*[-–]?\s*1\b', t):
        return "junior"

    # Trailing arabic numerals: "Software Engineer 2", "Backend Engineer 3"
    if re.search(r'\b(?:engineer|developer|dev|swe|sde)\s+[3-9]\b', t):
        return "senior"
    if re.search(r'\b(?:engineer|developer|dev|swe|sde)\s+[12]\b', t):
        return "mid"

    # Roman numerals as level suffix: "Software Engineer II", "SDE III"
    if re.search(r'\b(?:iv|v+|vi{0,3})\b', t):   # IV / V / VI … → senior+
        return "principal"
    if re.search(r'\biii\b', t):                   # III → senior
        return "senior"
    if re.search(r'\bii\b', t):                    # II → mid
        return "mid"

    # ── Year requirements embedded in the title ──────────────────────────────
    # e.g. "Palantir Data Engineer_5+ys", "10+ years exp", "7-10 yrs"
    yr_m = re.search(r'(\d+)\s*\+?\s*(?:years?|yrs?|ys)\b', t, re.IGNORECASE)
    if yr_m:
        yr = int(yr_m.group(1))
        if yr >= 8:
            return "lead"
        if yr >= 5:
            return "senior"
        if yr >= 3:
            return "mid"
        return "junior"

    return "other"


def level_matches_config(title: str, experience_levels: list[str]) -> bool:
    """
    True if the seniority level detected in the title is within the user's config.

    "other" (no detectable level) always passes — we can't reject what we can't
    measure.  Any explicit signal (roman numerals, numeric suffix, keyword) IS
    used as a hard gate.
    """
    if not experience_levels:
        return True
    detected = detect_level(title)
    if detected == "other":
        return True  # ambiguous — let enrichment decide
    allowed: set[str] = _allowed_levels(experience_levels)
    return detected in allowed


# ── Keyword expansion ─────────────────────────────────────────────────────────

def expand_keywords(keywords: list[str]) -> set[str]:
    """
    Expand user keywords into a broader matching set using role synonyms.

    e.g. ["backend engineer"] → {"backend engineer", "backend", "back-end",
         "back end", "server", "api", "microservice", …}

    Generic role words ("engineer", "developer", …) are NOT extracted as
    standalone tokens from multi-word phrases because bare "engineer" matches
    every engineering job title.  They are still retained for single-word
    keywords (e.g. user searches just "engineer").
    """
    expanded: set[str] = set()
    for kw in keywords:
        kw_l = kw.lower().strip()
        expanded.add(kw_l)
        words = kw_l.split()
        is_multi = len(words) > 1
        for word in words:
            # Short tokens are noise UNLESS they're known role words (ai, qa)
            if word in _STOP_WORDS or (len(word) < 3 and word not in _ROLE_SYNONYMS):
                continue
            if is_multi and word in _BROAD_ROLE_WORDS:
                continue
            expanded.add(word)
            if word in _ROLE_SYNONYMS:
                expanded.update(_ROLE_SYNONYMS[word])
    return expanded


def title_matches_keywords(title: str, expanded: set[str]) -> bool:
    """
    True if the job title is relevant to the user's keywords.

    Two paths to pass:
      1. A term from the expanded keyword set appears in the title with a word
         boundary (prevents "engineer" from matching "Financial Engineering").
         Multi-word phrases use substring match (e.g. "software engineer" in title).
      2. The title is a recognised generic tech-engineering role even when the
         stack keyword isn't in the title (e.g. "Software Engineer" listing for
         a Python job — the stack appears only in the description).
    """
    if not expanded:
        return True
    t = title.lower()
    for term in expanded:
        if " " in term:
            # Multi-word phrase: direct substring match is intentional
            if term in t:
                return True
        else:
            # Single word: require word boundary so "engineer" doesn't match
            # "Financial Engineering" or "engineering manager"
            if re.search(r'\b' + re.escape(term) + r'\b', t):
                return True
    # Generic tech title bypass (phrase-based, not bare-token), gated so
    # specialized domains (QA/DevOps/security/AI…) require a matching keyword
    m = _GENERIC_TECH_RE.search(t)
    return bool(m) and _generic_bypass_allowed(m.group(0), expanded)


# ── Category exclusion ────────────────────────────────────────────────────────

def infer_user_categories(expanded: set[str]) -> set[str]:
    """Return the category labels that overlap with the user's expanded keywords."""
    relevant: set[str] = set()
    for label, bucket in _CATEGORY_BUCKETS:
        if any(term in expanded for term in bucket):
            relevant.add(label)
    return relevant


def category_excluded(title: str, user_categories: set[str], expanded_kw: set[str]) -> bool:
    """
    True if the job clearly belongs to a non-tech category the user never asked for.

    Changes from original strict version:
    - Tech-role override: "Sales Engineer" / "Financial Software Developer" pass through.
    - Scoring instead of any-match: a single ambiguous word like "sales" no longer
      drops a job; requires ≥2 signals (or one multi-word phrase) to confirm the category.
    - Word-boundary matching on single-word terms prevents "marketing" matching
      "digital marketing manager" substring differently from "Marketer".
    """
    if not expanded_kw:
        return False
    t = title.lower()

    # Tech-role override: clear engineering titles are never excluded
    if _TECH_ROLE_OVERRIDE_RE.search(t):
        return False

    for label, bucket in _CATEGORY_BUCKETS:
        if label in user_categories:
            continue
        score = 0
        for term in bucket:
            if " " in term:
                # Multi-word phrase = strong signal (counts as 2)
                if term in t:
                    score += 2
            else:
                # Single word — word-boundary match only
                if re.search(r'\b' + re.escape(term) + r'\b', t):
                    score += 1
        if score >= 2:
            return True
    return False


# ── Combined gate ─────────────────────────────────────────────────────────────

def job_passes_filters(
    title: str,
    expanded_kw: set[str],
    experience_levels: list[str],
    user_categories: set[str],
) -> bool:
    """Single call that applies all filters. True = keep the job."""
    if not title_matches_keywords(title, expanded_kw):
        return False
    if experience_levels and not level_matches_config(title, experience_levels):
        return False
    if category_excluded(title, user_categories, expanded_kw):
        return False
    return True


# ── ETL post-enrichment salary parser ────────────────────────────────────────

def _apply_salary_mult(val_str: str, mult: str | None) -> float:
    v = float(val_str.replace(",", ""))
    if mult:
        m = mult.lower()
        if m == "k":
            v *= 1_000
        elif m == "m":
            v *= 1_000_000
    return v


def parse_salary_num(salary_text: str, currency: str) -> float | None:
    """
    Convert a salary string to a comparable annual number.

    Handles: LPA, ₹K/month, ₹M/year, $K, bare INR amounts.
    Returns None if the string can't be parsed (→ salary filter skips it).
    """
    if not salary_text:
        return None
    text = salary_text.lower()

    # Indian LPA: "2-4 LPA", "₹12L"
    lpa_m = re.search(r'(\d+(?:\.\d+)?)\s*(?:[-–to]+\s*(\d+(?:\.\d+)?))?'
                      r'\s*(?:l(?:acs?|akhs?|pa)?)\b', text)
    if lpa_m:
        lo = float(lpa_m.group(1))
        hi = float(lpa_m.group(2)) if lpa_m.group(2) else lo
        annual_inr = ((lo + hi) / 2) * 100_000
        return annual_inr if currency == "INR" else annual_inr / 83

    # Per-month: ₹25K a month, 20k/month, ₹15,000/month
    month_pat = (
        r'(?:₹|\$|rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)\s*([kmKM])?\s*'
        r'(?:[–-]\s*(?:₹|\$|rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)\s*([kmKM])?)?\s*'
        r'(?:per\s*month|/\s*(?:month|mo)\b|a\s*month)'
    )
    month_m = re.search(month_pat, text)
    if month_m:
        lo = _apply_salary_mult(month_m.group(1), month_m.group(2))
        hi = _apply_salary_mult(month_m.group(3), month_m.group(4)) if month_m.group(3) else lo
        annual = ((lo + hi) / 2) * 12
        return annual if currency == "INR" else annual / 83

    # Per-year K/M: ₹400K a year, ₹1.2M/year, ₹2,00,000/year
    year_pat = (
        r'(?:₹|\$|rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)\s*([kmKM])?\s*'
        r'(?:[–-]\s*(?:₹|\$|rs\.?\s*)?(\d+(?:,\d+)*(?:\.\d+)?)\s*([kmKM])?)?\s*'
        r'(?:per\s*(?:annum|year)|/\s*year|a\s*year|p\.?a\.?|per\s*yr)'
    )
    year_m = re.search(year_pat, text)
    if year_m:
        lo = _apply_salary_mult(year_m.group(1), year_m.group(2))
        hi = _apply_salary_mult(year_m.group(3), year_m.group(4)) if year_m.group(3) else lo
        mid = (lo + hi) / 2
        return mid if currency == "INR" else mid / 83

    # USD: $90k, $90,000
    usd_m = re.search(r'\$\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(k)?', text)
    if usd_m:
        val = float(usd_m.group(1).replace(",", ""))
        if usd_m.group(2):
            val *= 1000
        return val * 83 if currency == "INR" else val

    # Bare INR: ₹2,00,000 (assume annual if > 10,000)
    inr_bare = re.search(r'(?:₹|rs\.?\s*|inr\s*)\s*(\d[\d,]+)', text)
    if inr_bare:
        val = float(inr_bare.group(1).replace(",", ""))
        if val > 10_000:
            return val if currency == "INR" else val / 83

    return None


# ── ETL post-enrichment filters (one function per concern) ────────────────────
# These run AFTER the job detail page has been fetched and enriched.
# Each check returns (passes: bool, reason: str).
# "Missing data" always passes — we only reject on confident mismatches.

def _check_salary(enriched_salary: str | None, cfg) -> tuple[bool, str]:
    if not cfg.salary_min or not enriched_salary:
        return True, "ok"
    extracted = parse_salary_num(enriched_salary, cfg.salary_currency or "USD")
    if extracted is not None and extracted < cfg.salary_min:
        return False, f"salary {extracted:.0f} < min {cfg.salary_min}"
    return True, "ok"


def _check_job_type(enriched_job_type: str | None, cfg) -> tuple[bool, str]:
    if not cfg.job_types or not enriched_job_type:
        return True, "ok"
    # Normalize away separators so "full-time", "Full Time" and "fulltime" compare equal
    _norm = lambda s: re.sub(r"[^a-z]", "", s.lower())
    allowed = {_norm(jt) for jt in cfg.job_types}
    if _norm(enriched_job_type) not in allowed:
        return False, f"job_type {enriched_job_type!r} not in {list(cfg.job_types)}"
    return True, "ok"


_CONFIG_TO_LEVELS: dict[str, set[str]] = {
    "internship": {"intern"},
    "entry":      {"junior"},
    "junior":     {"junior"},
    "mid":        {"mid"},
    "associate":  {"junior", "mid"},
    "senior":     {"senior"},
    "lead":       {"lead", "principal"},
    "exec":       {"lead", "principal", "director", "manager"},
}


def _allowed_levels(cfg_experience_levels: list[str], cfg_job_types: list[str] | None = None) -> set[str]:
    """Flatten the config level list into a set of comparable level strings."""
    allowed: set[str] = set()
    for cl in cfg_experience_levels:
        allowed |= _CONFIG_TO_LEVELS.get(cl, {cl})
    if cfg_job_types and any("intern" in str(jt).lower() for jt in cfg_job_types):
        allowed.add("intern")
    return allowed


# Levels a title states outright. They beat a years range: "Senior Software
# Engineer … 2-6 years" is a senior role, but "2-6 years" alone maps to junior
# (minimum years), so senior jobs reached junior searches labelled "Junior".
EXPLICIT_TITLE_LEVELS = frozenset({"intern", "senior", "lead", "principal", "director", "manager"})


def resolve_level(title: str | None, experience: str | None) -> str:
    """One level for a job: explicit title level, then years, then other title signals."""
    title_level = detect_level(title) if title else "other"
    if title_level in EXPLICIT_TITLE_LEVELS:
        return title_level
    if experience:
        from_years = experience_to_level(experience)
        if from_years != "other":
            return from_years
    return title_level


def _check_experience_level(
    enriched_experience: str | None,
    cfg,
    job_title: str = "",
    description: str = "",
) -> tuple[bool, str]:
    """
    Hard-filter on seniority level.  Three sources of truth:

    1. enriched_experience — years string from the job detail page ("5-8 years").
       Converted via experience_to_level().  Most accurate when available.
    2. description — full job description text, scanned when enriched_experience
       is missing or inconclusive.
    3. job_title — when no years data is available, fall back to detect_level()
       on the title.  Catches "Software Engineer II", "SDE 3", "5+ys" in title.

    Returns (passes, reason).  Missing data from all sources → passes (never
    reject on absence of data alone).
    """
    exp_levels = list(cfg.experience_levels or [])
    if not exp_levels:
        return True, "ok"

    allowed = _allowed_levels(exp_levels, getattr(cfg, "job_types", None))

    # Source 0: a level the title states outright wins over any years range.
    if job_title:
        stated = detect_level(job_title)
        if stated in EXPLICIT_TITLE_LEVELS:
            if stated not in allowed:
                return False, f"title {job_title!r} states level {stated!r}, not in config {exp_levels}"
            return True, "ok"

    # Source 1: enriched years from detail page
    if enriched_experience:
        detected = experience_to_level(enriched_experience)
        if detected != "other" and detected not in allowed:
            return False, f"experience {enriched_experience!r} → {detected!r}, not in config {exp_levels}"
        if detected != "other":
            return True, "ok"

    # Source 2: extract experience requirements from the full job description
    if description:
        from app.worker.job_enricher import _extract_experience as _extract_exp_from_desc
        desc_exp = _extract_exp_from_desc(description)
        if desc_exp:
            desc_level = experience_to_level(desc_exp)
            if desc_level != "other" and desc_level not in allowed:
                return False, f"description experience {desc_exp!r} → {desc_level!r}, not in config {exp_levels}"
            if desc_level != "other":
                return True, "ok"

    # Source 3: seniority signal in the title (roman numerals, numeric levels, etc.)
    if job_title:
        title_level = detect_level(job_title)
        if title_level != "other" and title_level not in allowed:
            return False, f"title {job_title!r} signals level {title_level!r}, not in config {exp_levels}"

    return True, "ok"


def _check_category(job_title: str, cfg) -> tuple[bool, str]:
    """Reject jobs that clearly belong to a category the user never asked for."""
    if not job_title or not cfg.keywords:
        return True, "ok"
    expanded = expand_keywords([k.lower() for k in cfg.keywords])
    # Infer the user's own categories from their keywords — a "ui designer"
    # search must not have "UI Designer" jobs rejected as design_creative.
    user_cats = infer_user_categories(expanded)
    if category_excluded(job_title, user_cats, expanded):
        return False, f"job title {job_title!r} is in an excluded category"
    return True, "ok"


def _check_location_country(job_location: str | None, cfg) -> tuple[bool, str]:
    """
    Verify job location against SearchConfig (city/metro aliases, fuzzy match,
    country guard, and remote_only). Missing location passes unless remote_only.
    """
    from app.worker.location_matcher import location_matches_config

    cfg_loc = getattr(cfg, "location", "") or ""
    remote_only = bool(getattr(cfg, "remote_only", False))
    return location_matches_config(job_location, cfg_loc, remote_only=remote_only)


# ── Degree / education eligibility ────────────────────────────────────────────

_PHD_RE = re.compile(r'\b(ph\.?d\.?|doctorate|doctoral|d\.?phil|postdoc|post-doc)\b', re.IGNORECASE)
_MASTER_RE = re.compile(
    r'\b(m\.?tech|m\.?e\.?|m\.?sc|m\.?s\.?|m\.?a\.?|m\.?c\.?a\.?|mba|master\'?s?|postgraduate|pg\s+diploma)\b',
    re.IGNORECASE,
)
_BACHELOR_RE = re.compile(
    r'\b(b\.?tech|b\.?e\.?|b\.?sc|b\.?s\.?|b\.?a\.?|b\.?c\.?a\.?|bachelor\'?s?|undergraduate|btech)\b',
    re.IGNORECASE,
)
_ASSOCIATE_RE = re.compile(r'\b(associate\'?s?\s+degree|diploma|high\s+school)\b', re.IGNORECASE)

_TITLE_MASTER_INTERN_RE = re.compile(
    r'\b(master\'?s?|m\.?tech|m\.?s\.?|mba)\s+(?:intern|internship|student|fellow|co-?op)\b',
    re.IGNORECASE,
)
_REQ_PHD_RE = re.compile(
    r'\b(?:pursuing\s+(?:a\s+)?ph\.?d|enrolled\s+(?:in|as)\s+.*?\bph\.?d|ph\.?d\.?\s+(?:student|candidate|required)|'
    r'(?:require[sd]?|must\s+have|must\s+hold|minimum(?:\s+of)?)\s+(?:a\s+)?(?:ph\.?d|doctorate)|'
    r'doctorate\s+required)\b',
    re.IGNORECASE,
)
_REQ_MASTER_RE = re.compile(
    r'\b(?:pursuing\s+(?:a\s+)?master\'?s|enrolled\s+(?:in|as)\s+.*?\bmaster\'?s|'
    r'master\'?s\s+(?:degree\s+)?required|(?:require[sd]?|must\s+have|must\s+hold)\s+(?:a\s+)?master\'?s)\b',
    re.IGNORECASE,
)
_LOWER_OR_OPTIONAL_RE = re.compile(
    r'\b(bachelor|b\.?s\.?|b\.?tech|b\.?e\.?|undergraduate|or\s+equivalent|preferred|added\s+plus|nice\s+to\s+have|bonus|optional)\b',
    re.IGNORECASE,
)


def extract_user_degree_rank(profile) -> int | None:
    """Return user's highest degree rank (1=diploma/assoc, 2=bachelor, 3=master, 4=phd), or None."""
    if not profile:
        return None
    chunks: list[str] = []
    structured = getattr(profile, "structured_data", None) or {}
    edu = structured.get("education")
    if isinstance(edu, list):
        for item in edu:
            if isinstance(item, dict):
                chunks.append(" ".join(str(v) for v in item.values() if v))
            elif item:
                chunks.append(str(item))
    elif edu:
        chunks.append(str(edu))

    resume_text = getattr(profile, "resume_text", None) or ""
    if resume_text:
        chunks.append(resume_text[:4000])

    blob = "\n".join(chunks)
    if not blob.strip():
        return None

    if _PHD_RE.search(blob):
        return 4
    if _MASTER_RE.search(blob):
        return 3
    if _BACHELOR_RE.search(blob):
        return 2
    if _ASSOCIATE_RE.search(blob):
        return 1
    return None


def required_degree_rank(title: str, description: str = "") -> tuple[int | None, str]:
    """Detect if a job strictly requires a higher degree (Master's=3, PhD=4)."""
    t = (title or "").strip()
    if t:
        if _PHD_RE.search(t):
            return 4, f"title {t!r} requires PhD"
        if _TITLE_MASTER_INTERN_RE.search(t):
            return 3, f"title {t!r} requires Master's"

    desc = (description or "").strip()
    if desc:
        for line in re.split(r"[\r\n]+|(?<=[.!?])\s+", desc[:6000]):
            if _LOWER_OR_OPTIONAL_RE.search(line):
                continue
            if _REQ_PHD_RE.search(line):
                return 4, "job description requires PhD enrollment/degree"
            if _REQ_MASTER_RE.search(line):
                return 3, "job description requires Master's enrollment/degree"

    return None, "ok"


def _check_degree_eligibility(
    job_title: str,
    description: str,
    user_degree_rank: int | None,
) -> tuple[bool, str]:
    """Reject jobs whose required degree exceeds the user's highest degree."""
    if user_degree_rank is None:
        return True, "ok"
    req_rank, reason = required_degree_rank(job_title, description)
    if req_rank is not None and user_degree_rank < req_rank:
        return False, reason
    return True, "ok"


def passes_enriched_filters(
    enriched,
    cfg,
    job_title: str = "",
    job_location: str = "",
    user_degree_rank: int | None = None,
) -> tuple[bool, str]:
    """
    Re-apply search config filters using enriched job data (ETL Load gate).

    Each sub-check is independent and only fires when confident data is available.
    Missing data always passes — we reject on confirmed mismatches only.
    """
    desc = (enriched.get("description") or "") if isinstance(enriched, dict) else ""
    for check_fn, args in [
        (_check_salary,             (enriched.get("salary"),    cfg)),
        (_check_job_type,           (enriched.get("job_type"),  cfg)),
        (_check_experience_level,   (enriched.get("experience"), cfg, job_title, desc)),
        (_check_category,           (job_title,                  cfg)),
        (_check_location_country,   (job_location or enriched.get("location"), cfg)),
        (_check_degree_eligibility, (job_title, desc,            user_degree_rank)),
    ]:
        ok, reason = check_fn(*args)
        if not ok:
            return False, reason
    return True, "ok"
