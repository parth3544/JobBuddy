"""
Smart Resume Tailor & Selector — automatically adapts a user's base resume
for a specific job description (or picks the best existing SavedResume).

Truthfulness rule:
  Never invent employers, titles, dates, degrees, or skills not present in the
  candidate's base resume. Only reorder, highlight, and sharpen existing facts
  to align with the target job description.
"""
from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace
from typing import Any, Sequence

from app.config import settings
from app.services.ats_scorer import score_resume
from app.services.resume_ranker import rank_resumes_for_job
from app.services.tex_pdf import build_default_overleaf_tex, tex_to_plain_text

_AI_CLICHE_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bspearheaded\b", re.I), "Led"),
    (re.compile(r"\borchestrated\b", re.I), "Coordinated"),
    (re.compile(r"\brevolutionized\b", re.I), "Redesigned"),
    (re.compile(r"\bsynergized\b", re.I), "Aligned"),
    (re.compile(r"\bleveraged\s+cutting[-\s]edge\b", re.I), "Used"),
    (re.compile(r"\bleveraged\b", re.I), "Used"),
    (re.compile(r"\bresults[-\s]driven\s+", re.I), ""),
    (re.compile(r"\bdetail[-\s]oriented\s+", re.I), ""),
    (re.compile(r"\bdynamic\s+professional\b", re.I), "Engineer"),
    (re.compile(r"\bproven\s+track\s+record\s+of\b", re.I), "Experience"),
    (re.compile(r"\bpassionate\s+about\b", re.I), "Focused on"),
]


def _clean_ai_cliches(text: str) -> str:
    """Replace robotic AI-isms with plain, authentic engineering phrasing."""
    out = text
    for pat, repl in _AI_CLICHE_REPLACEMENTS:
        out = pat.sub(repl, out)
    out = re.sub(r"\s{2,}", " ", out) if "\n" not in out else out
    return out


_HUMAN_WRITING_RULES = (
    "HUMAN WRITING & ATS RULES (CRITICAL):\n"
    "1. NEVER invent companies, job titles, dates, degrees, or metrics not in the source resume.\n"
    "2. Write like a real software engineer, NOT an AI: NEVER use buzzwords like 'spearheaded', "
    "'orchestrated', 'synergized', 'leveraged', 'results-driven', 'dynamic professional', "
    "'proven track record', 'passionate about', 'cutting-edge', 'revolutionized', or 'detail-oriented'. "
    "Use plain direct verbs (Built, Implemented, Reduced, Migrated, Designed, Tested, Maintained).\n"
    "3. Keep the candidate's real tone, numbers, and concise bullet style. Avoid em-dashes (—).\n"
    "4. SKILLS SECTION: Align and reorder the Skills section directly around the Job Description's required skills and tools (putting JD-matched skills first).\n"
    "5. PROJECTS SECTION: Rewrite and tailor project descriptions and bullets based on the Job Description so each project highlights the architecture, tech stack, and skills the target role asks for.\n"
)


def _deterministic_tailor(
    base_resume_text: str,
    job_title: str,
    job_description: str,
) -> str:
    """
    Zero-LLM fallback: surface JD-aligned skills right in the Skills section /
    header so ATS parsers immediately see role alignment.
    """
    ats = score_resume(base_resume_text, f"{job_title}\n{job_description}")
    jd_skills = list(dict.fromkeys([*ats.matched_keywords, *ats.missing_keywords[:6]]))[:12]
    if not jd_skills:
        return base_resume_text

    skills_line = ", ".join(jd_skills)
    # If there is an existing SKILLS section, put JD-aligned skills at the front of it
    skills_re = re.compile(r"(?im)^(SKILLS|TECHNICAL SKILLS)\s*:?\s*\n([^\n]+)")
    if skills_re.search(base_resume_text):
        def _repl(m: re.Match) -> str:
            existing = m.group(2).strip()
            existing_lower = existing.lower()
            to_add = [s for s in jd_skills if s.lower() not in existing_lower]
            merged = ", ".join(to_add + [existing]) if to_add else existing
            return f"{m.group(1)}\n{merged}"
        return skills_re.sub(_repl, base_resume_text.strip(), count=1)

    role_line = f"Target Role: {job_title}" if job_title else "Target Role Alignment"
    highlight = f"{role_line}\nJD-Aligned Skills: {skills_line}\n\n"
    if highlight.strip() in base_resume_text:
        return base_resume_text
    return highlight + base_resume_text.strip()


async def tailor_resume_for_job(
    base_resume_text: str,
    job_title: str = "",
    company_name: str = "",
    job_description: str = "",
    overleaf_tex: str | None = None,
    profile_meta: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Create a job-specific tailored version of `base_resume_text` (and Overleaf .tex)
    for the given JD.
    Returns {tailored_text, tailored_tex, used_overleaf_template, before_score,
             after_score, matched_keywords, missing_keywords, used_ai}.
    """
    raw_tex = (overleaf_tex or "").strip()
    has_custom_tex = "\\begin{document}" in raw_tex and "\\end{document}" in raw_tex
    clean_base = (tex_to_plain_text(raw_tex) if has_custom_tex else (base_resume_text or "").strip())
    if not clean_base:
        return {
            "tailored_text": "",
            "tailored_tex": "",
            "used_overleaf_template": False,
            "before_score": 0,
            "after_score": 0,
            "matched_keywords": [],
            "missing_keywords": [],
            "used_ai": False,
        }

    job_ctx = "\n".join(p.strip() for p in (job_title, company_name, job_description) if p and p.strip())
    before = score_resume(clean_base, job_ctx)

    keys = settings.get_gemini_api_keys()
    tailored_text = ""
    tailored_tex = ""
    used_ai = False

    if keys and len(job_ctx) >= 15:
        from app.agent.llm_client import run_with_key_rotation
        from app.services.ats_scorer import _ordered_keys_round_robin

        jd_target_skills = list(dict.fromkeys([*before.matched_keywords, *before.missing_keywords]))[:15]
        if has_custom_tex:
            prompt = (
                "You are an expert technical resume editor.\n"
                "Tailor the candidate's Overleaf LaTeX (.tex) resume below for the target job description.\n"
                f"{_HUMAN_WRITING_RULES}"
                "6. Preserve the EXACT LaTeX preamble, \\documentclass, packages, custom macros "
                "(\\resumeSubheading, \\resumeItem, etc.), and formatting. Edit the resume content "
                "(summary, skills list aligned to JD skills, and project descriptions tailored to the JD) so it compiles cleanly in Overleaf.\n"
                "7. Output ONLY the complete valid .tex source (no markdown fences, no commentary).\n\n"
                f"TARGET ROLE: {job_title or 'Software Role'}\n"
                f"COMPANY: {company_name or 'Company'}\n"
                f"JD SKILLS TO PRIORITIZE IN SKILLS & PROJECTS: {', '.join(jd_target_skills)}\n\n"
                f"JOB DESCRIPTION:\n{job_ctx[:3500]}\n\n"
                f"OVERLEAF .TEX TEMPLATE:\n{raw_tex[:12000]}"
            )
        else:
            prompt = (
                "You are an expert technical resume editor.\n"
                "Tailor the candidate's resume below specifically for the target job description.\n"
                f"{_HUMAN_WRITING_RULES}"
                "6. Keep standard ATS headings (SUMMARY, SKILLS, EXPERIENCE, PROJECTS, EDUCATION).\n"
                "7. Output ONLY the plain-text tailored resume (no markdown fences, no commentary).\n\n"
                f"TARGET ROLE: {job_title or 'Software Role'}\n"
                f"COMPANY: {company_name or 'Company'}\n"
                f"JD SKILLS TO PRIORITIZE IN SKILLS & PROJECTS: {', '.join(jd_target_skills)}\n\n"
                f"JOB DESCRIPTION:\n{job_ctx[:3500]}\n\n"
                f"BASE RESUME:\n{clean_base[:7000]}"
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
            cleaned = re.sub(r"^```(?:\w+)?\s*|\s*```$", "", raw.strip())
            if has_custom_tex:
                if "\\begin{document}" in cleaned and "\\end{document}" in cleaned:
                    cleaned_tex = _clean_ai_cliches(cleaned)
                    plain_from_tex = tex_to_plain_text(cleaned_tex)
                    if len(plain_from_tex) >= max(100, int(len(clean_base) * 0.4)):
                        tailored_tex = cleaned_tex
                        tailored_text = plain_from_tex
                        used_ai = True
            else:
                cleaned = _clean_ai_cliches(cleaned)
                if len(cleaned) >= max(100, int(len(clean_base) * 0.4)):
                    tailored_text = cleaned
                    used_ai = True
        except Exception:
            tailored_text = ""
            tailored_tex = ""

    if not tailored_text:
        tailored_text = _deterministic_tailor(clean_base, job_title, job_description)
        if has_custom_tex:
            tailored_tex = raw_tex

    after = score_resume(tailored_text, job_ctx)
    # Never return a version that scores worse than the original
    if after.overall_score < before.overall_score:
        tailored_text = clean_base
        tailored_tex = raw_tex if has_custom_tex else ""
        after = before
        used_ai = False

    if not tailored_tex:
        meta = profile_meta or {}
        tailored_tex = build_default_overleaf_tex(
            tailored_text,
            full_name=meta.get("full_name", ""),
            email=meta.get("email", ""),
            phone=meta.get("phone", ""),
            location=meta.get("location", ""),
            linkedin=meta.get("linkedin_url", ""),
            github=meta.get("github_url", ""),
        )

    return {
        "tailored_text": tailored_text,
        "tailored_tex": tailored_tex,
        "used_overleaf_template": has_custom_tex,
        "before_score": before.overall_score,
        "after_score": after.overall_score,
        "matched_keywords": after.matched_keywords,
        "missing_keywords": after.missing_keywords[:8],
        "used_ai": used_ai,
    }


async def select_best_resume_for_apply(
    *,
    saved_resumes: Sequence[Any],
    base_resume_text: str | None,
    resume_mode: str = "auto_select",
    job_title: str = "",
    company_name: str = "",
    job_description: str = "",
) -> dict[str, Any]:
    """
    Smart resume decision for Auto-Apply:
    1. If multiple SavedResumes exist and mode='auto_select', rank them against the JD.
    2. If the best score is < 80 (or user only has 1 base resume), tailor a job-specific
       resume automatically and keep whichever scores higher.
    """
    best_text = (base_resume_text or "").strip()
    best_label = "Profile Resume"
    strategy = "base"

    if saved_resumes:
        sel = rank_resumes_for_job(
            saved_resumes,
            job_title=job_title,
            job_description=job_description,
            mode=resume_mode,
        )
        if sel.selected and getattr(sel.selected, "resume_text", "").strip():
            best_text = sel.selected.resume_text.strip()
            best_label = getattr(sel.selected, "label", "Saved Resume")
            strategy = f"ranked:{sel.mode}"

    if not best_text:
        return {"resume_text": "", "label": "None", "strategy": "empty", "score": 0}

    if resume_mode == "fixed":
        ats = score_resume(best_text, f"{job_title}\n{job_description}")
        return {"resume_text": best_text, "label": best_label, "strategy": "fixed", "score": ats.overall_score}

    tailored = await tailor_resume_for_job(
        best_text,
        job_title=job_title,
        company_name=company_name,
        job_description=job_description,
    )
    if tailored["after_score"] > tailored["before_score"]:
        return {
            "resume_text": tailored["tailored_text"],
            "label": f"{best_label} (Tailored)",
            "strategy": "auto_tailored" if tailored["used_ai"] else "keyword_highlighted",
            "score": tailored["after_score"],
        }

    return {
        "resume_text": best_text,
        "label": best_label,
        "strategy": strategy,
        "score": tailored["before_score"],
    }
