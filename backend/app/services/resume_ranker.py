"""
Internal Resume Ranker — selects the best saved resume for a job description.

WHY RANK SAVED RESUMES INSTEAD OF REWRITING ON EVERY APPLY:
  - Rewriting a resume via LLM on every application is slow, costly, and risks
    hallucinating skills or experience.
  - Users maintain a curated list of role-specific resumes (e.g., "Python
    Developer", "Backend Engineer") and choose a mode:
      * "auto_select": deterministically rank all saved resumes against the job
        title & description and pick the highest-scoring one.
      * "fixed": always use the user's default resume without switching per job.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from app.services.ats_scorer import score_resume


VALID_RESUME_MODES = {"auto_select", "fixed"}

_STOPWORDS = {
    "a", "an", "and", "at", "by", "for", "in", "of", "on", "or", "the", "to",
    "with", "resume", "cv", "role", "job", "developer", "engineer",
}


@dataclass
class RankedResumeItem:
    resume: Any
    score: float
    ats_score: int
    role_bonus: float
    matched_keywords: list[str] = field(default_factory=list)
    reason: str = ""


@dataclass
class ResumeSelectionResult:
    selected: Any | None
    mode: str
    ranked: list[RankedResumeItem] = field(default_factory=list)
    reason: str = ""


def _tokenize_role(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9+#.]+", (text or "").lower()))
    return {t for t in tokens if len(t) >= 2 and t not in _STOPWORDS}


def _pick_default(resumes: Sequence[Any]) -> Any | None:
    for r in resumes:
        if getattr(r, "is_default", False):
            return r
    return resumes[0] if resumes else None


def rank_resumes_for_job(
    resumes: Sequence[Any],
    job_title: str | None = None,
    job_description: str | None = None,
    mode: str = "auto_select",
) -> ResumeSelectionResult:
    """Rank saved resumes against a job's title & description and pick the winner."""
    if not resumes:
        return ResumeSelectionResult(selected=None, mode=mode, ranked=[], reason="No saved resumes")

    effective_mode = mode if mode in VALID_RESUME_MODES else "auto_select"
    default_resume = _pick_default(resumes)

    if effective_mode == "fixed":
        ranked = [
            RankedResumeItem(
                resume=r,
                score=100.0 if r is default_resume else 0.0,
                ats_score=0,
                role_bonus=0.0,
                reason="Default resume (fixed mode)" if r is default_resume else "Not selected (fixed mode)",
            )
            for r in resumes
        ]
        return ResumeSelectionResult(
            selected=default_resume,
            mode="fixed",
            ranked=ranked,
            reason="Fixed mode: using default resume",
        )

    job_context = "\n".join(p.strip() for p in (job_title, job_description) if p and p.strip())
    if len(job_context) < 10:
        ranked = [
            RankedResumeItem(
                resume=r,
                score=100.0 if r is default_resume else 0.0,
                ats_score=0,
                role_bonus=0.0,
                reason="Default resume (no job description provided)",
            )
            for r in resumes
        ]
        return ResumeSelectionResult(
            selected=default_resume,
            mode="auto_select",
            ranked=ranked,
            reason="No job description provided; using default resume",
        )

    job_lower = job_context.lower()
    ranked_items: list[RankedResumeItem] = []
    for r in resumes:
        ats = score_resume(r.resume_text, job_context)
        role_tokens = _tokenize_role(f"{getattr(r, 'label', '')} {getattr(r, 'target_role', '') or ''}")
        if role_tokens:
            hits = sum(1 for tok in role_tokens if tok in job_lower)
            role_bonus = round((hits / len(role_tokens)) * 15.0, 1)
        else:
            role_bonus = 0.0

        total_score = min(100.0, round(ats.overall_score + role_bonus, 1))
        ranked_items.append(
            RankedResumeItem(
                resume=r,
                score=total_score,
                ats_score=ats.overall_score,
                role_bonus=role_bonus,
                matched_keywords=ats.matched_keywords,
                reason=f"ATS {ats.overall_score} + role match {role_bonus}",
            )
        )

    ranked_items.sort(
        key=lambda item: (item.score, 1 if getattr(item.resume, "is_default", False) else 0),
        reverse=True,
    )
    winner = ranked_items[0]
    return ResumeSelectionResult(
        selected=winner.resume,
        mode="auto_select",
        ranked=ranked_items,
        reason=f"Selected '{winner.resume.label}' (score {winner.score})",
    )
