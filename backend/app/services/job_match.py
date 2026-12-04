"""
LLM job-match rating (1–5), shared by the "Analyze match" button and autopilot.

WHY A SERVICE?
The prompt and the JSON parse lived inside the /jobs/queue/{id}/match route.
Autopilot also needs a rating before it applies on its own, so the logic moved
here and both callers use it. The route keeps its HTTP errors; autopilot treats
a failed rating as "ask the user" (see autopilot_policy.py).

Scale: 5 = perfect fit, 4 = strong match, 3 = worth trying, 2 = stretch, 1 = poor fit.
"""
import json
import re
from dataclasses import dataclass, field


class MatchScoringError(Exception):
    """The rating could not be produced (no key, bad LLM output)."""


@dataclass
class MatchResult:
    score: int
    verdict: str  # "apply" | "maybe" | "skip"
    reason: str
    missing: list[str] = field(default_factory=list)


def build_match_prompt(job, profile) -> str:
    resume_snippet = (getattr(profile, "resume_text", None) or "")[:3000]
    structured = getattr(profile, "structured_data", None) or {}
    skills = structured.get("skills", [])
    exp = structured.get("experience", [])
    exp_summary = "; ".join(
        f"{e.get('title','')} at {e.get('company','')}" for e in (exp[:3] if isinstance(exp, list) else [])
    )
    description = getattr(job, "description", None) or getattr(job, "description_snippet", None) or "Not available"

    return f"""You are a career advisor. Analyze whether this user should apply for this job.

USER PROFILE:
Name: {getattr(profile, "full_name", None) or "Not provided"}
Skills: {", ".join(skills) if skills else "See resume"}
Recent experience: {exp_summary or "See resume"}
Resume/Bio:
{resume_snippet}

JOB LISTING:
Title: {job.job_title or "Unknown"}
Company: {job.company_name or "Unknown"}
Location: {job.location or "Unknown"}
Salary: {job.salary_text or "Not specified"}
Description: {description[:3000]}

Rate the match and respond with ONLY valid JSON (no markdown):
{{
  "score": <1-5>,
  "verdict": "<apply|maybe|skip>",
  "reason": "<1-2 sentence explanation why they should or shouldn't apply>",
  "missing": ["<skill or requirement they lack>"]
}}

Score guide: 5=perfect fit, 4=strong match, 3=worth trying, 2=stretch, 1=poor fit.
verdict: apply(score≥4), maybe(score=3), skip(score≤2)."""


def parse_match_response(content: str) -> MatchResult:
    m = re.search(r"\{[\s\S]*\}", content or "")
    if not m:
        raise MatchScoringError("LLM returned unexpected format")
    try:
        data = json.loads(m.group())
    except json.JSONDecodeError as exc:
        raise MatchScoringError("Could not parse LLM response as JSON") from exc
    try:
        score = max(1, min(5, int(data.get("score", 3))))
    except (TypeError, ValueError) as exc:
        raise MatchScoringError("LLM returned a non-numeric score") from exc
    verdict = data.get("verdict")
    if verdict not in ("apply", "maybe", "skip"):
        # Missing or invalid verdict: derive it from the score.
        verdict = "apply" if score >= 4 else ("maybe" if score == 3 else "skip")
    return MatchResult(
        score=score,
        verdict=verdict,
        reason=str(data.get("reason", "")),
        missing=[str(s) for s in (data.get("missing") or [])],
    )


async def score_job_match(job, profile, llm_cfg) -> MatchResult:
    """Rate one job against the user's profile with the user's LLM keys."""
    from langchain_core.messages import HumanMessage

    from app.agent.llm_client import get_api_keys, get_llm, run_with_key_rotation

    api_keys = get_api_keys(llm_cfg)
    if not api_keys:
        raise MatchScoringError("Configure an LLM API key in Settings first")

    prompt = build_match_prompt(job, profile)
    response = await run_with_key_rotation(
        api_keys,
        lambda key: get_llm(llm_cfg.provider, key, llm_cfg.model_name).ainvoke([HumanMessage(content=prompt)]),
    )
    return parse_match_response(getattr(response, "content", str(response)))
