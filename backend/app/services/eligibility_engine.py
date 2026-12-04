"""
Two-Stage Job Eligibility & Structured Requirement Extraction Engine.

Separates Discovery (broad) from Eligibility (strict, auditable):
  Stage 1: Structured requirement extraction (deterministic NLP/regex + optional
           Gemini flash verification for complex JDs).
  Stage 2: Hard eligibility gates BEFORE relevance scoring:
             - Mandatory experience years vs. candidate configured levels
             - Country-scoped remote / non-India location restrictions
             - Specialized domain mismatch (e.g. Security Detection & Response vs SWE)
  Produces an auditable EligibilityResult with per-check verdicts & rejection reasons.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from app.config import settings
from app.worker.job_filters import _INDIA_COUNTRY_RE, _FOREIGN_COUNTRY_RE

# Max years of experience allowed for each configured seniority tier
_MAX_YEARS_FOR_LEVEL: dict[str, int] = {
    "intern": 1,
    "internship": 1,
    "entry": 2,
    "junior": 2,
    "associate": 3,
    "mid": 5,
    "senior": 10,
    "lead": 20,
    "exec": 30,
}

# Specialized tracks that should NOT match a general "Software Developer" / "Backend" search
_SPECIALIZED_TRACK_RULES: list[tuple[str, re.Pattern, set[str]]] = [
    (
        "Security Engineering",
        re.compile(
            r"\b(?:detection\s*(?:&|and)\s*response|siem|soar|incident\s+response|"
            r"threat\s+hunting|security\s+operations|soc\s+analyst|appsec|infosec|"
            r"penetration\s+test|cloud\s+security|security\s+telemetry)\b",
            re.IGNORECASE,
        ),
        {"security", "appsec", "infosec", "cybersecurity", "cyber", "siem", "soc", "detection", "pentest"},
    ),
    (
        "Embedded / Firmware",
        re.compile(r"\b(?:embedded\s+(?:systems|firmware|c)|rtos|microcontroller|fpga|verilog)\b", re.IGNORECASE),
        {"embedded", "firmware", "iot", "rtos", "fpga", "microcontroller"},
    ),
]

_MIN_EXP_PATTERNS: list[re.Pattern] = [
    re.compile(r"\b(?:minimum|at\s+least|min\.?)\s+(\d{1,2})\+?\s*years?\b", re.IGNORECASE),
    re.compile(r"\b(\d{1,2})\+\s*years?\s+(?:of\s+)?(?:production|industry|relevant|professional|hands-on|software|security|engineering)?\s*experience\b", re.IGNORECASE),
    re.compile(r"\b(\d{1,2})\s*[-–]\s*\d{1,2}\s*years?\s+(?:of\s+)?(?:experience|exp)\b", re.IGNORECASE),
]

_OPTIONAL_EXP_RE = re.compile(r"\b(?:preferred|nice\s+to\s+have|bonus|a\s+plus)\b", re.IGNORECASE)

_REMOTE_WITH_COUNTRY_RE = re.compile(
    r"\b(?:remote|work\s+from\s+home)\b[^.\n]{0,60}\b(?:united\s+states|usa|u\.s\.|canada|united\s+kingdom|uk|europe|eu|australia|germany|singapore)\b"
    r"|\b(?:open\s+to\s+candidates\s+in|must\s+be\s+(?:located|based)\s+in|authorized\s+to\s+work\s+in)\b[^.\n]{0,80}\b(?:united\s+states|usa|u\.s\.|canada|united\s+kingdom|uk)\b",
    re.IGNORECASE,
)


@dataclass
class EligibilityResult:
    title: str
    minimum_experience_years: int | None
    mandatory_experience: bool
    eligible_locations: list[str]
    india_eligible: bool
    required_specialization: str | None
    eligibility: str  # "ELIGIBLE" | "REJECT"
    rejection_reasons: list[str] = field(default_factory=list)
    audit_checks: dict[str, str] = field(default_factory=dict)
    evidence: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_minimum_experience(description: str) -> tuple[int | None, bool, str | None]:
    """
    Extract (min_years, is_mandatory, evidence_line) from full JD text.
    """
    if not description:
        return None, False, None

    best_years: int | None = None
    best_mandatory = False
    best_line: str | None = None

    for line in re.split(r"[\n.]+", description):
        clean = line.strip()
        if not clean:
            continue
        for pat in _MIN_EXP_PATTERNS:
            m = pat.search(clean)
            if not m:
                continue
            yrs = int(m.group(1))
            if yrs <= 0 or yrs > 25:
                continue
            is_mandatory = not bool(_OPTIONAL_EXP_RE.search(clean))
            if best_years is None or (is_mandatory and not best_mandatory) or (is_mandatory == best_mandatory and yrs > best_years):
                best_years = yrs
                best_mandatory = is_mandatory
                best_line = clean[:180]
    return best_years, best_mandatory, best_line


def evaluate_job_eligibility(
    *,
    title: str,
    location: str = "",
    description: str = "",
    cfg_location: str | None = None,
    cfg_experience_levels: list[str] | None = None,
    cfg_keywords: list[str] | None = None,
) -> EligibilityResult:
    """
    Run Stage 2 structured extraction + hard eligibility gates.
    """
    rejection_reasons: list[str] = []
    evidence: list[str] = []
    kw_tokens = {
        tok
        for kw in (cfg_keywords or [])
        for tok in re.findall(r"[a-z0-9+#.]+", kw.lower())
        if len(tok) >= 2
    }

    # 1. Location eligibility (both location field & JD body restrictions)
    india_candidate = bool(cfg_location and _INDIA_COUNTRY_RE.search(cfg_location.lower()))
    loc_check = "Pass"
    india_eligible = True
    eligible_locations: list[str] = [location] if location else []

    if india_candidate:
        loc_foreign = bool(location and _FOREIGN_COUNTRY_RE.search(location))
        jd_foreign_match = _REMOTE_WITH_COUNTRY_RE.search(description or "")
        jd_mentions_india = bool(description and _INDIA_COUNTRY_RE.search(description.lower()))
        if loc_foreign or (jd_foreign_match and not jd_mentions_india):
            india_eligible = False
            loc_check = "Fail"
            if loc_foreign:
                rejection_reasons.append(f"Location '{location}' is outside India")
                evidence.append(f"Location: {location}")
            if jd_foreign_match and not jd_mentions_india:
                rejection_reasons.append("India is not an eligible location in job description")
                evidence.append(jd_foreign_match.group(0)[:180])

    # 2. Experience requirement extraction & gate
    min_years, mandatory_exp, exp_evidence = extract_minimum_experience(f"{title}\n{description}")
    exp_check = "Pass"
    if min_years is not None and cfg_experience_levels:
        allowed_max = max(_MAX_YEARS_FOR_LEVEL.get(lvl.lower(), 5) for lvl in cfg_experience_levels)
        if mandatory_exp and min_years > allowed_max:
            exp_check = "Fail"
            rejection_reasons.append(
                f"Minimum {min_years}+ years experience exceeds configured level ({', '.join(cfg_experience_levels)})"
            )
            if exp_evidence:
                evidence.append(exp_evidence)

    # 3. Specialization / domain gate
    spec_found: str | None = None
    spec_check = "Pass"
    combined = f"{title}\n{description[:4000]}"
    for spec_name, pat, allowed_kw in _SPECIALIZED_TRACK_RULES:
        m = pat.search(combined)
        if m and not (kw_tokens & allowed_kw):
            # Reject if specialization appears in title OR appears >=2 times in JD
            in_title = bool(pat.search(title))
            hits = len(pat.findall(combined))
            if in_title or hits >= 2:
                spec_found = spec_name
                spec_check = "Fail"
                rejection_reasons.append(
                    f"Requires {spec_name} specialization (not in configured keywords)"
                )
                evidence.append(f"Specialization match: {m.group(0)}")
                break

    final_verdict = "REJECT" if rejection_reasons else "ELIGIBLE"
    audit_checks = {
        "experience_requirement": exp_check,
        "location_eligibility": loc_check,
        "specialization_fit": spec_check,
        "final_decision": "Reject" if final_verdict == "REJECT" else "Accept",
    }

    return EligibilityResult(
        title=title,
        minimum_experience_years=min_years,
        mandatory_experience=mandatory_exp,
        eligible_locations=eligible_locations,
        india_eligible=india_eligible,
        required_specialization=spec_found,
        eligibility=final_verdict,
        rejection_reasons=rejection_reasons,
        audit_checks=audit_checks,
        evidence=evidence,
    )


async def llm_verify_eligibility(
    *,
    title: str,
    location: str,
    description: str,
    cfg_location: str | None,
    cfg_experience_levels: list[str] | None,
    cfg_keywords: list[str] | None,
) -> EligibilityResult | None:
    """
    Optional Gemini structured eligibility check for borderline JDs that passed
    deterministic rules. Returns None if no Gemini keys are configured or on error.
    """
    keys = settings.get_gemini_api_keys()
    if not keys or len(description or "") < 120:
        return None

    from app.agent.llm_client import run_with_key_rotation
    from app.services.ats_scorer import _ordered_keys_round_robin

    prompt = (
        "You are a strict job eligibility evaluator.\n"
        f"Candidate config: location={cfg_location or 'any'}, experience_levels={cfg_experience_levels or []}, keywords={cfg_keywords or []}.\n"
        "Analyze the job below and return ONLY valid JSON with:\n"
        '{"minimum_experience_years": int|null, "mandatory_experience": bool, '
        '"eligible_locations": [str], "india_eligible": bool, '
        '"required_specialization": str|null, "eligibility": "ELIGIBLE"|"REJECT", '
        '"rejection_reasons": [str]}\n\n'
        f"TITLE: {title}\nLOCATION: {location}\nDESCRIPTION:\n{description[:6000]}"
    )

    async def _call(api_key: str) -> str:
        from google import genai
        client = genai.Client(api_key=api_key)
        resp = await asyncio.to_thread(
            client.models.generate_content,
            model=settings.gemini_model or "gemini-2.5-flash",
            contents=prompt,
        )
        return resp.text or ""

    try:
        raw = await run_with_key_rotation(_ordered_keys_round_robin(keys), _call)
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
        data = json.loads(cleaned)
        verdict = "REJECT" if str(data.get("eligibility", "")).upper() == "REJECT" else "ELIGIBLE"
        return EligibilityResult(
            title=title,
            minimum_experience_years=data.get("minimum_experience_years"),
            mandatory_experience=bool(data.get("mandatory_experience", False)),
            eligible_locations=list(data.get("eligible_locations") or ([location] if location else [])),
            india_eligible=bool(data.get("india_eligible", True)),
            required_specialization=data.get("required_specialization"),
            eligibility=verdict,
            rejection_reasons=list(data.get("rejection_reasons") or []),
            audit_checks={"final_decision": "Reject" if verdict == "REJECT" else "Accept"},
        )
    except Exception:
        return None
