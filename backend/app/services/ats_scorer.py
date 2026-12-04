"""
Deterministic ATS Score Checker Engine — evaluates resumes with zero LLM calls.

Why deterministic instead of LLM-based?
  - Public, no-login endpoint: anonymous visitors have no stored user API key in
    LLMSettings, and the backend must not burn server-side LLM credits or expose
    unauthenticated endpoints to prompt/quota abuse.
  - Instant & reproducible: identical inputs always produce identical scores,
    sub-second latency, and transparent rule-backed findings.
  - Clean seam: optional AI coaching can layer on top of ATSScoreResult later for
    authenticated users without changing the core scoring contract.
"""
from __future__ import annotations

import io
import re
from dataclasses import asdict, dataclass, field

from app.rag.resume_parser import ParsedResume, parse_resume

# ─── Canonical Skills & Aliases ───────────────────────────────────────────────

# Maps lowercase alias/variant -> canonical display label
SKILL_ALIASES: dict[str, str] = {
    "python": "Python",
    "py": "Python",
    "javascript": "JavaScript",
    "js": "JavaScript",
    "ecmascript": "JavaScript",
    "typescript": "TypeScript",
    "ts": "TypeScript",
    "react": "React",
    "reactjs": "React",
    "react.js": "React",
    "next.js": "Next.js",
    "nextjs": "Next.js",
    "vue": "Vue.js",
    "vuejs": "Vue.js",
    "angular": "Angular",
    "node": "Node.js",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "express": "Express.js",
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
    "sqlalchemy": "SQLAlchemy",
    "pydantic": "Pydantic",
    "java": "Java",
    "spring boot": "Spring Boot",
    "springboot": "Spring Boot",
    "go": "Go",
    "golang": "Go",
    "rust": "Rust",
    "c++": "C++",
    "c#": "C#",
    ".net": ".NET",
    "dotnet": ".NET",
    "sql": "SQL",
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "psql": "PostgreSQL",
    "mysql": "MySQL",
    "sqlite": "SQLite",
    "mongodb": "MongoDB",
    "mongo": "MongoDB",
    "redis": "Redis",
    "elasticsearch": "Elasticsearch",
    "dynamodb": "DynamoDB",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "k8s": "Kubernetes",
    "terraform": "Terraform",
    "ansible": "Ansible",
    "aws": "AWS",
    "amazon web services": "AWS",
    "azure": "Azure",
    "gcp": "Google Cloud",
    "google cloud": "Google Cloud",
    "ci/cd": "CI/CD",
    "cicd": "CI/CD",
    "github actions": "GitHub Actions",
    "jenkins": "Jenkins",
    "linux": "Linux",
    "git": "Git",
    "graphql": "GraphQL",
    "rest api": "REST API",
    "restful": "REST API",
    "grpc": "gRPC",
    "microservices": "Microservices",
    "kafka": "Kafka",
    "rabbitmq": "RabbitMQ",
    "celery": "Celery",
    "tailwind": "Tailwind CSS",
    "tailwindcss": "Tailwind CSS",
    "html": "HTML",
    "css": "CSS",
    "pytest": "Pytest",
    "vitest": "Vitest",
    "jest": "Jest",
    "playwright": "Playwright",
    "cypress": "Cypress",
    "selenium": "Selenium",
    "machine learning": "Machine Learning",
    "deep learning": "Deep Learning",
    "nlp": "NLP",
    "llm": "LLM",
    "llms": "LLM",
    "langchain": "LangChain",
    "rag": "RAG",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "pytorch": "PyTorch",
    "tensorflow": "TensorFlow",
    "scikit-learn": "Scikit-learn",
    "spark": "Apache Spark",
    "airflow": "Apache Airflow",
    "tableau": "Tableau",
    "power bi": "Power BI",
    "figma": "Figma",
    "agile": "Agile",
    "scrum": "Scrum",
    "jira": "Jira",
    "prometheus": "Prometheus",
    "grafana": "Grafana",
    "datadog": "Datadog",
    "oauth": "OAuth",
    "jwt": "JWT",
    "security": "Security",
    "system design": "System Design",
}

SECTION_PATTERNS: dict[str, str] = {
    "summary": r"(?:summary|professional summary|profile|objective|about me)",
    "experience": r"(?:experience|work experience|employment|career history|professional experience)",
    "skills": r"(?:skills|technical skills|core competencies|technologies|tech stack)",
    "education": r"(?:education|academic background|qualifications)",
    "projects": r"(?:projects|key projects|selected projects)",
    "certifications": r"(?:certifications|licenses|certificates)",
}

STRONG_ACTION_VERBS: frozenset[str] = frozenset({
    "accelerated", "achieved", "architected", "automated", "built", "consolidated",
    "created", "cut", "delivered", "deployed", "designed", "developed", "drove",
    "engineered", "established", "expanded", "generated", "implemented", "improved",
    "increased", "launched", "led", "mentored", "migrated", "modernized", "optimized",
    "orchestrated", "pioneered", "reduced", "refactored", "redesigned", "resolved",
    "saved", "scaled", "shipped", "simplified", "spearheaded", "streamlined",
})

WEAK_PHRASES: tuple[str, ...] = (
    "responsible for",
    "duties included",
    "helped with",
    "worked on",
    "assisted with",
    "tasked with",
)

STOP_WORDS: frozenset[str] = frozenset({
    "about", "above", "across", "after", "again", "against", "align", "also",
    "among", "an", "and", "any", "are", "as", "at", "be", "because", "been",
    "being", "below", "between", "both", "build", "building", "but", "by",
    "can", "candidate", "company", "core", "could", "day", "deep", "deliver",
    "description", "develop", "developing", "did", "do", "does", "doing",
    "done", "during", "each", "either", "ensure", "environment", "equal",
    "etc", "every", "excellent", "experience", "experienced", "fast", "few",
    "for", "from", "full", "further", "good", "great", "growing", "had",
    "has", "have", "having", "help", "her", "here", "high", "his", "how",
    "ideal", "impact", "including", "into", "is", "it", "its", "job", "join",
    "just", "key", "knowledge", "large", "lead", "level", "like", "looking",
    "make", "manage", "many", "may", "might", "more", "most", "must", "need",
    "new", "next", "not", "now", "of", "off", "on", "one", "only", "open",
    "opportunity", "or", "other", "our", "out", "over", "own", "part", "per",
    "plus", "position", "preferred", "proficiency", "proficient", "proven",
    "qualifications", "related", "required", "requirements", "responsibilities",
    "role", "same", "scale", "seeking", "set", "several", "should", "skills",
    "some", "strong", "such", "support", "team", "teams", "technical", "than",
    "that", "the", "their", "them", "then", "there", "these", "they", "this",
    "those", "through", "time", "to", "tools", "under", "understanding", "up",
    "use", "used", "using", "various", "very", "want", "was", "we", "well",
    "were", "what", "when", "where", "which", "while", "who", "will", "with",
    "within", "work", "working", "would", "year", "years", "you", "your",
})

SENIORITY_RANK: dict[str, int] = {
    "intern": 0,
    "junior": 1,
    "entry": 1,
    "associate": 1,
    "mid": 2,
    "senior": 3,
    "sr": 3,
    "lead": 4,
    "staff": 4,
    "principal": 5,
    "architect": 5,
    "manager": 4,
    "director": 5,
}


# ─── Public Data Models ───────────────────────────────────────────────────────

@dataclass
class PDFInspection:
    text: str
    page_count: int
    empty_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ATSPillarScore:
    key: str
    label: str
    score: int
    max_score: int
    weight: float
    status: str  # "strong" | "fair" | "weak"
    findings: list[str] = field(default_factory=list)


@dataclass
class ATSRecommendation:
    priority: str  # "high" | "medium" | "low"
    category: str
    message: str
    source: str = "rule"  # "rule" | "ai"


@dataclass
class ATSParsedSummary:
    name: str | None
    email: str | None
    phone: str | None
    location: str | None
    linkedin_url: str | None
    github_url: str | None
    years_of_experience: int | None
    detected_skills: list[str]
    detected_sections: list[str]
    word_count: int
    page_count: int | None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ATSScoreResult:
    overall_score: int
    grade: str
    mode: str  # "jd_match" | "general_audit"
    pillars: list[ATSPillarScore]
    matched_keywords: list[str]
    missing_keywords: list[str]
    recommendations: list[ATSRecommendation]
    parsed_summary: ATSParsedSummary

    def to_dict(self) -> dict:
        return {
            "overall_score": self.overall_score,
            "grade": self.grade,
            "mode": self.mode,
            "pillars": [asdict(p) for p in self.pillars],
            "matched_keywords": self.matched_keywords,
            "missing_keywords": self.missing_keywords,
            "recommendations": [asdict(r) for r in self.recommendations],
            "parsed_summary": self.parsed_summary.to_dict(),
        }


# ─── PDF Inspection ───────────────────────────────────────────────────────────

def inspect_pdf(pdf_bytes: bytes) -> PDFInspection:
    """
    Extract text and page-level parseability diagnostics directly with pypdf.
    Avoids coupling the public ATS scorer to LangChain text splitters.
    """
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf_bytes))
    page_texts: list[str] = []
    empty_pages: list[int] = []
    warnings: list[str] = []

    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        page_texts.append(txt)
        if len(txt) < 25:
            empty_pages.append(idx)

    if empty_pages:
        pages_str = ", ".join(str(p) for p in empty_pages)
        warnings.append(
            f"Page(s) {pages_str} yielded little or no selectable text (possible scanned image or vector graphic)."
        )

    raw = "\n\n".join(page_texts)
    cleaned = re.sub(r"\n{3,}", "\n\n", raw)
    cleaned = re.sub(r"[ \t]+", " ", cleaned).strip()

    return PDFInspection(
        text=cleaned,
        page_count=len(reader.pages),
        empty_pages=empty_pages,
        warnings=warnings,
    )


# ─── Public Scoring Entrypoint ────────────────────────────────────────────────

def score_resume(
    resume_text: str,
    job_description: str | None = None,
    *,
    page_count: int | None = None,
    pdf_warnings: list[str] | None = None,
) -> ATSScoreResult:
    """
    Score a resume deterministically across ATS pillars.

    Runs in `jd_match` mode (5 pillars) when `job_description` has meaningful
    content, or `general_audit` mode (4 pillars) when omitted.
    """
    clean_resume = (resume_text or "").strip()
    clean_jd = (job_description or "").strip()
    mode = "jd_match" if len(clean_jd) >= 20 else "general_audit"

    parsed = parse_resume(clean_resume)
    detected_sections = _detect_sections(clean_resume)
    work_years = _estimate_work_years(clean_resume, parsed)
    resume_canonical_skills = _extract_canonical_skills(clean_resume, parsed)
    words = re.findall(r"\b[\w+#.\-]+\b", clean_resume)
    word_count = len(words)

    recommendations: list[ATSRecommendation] = []
    matched_keywords: list[str] = []
    missing_keywords: list[str] = []

    # Shared pillar raw ratios (0.0 .. 1.0) + findings
    sec_ratio, sec_findings, sec_recs = _evaluate_sections(parsed, detected_sections)
    imp_ratio, imp_findings, imp_recs = _evaluate_impact(clean_resume)
    fmt_ratio, fmt_findings, fmt_recs = _evaluate_formatting(
        clean_resume, word_count, page_count, pdf_warnings or []
    )
    recommendations.extend(sec_recs + imp_recs + fmt_recs)

    if mode == "jd_match":
        kw_ratio, matched_keywords, missing_keywords, kw_findings, kw_recs = _evaluate_jd_keywords(
            clean_resume, clean_jd, resume_canonical_skills
        )
        exp_ratio, exp_findings, exp_recs = _evaluate_experience_alignment(
            clean_resume, clean_jd, work_years
        )
        recommendations.extend(kw_recs + exp_recs)

        pillar_specs = [
            ("keywords", "Keyword & Skill Alignment", 35, 0.35, kw_ratio, kw_findings),
            ("experience", "Experience & Seniority Fit", 20, 0.20, exp_ratio, exp_findings),
            ("sections", "Section & Contact Completeness", 15, 0.15, sec_ratio, sec_findings),
            ("impact", "Impact & Bullet Quality", 15, 0.15, imp_ratio, imp_findings),
            ("formatting", "ATS Formatting & Parseability", 15, 0.15, fmt_ratio, fmt_findings),
        ]
    else:
        skill_ratio, skill_findings, skill_recs = _evaluate_general_skills(resume_canonical_skills)
        recommendations.extend(skill_recs)
        matched_keywords = list(resume_canonical_skills)

        pillar_specs = [
            ("impact", "Impact & Bullet Quality", 30, 0.30, imp_ratio, imp_findings),
            ("sections", "Section & Contact Completeness", 25, 0.25, sec_ratio, sec_findings),
            ("formatting", "ATS Formatting & Parseability", 25, 0.25, fmt_ratio, fmt_findings),
            ("skills", "Skill & Keyword Richness", 20, 0.20, skill_ratio, skill_findings),
        ]

    pillars = [_build_pillar(*spec) for spec in pillar_specs]
    overall_score = max(0, min(100, sum(p.score for p in pillars)))

    recommendations = _prioritize_recommendations(recommendations)

    summary = ATSParsedSummary(
        name=parsed.name,
        email=parsed.email,
        phone=parsed.phone,
        location=parsed.location,
        linkedin_url=parsed.linkedin_url,
        github_url=parsed.github_url,
        years_of_experience=work_years,
        detected_skills=resume_canonical_skills,
        detected_sections=detected_sections,
        word_count=word_count,
        page_count=page_count,
    )

    return ATSScoreResult(
        overall_score=overall_score,
        grade=_score_to_grade(overall_score),
        mode=mode,
        pillars=pillars,
        matched_keywords=matched_keywords,
        missing_keywords=missing_keywords,
        recommendations=recommendations,
        parsed_summary=summary,
    )


# ─── Pillar Evaluators ────────────────────────────────────────────────────────

def _build_pillar(
    key: str,
    label: str,
    max_score: int,
    weight: float,
    ratio: float,
    findings: list[str],
) -> ATSPillarScore:
    clamped = max(0.0, min(1.0, ratio))
    score = round(clamped * max_score)
    if clamped >= 0.75:
        status = "strong"
    elif clamped >= 0.45:
        status = "fair"
    else:
        status = "weak"
    return ATSPillarScore(
        key=key,
        label=label,
        score=score,
        max_score=max_score,
        weight=weight,
        status=status,
        findings=findings,
    )


def _detect_sections(text: str) -> list[str]:
    found: list[str] = []
    for section, pat in SECTION_PATTERNS.items():
        if re.search(rf"(?im)^\s*{pat}\s*:?\s*$", text) or re.search(
            rf"(?im)\n\s*{pat}\s*[:\n]", text
        ):
            found.append(section)
    return found


def _extract_canonical_skills(text: str, parsed: ParsedResume) -> list[str]:
    found: list[str] = []
    seen_lower: set[str] = set()

    def add_skill(label: str) -> None:
        key = label.lower()
        if key not in seen_lower:
            seen_lower.add(key)
            found.append(label)

    # 1. Check alias dictionary against whole text with safe boundaries
    for alias, canonical in SKILL_ALIASES.items():
        if _text_contains_term(text, alias):
            add_skill(canonical)

    # 2. Include explicitly listed skills from resume_parser.py
    for raw_skill in parsed.skills:
        normalized = SKILL_ALIASES.get(raw_skill.strip().lower(), raw_skill.strip())
        if normalized:
            add_skill(normalized)

    return found


def _text_contains_term(text: str, term: str) -> bool:
    escaped = re.escape(term)
    # Use non-alphanumeric boundaries so C++, .NET, Node.js, CI/CD match cleanly
    pattern = rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])"
    return bool(re.search(pattern, text, re.IGNORECASE))


def _evaluate_jd_keywords(
    resume_text: str,
    jd_text: str,
    resume_skills: list[str],
) -> tuple[float, list[str], list[str], list[str], list[ATSRecommendation]]:
    findings: list[str] = []
    recs: list[ATSRecommendation] = []

    jd_canonical = _extract_jd_canonical_skills(jd_text)
    resume_set = {s.lower() for s in resume_skills}

    # Supplement with high-signal JD domain tokens not in SKILL_ALIASES
    extra_jd_terms = _extract_domain_terms(jd_text, exclude={s.lower() for s in jd_canonical})
    target_terms = jd_canonical + extra_jd_terms

    if not target_terms:
        return (
            0.7,
            list(resume_skills[:15]),
            [],
            ["Job description contained few identifiable technical keywords; falling back to resume skill density."],
            [],
        )

    matched: list[str] = []
    missing: list[str] = []

    for term in target_terms:
        if term.lower() in resume_set or _text_contains_term(resume_text, term):
            matched.append(term)
        else:
            missing.append(term)

    # Weight canonical dictionary skills slightly higher than generic domain tokens
    canonical_lower = {s.lower() for s in jd_canonical}
    total_w = sum(2.0 if t.lower() in canonical_lower else 1.0 for t in target_terms)
    matched_w = sum(2.0 if t.lower() in canonical_lower else 1.0 for t in matched)
    ratio = matched_w / total_w if total_w > 0 else 0.0

    findings.append(f"Matched {len(matched)} of {len(target_terms)} extracted job-description keywords.")
    if missing:
        top_missing = ", ".join(missing[:6])
        findings.append(f"Missing key terms: {top_missing}.")
        priority = "high" if ratio < 0.6 else "medium"
        recs.append(
            ATSRecommendation(
                priority=priority,
                category="Keywords",
                message=f"Incorporate missing job-description keywords where truthful: {', '.join(missing[:8])}.",
            )
        )

    return ratio, matched, missing, findings, recs


def _extract_jd_canonical_skills(jd_text: str) -> list[str]:
    counts: dict[str, int] = {}
    for alias, canonical in SKILL_ALIASES.items():
        escaped = re.escape(alias)
        matches = re.findall(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", jd_text, re.IGNORECASE)
        if matches:
            counts[canonical] = counts.get(canonical, 0) + len(matches)
    # Sort most-frequently-mentioned JD skills first
    return [k for k, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def _extract_domain_terms(jd_text: str, exclude: set[str]) -> list[str]:
    tokens = re.findall(r"\b[A-Za-z][A-Za-z0-9+#.\-]{2,24}\b", jd_text)
    freq: dict[str, tuple[str, int]] = {}
    for tok in tokens:
        low = tok.lower().strip(".-")
        if not low or low in STOP_WORDS or low in exclude or low in SKILL_ALIASES:
            continue
        if low.isdigit():
            continue
        # Skip plain adverbs/verbs ending in -ing/-ly unless capitalized acronym
        if not tok.isupper() and (low.endswith("ly") or len(low) < 3):
            continue
        prev = freq.get(low)
        display = tok if tok.isupper() or any(c.isupper() for c in tok[1:]) else low
        freq[low] = (display if not prev else prev[0], (prev[1] if prev else 0) + 1)

    # Keep terms repeated >=2 times or uppercase acronyms (e.g., SOC2, HIPAA, ETL)
    candidates = [
        (disp, cnt)
        for disp, cnt in freq.values()
        if cnt >= 2 or (disp.isupper() and 2 <= len(disp) <= 8)
    ]
    candidates.sort(key=lambda item: (-item[1], item[0]))
    return [disp for disp, _ in candidates[:12]]


def _estimate_work_years(resume_text: str, parsed: ParsedResume) -> int | None:
    """
    Prefer date ranges inside the Experience section so education graduation
    years do not inflate work experience. Falls back to resume_parser's estimate.
    """
    exp_match = re.search(
        rf"(?is)(?:^|\n)\s*{SECTION_PATTERNS['experience']}\s*[:\n](.*?)(?:\n\s*(?:{SECTION_PATTERNS['education']}|{SECTION_PATTERNS['skills']}|{SECTION_PATTERNS['projects']}|{SECTION_PATTERNS['certifications']})\s*[:\n]|\Z)",
        resume_text,
    )
    if exp_match:
        exp_block = exp_match.group(1)
        years = [int(y) for y in re.findall(r"\b(20[0-2]\d|19[8-9]\d)\b", exp_block)]
        if len(years) >= 2:
            span = max(years) - min(years)
            if 0 <= span <= 50:
                return span
    return parsed.years_of_experience


def _evaluate_experience_alignment(
    resume_text: str,
    jd_text: str,
    res_years: int | None,
) -> tuple[float, list[str], list[ATSRecommendation]]:
    findings: list[str] = []
    recs: list[ATSRecommendation] = []
    score_parts: list[float] = []

    # 1. Years of experience comparison
    jd_years_matches = [
        int(y)
        for y in re.findall(r"\b(\d{1,2})\+?\s*(?:-\s*\d{1,2}\s*)?years?\b", jd_text, re.IGNORECASE)
        if 0 < int(y) <= 25
    ]
    req_years = max(jd_years_matches) if jd_years_matches else None

    if req_years is not None:
        if res_years is None:
            score_parts.append(0.35)
            findings.append(f"Job asks for {req_years}+ years of experience, but resume dates could not be clearly parsed.")
            recs.append(
                ATSRecommendation(
                    priority="high",
                    category="Experience",
                    message=f"Include clear start/end years (e.g., 2021 - 2025) on each role so ATS parsers can verify {req_years}+ years of experience.",
                )
            )
        elif res_years >= req_years:
            score_parts.append(1.0)
            findings.append(f"Estimated {res_years} years of experience meets the {req_years}+ year requirement.")
        elif res_years >= max(1, req_years - 2):
            score_parts.append(0.65)
            findings.append(f"Estimated {res_years} years of experience is slightly below the {req_years}+ years requested.")
        else:
            score_parts.append(0.3)
            findings.append(f"Experience gap: resume shows ~{res_years} year(s) vs. {req_years}+ years requested.")
            recs.append(
                ATSRecommendation(
                    priority="medium",
                    category="Experience",
                    message=f"Highlight relevant internships, projects, or scope if targeting a {req_years}+ year role.",
                )
            )
    else:
        if res_years is not None:
            score_parts.append(0.9)
            findings.append(f"Detected ~{res_years} years of work history from role date ranges.")
        else:
            score_parts.append(0.55)
            findings.append("No explicit year requirement in JD; add clear role dates to strengthen timeline parsing.")

    # 2. Seniority cue alignment
    jd_seniority = _detect_seniority(jd_text)
    res_seniority = _detect_seniority(resume_text[:1500])
    if jd_seniority is not None and res_seniority is not None:
        diff = res_seniority - jd_seniority
        if diff >= 0:
            score_parts.append(1.0)
            findings.append("Seniority cues align well with the target role level.")
        elif diff == -1:
            score_parts.append(0.65)
            findings.append("Target role appears one seniority tier above your current resume titles.")
        else:
            score_parts.append(0.35)
            findings.append("Significant seniority gap between target role and current resume titles.")
    else:
        score_parts.append(0.8)

    ratio = sum(score_parts) / len(score_parts) if score_parts else 0.7
    return ratio, findings, recs


def _detect_seniority(text: str) -> int | None:
    ranks = [
        rank
        for word, rank in SENIORITY_RANK.items()
        if re.search(rf"\b{re.escape(word)}\b", text, re.IGNORECASE)
    ]
    return max(ranks) if ranks else None


def _evaluate_sections(
    parsed: ParsedResume,
    detected_sections: list[str],
) -> tuple[float, list[str], list[ATSRecommendation]]:
    findings: list[str] = []
    recs: list[ATSRecommendation] = []
    points = 0.0
    max_points = 7.0

    if parsed.email:
        points += 1.0
    else:
        recs.append(ATSRecommendation("high", "Contact", "Add a clearly formatted email address at the top of your resume."))

    if parsed.phone:
        points += 1.0
    else:
        recs.append(ATSRecommendation("medium", "Contact", "Add a phone number in standard format (e.g., +1 555-123-4567)."))

    if parsed.linkedin_url or parsed.github_url:
        points += 1.0
    else:
        recs.append(ATSRecommendation("low", "Contact", "Include a LinkedIn or GitHub profile URL."))

    core_sections = ["summary", "experience", "skills", "education"]
    missing_sections = [s for s in core_sections if s not in detected_sections]
    points += len(core_sections) - len(missing_sections)

    if not missing_sections:
        findings.append("All core ATS sections (Summary, Experience, Skills, Education) and contact details detected.")
    else:
        missing_str = ", ".join(s.title() for s in missing_sections)
        findings.append(f"Missing standard ATS section heading(s): {missing_str}.")
        recs.append(
            ATSRecommendation(
                priority="high" if "experience" in missing_sections or "skills" in missing_sections else "medium",
                category="Structure",
                message=f"Use standard section headings for: {missing_str}.",
            )
        )

    return points / max_points, findings, recs


def _evaluate_impact(text: str) -> tuple[float, list[str], list[ATSRecommendation]]:
    findings: list[str] = []
    recs: list[ATSRecommendation] = []

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    bullet_lines = [ln for ln in lines if re.match(r"^(?:[-•*·]|\d+[.)])\s+", ln)]

    # Metric occurrences (%, $, multipliers, numbers with units/scale)
    metric_matches = re.findall(
        r"(?:\$\s?\d[\d,]*(?:\.\d+)?[kKmMbB]?|\b\d+(?:\.\d+)?\s?%|\b\d+(?:\.\d+)?x\b|\b\d{1,3}(?:,\d{3})+\+?|\b\d+\+\s*(?:users|engineers|clients|customers|requests|services|projects|years|months|days|hours)\b)",
        text,
        re.IGNORECASE,
    )
    metric_count = len(metric_matches)

    # Action verbs starting bullet lines (or sentences)
    verb_hits = 0
    for ln in bullet_lines or lines:
        cleaned = re.sub(r"^(?:[-•*·]|\d+[.)])\s*", "", ln)
        first_word = re.findall(r"[A-Za-z]+", cleaned[:25])
        if first_word and first_word[0].lower() in STRONG_ACTION_VERBS:
            verb_hits += 1

    weak_hits = [p for p in WEAK_PHRASES if p in text.lower()]

    bullet_score = 1.0 if len(bullet_lines) >= 4 else (0.6 if len(bullet_lines) >= 1 else 0.2)
    metric_score = min(1.0, metric_count / 4.0)
    verb_denom = max(1, len(bullet_lines) if bullet_lines else 5)
    verb_score = min(1.0, verb_hits / max(2, verb_denom * 0.5))
    weak_penalty = min(0.25, 0.1 * len(weak_hits))

    ratio = max(0.0, min(1.0, 0.30 * bullet_score + 0.40 * metric_score + 0.30 * verb_score - weak_penalty))

    findings.append(f"Found {len(bullet_lines)} bullet points, {metric_count} quantified metric(s), and {verb_hits} strong action-verb opener(s).")
    if metric_count < 3:
        recs.append(
            ATSRecommendation(
                priority="high",
                category="Impact",
                message="Quantify more achievements with numbers (%, $, latency/time saved, user scale, or team size).",
            )
        )
    if len(bullet_lines) < 3:
        recs.append(
            ATSRecommendation(
                priority="medium",
                category="Impact",
                message="Format experience achievements as concise bullet points rather than dense paragraphs.",
            )
        )
    if weak_hits:
        recs.append(
            ATSRecommendation(
                priority="medium",
                category="Impact",
                message=f"Replace passive phrasing ({', '.join(weak_hits[:3])}) with direct action verbs (e.g., Built, Reduced, Automated).",
            )
        )

    return ratio, findings, recs


def _evaluate_formatting(
    text: str,
    word_count: int,
    page_count: int | None,
    pdf_warnings: list[str],
) -> tuple[float, list[str], list[ATSRecommendation]]:
    findings: list[str] = []
    recs: list[ATSRecommendation] = []
    score = 1.0

    # Word count bounds
    if word_count < 180:
        score -= 0.35
        findings.append(f"Resume is very short ({word_count} words); ATS parsers may have insufficient context.")
        recs.append(
            ATSRecommendation(
                priority="high",
                category="Formatting",
                message="Expand experience and skills detail (aim for ~350-850 words for most roles).",
            )
        )
    elif word_count > 1300:
        score -= 0.2
        findings.append(f"Resume is lengthy ({word_count} words); consider tightening older roles.")
        recs.append(
            ATSRecommendation(
                priority="low",
                category="Formatting",
                message="Trim verbose bullets to keep the resume crisp and scannable.",
            )
        )
    else:
        findings.append(f"Word count ({word_count} words) is within a healthy ATS range.")

    # PDF page count
    if page_count is not None:
        if page_count <= 2:
            findings.append(f"PDF length is {page_count} page(s), ideal for ATS screening.")
        elif page_count == 3:
            score -= 0.1
            findings.append("PDF is 3 pages; acceptable for senior roles, though 1-2 pages is preferred.")
        else:
            score -= 0.3
            findings.append(f"PDF is {page_count} pages, which exceeds standard 1-2 page ATS expectations.")
            recs.append(
                ATSRecommendation(
                    priority="medium",
                    category="Formatting",
                    message="Condense your PDF resume to 1-2 pages so key qualifications aren't buried.",
                )
            )

    # Replacement glyphs / encoding artifacts
    if "\ufffd" in text:
        score -= 0.25
        findings.append("Detected unreadable replacement characters (encoding/font extraction issue).")
        recs.append(
            ATSRecommendation(
                priority="high",
                category="Formatting",
                message="Re-export your PDF using standard embedded fonts (avoid custom icon glyphs or Canva/Figma curves).",
            )
        )

    # Heavy table/column pipes beyond contact header
    body_lines = [ln for ln in text.splitlines()[4:] if ln.strip()]
    pipe_lines = sum(1 for ln in body_lines if ln.count("|") >= 2 or "\t" in ln)
    if pipe_lines >= 4:
        score -= 0.2
        findings.append("Detected multi-column or table-like separators that can scramble ATS reading order.")
        recs.append(
            ATSRecommendation(
                priority="medium",
                category="Formatting",
                message="Prefer a single-column layout without multi-cell tables so ATS parsers read lines in order.",
            )
        )

    # PDF extraction warnings (e.g., empty/image-only pages)
    if pdf_warnings:
        score -= min(0.35, 0.2 * len(pdf_warnings))
        findings.extend(pdf_warnings)
        recs.append(
            ATSRecommendation(
                priority="high",
                category="Formatting",
                message="Ensure every page uses selectable text rather than embedded images or scanned pages.",
            )
        )

    return max(0.0, min(1.0, score)), findings, recs


def _evaluate_general_skills(
    resume_skills: list[str],
) -> tuple[float, list[str], list[ATSRecommendation]]:
    count = len(resume_skills)
    recs: list[ATSRecommendation] = []
    if count >= 8:
        ratio = 1.0
        findings = [f"Identified {count} distinct recognized skills/technologies."]
    elif count >= 4:
        ratio = 0.7
        findings = [f"Identified {count} recognized skills; adding more role-specific tools can improve ATS search hits."]
        recs.append(
            ATSRecommendation(
                priority="medium",
                category="Skills",
                message="Expand your Skills section with concrete tools, frameworks, and methodologies you've used.",
            )
        )
    else:
        ratio = max(0.15, count * 0.15)
        findings = [f"Only {count} recognized skill(s) extracted."]
        recs.append(
            ATSRecommendation(
                priority="high",
                category="Skills",
                message="Add a dedicated Skills section with comma-separated hard skills and tools.",
            )
        )
    return ratio, findings, recs


def _prioritize_recommendations(recs: list[ATSRecommendation]) -> list[ATSRecommendation]:
    rank = {"high": 0, "medium": 1, "low": 2}
    deduped: list[ATSRecommendation] = []
    seen: set[str] = set()
    for r in sorted(recs, key=lambda item: rank.get(item.priority, 9)):
        if r.message not in seen:
            seen.add(r.message)
            deduped.append(r)
    return deduped[:8]


def _score_to_grade(score: int) -> str:
    if score >= 85:
        return "Strong"
    if score >= 70:
        return "Good"
    if score >= 50:
        return "Needs Work"
    return "At Risk"


# ─── Optional Server-Side Gemini Enrichment ───────────────────────────────────

_gemini_rr_index = 0


def _ordered_keys_round_robin(keys: list[str]) -> list[str]:
    """Rotate starting key per call so free-tier quota spreads across all keys."""
    global _gemini_rr_index
    if len(keys) <= 1:
        return keys
    idx = _gemini_rr_index % len(keys)
    _gemini_rr_index += 1
    return keys[idx:] + keys[:idx]


async def enrich_with_gemini(
    result: ATSScoreResult,
    resume_text: str,
    job_description: str = "",
) -> ATSScoreResult:
    """
    Best-effort AI coaching layer on top of the deterministic ATSScoreResult.
    Uses server-side Gemini free-tier model with multi-key round-robin + 429
    quota rotation. Never alters deterministic scores; silently returns the
    original result if no keys are configured or if Gemini fails.
    """
    import asyncio
    import json
    from app.config import settings
    from app.agent.llm_client import run_with_key_rotation

    keys = settings.get_gemini_api_keys()
    if not keys:
        return result

    ordered_keys = _ordered_keys_round_robin(keys)
    model_name = settings.gemini_model or "gemini-2.5-flash"

    prompt = (
        "You are an expert technical recruiter & ATS specialist.\n"
        f"Current deterministic ATS score: {result.overall_score}/100 ({result.grade}), mode={result.mode}.\n"
        f"Matched keywords: {', '.join(result.matched_keywords[:15]) or 'none'}.\n"
        f"Missing keywords: {', '.join(result.missing_keywords[:15]) or 'none'}.\n\n"
        "Give up to 3 concise, high-impact, specific resume improvement tips based on the resume "
        "and job description below. Do not repeat generic advice already obvious from the score.\n"
        'Return ONLY a JSON array of objects with keys: "priority" ("high"|"medium"|"low"), '
        '"category" (short label like "AI Coaching"), and "message" (1-2 sentences max).\n\n'
        f"RESUME:\n{resume_text[:6000]}\n\n"
        f"JOB DESCRIPTION:\n{job_description[:3000] if job_description else '(none provided)'}"
    )

    async def _call_gemini(api_key: str) -> str:
        from google import genai

        client = genai.Client(api_key=api_key)
        response = await asyncio.to_thread(
            client.models.generate_content,
            model=model_name,
            contents=prompt,
        )
        return response.text or "[]"

    try:
        raw = await run_with_key_rotation(ordered_keys, _call_gemini)
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
        items = json.loads(cleaned)
        if not isinstance(items, list):
            return result

        existing_msgs = {r.message for r in result.recommendations}
        ai_recs: list[ATSRecommendation] = []
        for item in items[:3]:
            if not isinstance(item, dict):
                continue
            msg = str(item.get("message", "")).strip()
            if not msg or msg in existing_msgs:
                continue
            prio = str(item.get("priority", "medium")).lower()
            if prio not in ("high", "medium", "low"):
                prio = "medium"
            cat = str(item.get("category", "AI Coaching")).strip() or "AI Coaching"
            ai_recs.append(
                ATSRecommendation(
                    priority=prio,
                    category=cat,
                    message=msg,
                    source="ai",
                )
            )
            existing_msgs.add(msg)

        if ai_recs:
            result.recommendations = (result.recommendations + ai_recs)[:10]
    except Exception:
        # Best-effort only: deterministic score & rule recommendations are always preserved
        return result

    return result
