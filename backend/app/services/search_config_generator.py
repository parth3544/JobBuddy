"""Generate job search configuration from a user's resume using Gemini (with safe fallback)."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from app.agent.llm_client import (
    PROVIDER_DEFAULT_MODELS,
    get_api_keys,
    get_llm,
    run_with_key_rotation,
)
from app.config import settings
from app.rag.resume_parser import parse_resume

logger = logging.getLogger(__name__)

VALID_EXPERIENCE_LEVELS = (
    "internship",
    "entry",
    "junior",
    "mid",
    "associate",
    "senior",
    "lead",
    "exec",
)
VALID_JOB_TYPES = (
    "full-time",
    "part-time",
    "contract",
    "internship",
    "freelance",
)

_LLM_TIMEOUT_SECONDS = 10.0
_MAX_RESUME_CHARS = 8000
_MAX_KEYWORDS = 10


@dataclass
class GeneratedSearchConfig:
    """Normalized search configuration derived from a resume."""

    keywords: list[str]
    location: str | None
    experience_levels: list[str]
    job_types: list[str]
    source: str  # "gemini" | "openai" | "anthropic" | "fallback"
    model_used: str | None = None


def _clean_keyword(k: str) -> str:
    """'Languages: Java' -> 'Java'. Resume section labels must not reach job search."""
    from app.rag.resume_parser import SKILL_LABEL_RE
    return SKILL_LABEL_RE.sub("", k or "").strip()


def _dedupe_preserve_order(items: list[str], limit: int | None = None) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in items:
        val = str(raw).strip()
        key = val.lower()
        if not val or key in seen:
            continue
        seen.add(key)
        result.append(val)
        if limit is not None and len(result) >= limit:
            break
    return result


def _strip_json_fences(text: str) -> str:
    cleaned = text.strip()
    fence_match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    return cleaned


def _years_to_experience_levels(years: int | None) -> list[str]:
    if years is None:
        return ["entry", "mid"]
    if years < 1:
        return ["internship", "entry"]
    if years <= 2:
        return ["junior", "entry"]
    if years <= 5:
        return ["mid"]
    if years <= 9:
        return ["senior"]
    return ["senior", "lead"]


def _fallback_from_resume(resume_text: str) -> GeneratedSearchConfig:
    parsed = parse_resume(resume_text)
    keywords = _dedupe_preserve_order([_clean_keyword(k) for k in parsed.skills], limit=6)
    if not keywords:
        keywords = ["Software Engineer"]

    exp_levels = _years_to_experience_levels(parsed.years_of_experience)
    job_types = ["internship", "full-time"] if parsed.years_of_experience == 0 else ["full-time"]

    return GeneratedSearchConfig(
        keywords=keywords,
        location=parsed.location,
        experience_levels=exp_levels,
        job_types=job_types,
        source="fallback",
        model_used=None,
    )


def _normalize_llm_payload(
    raw_content: Any,
    provider: str,
    model_name: str,
    resume_text: str,
) -> GeneratedSearchConfig:
    if isinstance(raw_content, list):
        text = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in raw_content
        )
    else:
        text = str(raw_content or "")

    data = json.loads(_strip_json_fences(text))
    if not isinstance(data, dict):
        raise ValueError("LLM response must be a JSON object")

    raw_keywords = data.get("keywords") or []
    keywords = _dedupe_preserve_order(
        [_clean_keyword(str(k)) for k in raw_keywords if isinstance(k, str)],
        limit=_MAX_KEYWORDS,
    )
    if not keywords:
        return _fallback_from_resume(resume_text)

    raw_location = data.get("location")
    location = str(raw_location).strip() if isinstance(raw_location, str) and raw_location.strip() else None

    exp_set = set(VALID_EXPERIENCE_LEVELS)
    exp_levels = _dedupe_preserve_order(
        [str(e).lower() for e in (data.get("experience_levels") or []) if str(e).lower() in exp_set]
    )

    job_type_set = set(VALID_JOB_TYPES)
    job_types = _dedupe_preserve_order(
        [str(j).lower() for j in (data.get("job_types") or []) if str(j).lower() in job_type_set]
    )
    if not job_types:
        job_types = ["full-time"]

    return GeneratedSearchConfig(
        keywords=keywords,
        location=location,
        experience_levels=exp_levels,
        job_types=job_types,
        source=provider,
        model_used=model_name,
    )


def _build_prompt(resume_text: str) -> str:
    snippet = resume_text[:_MAX_RESUME_CHARS]
    return (
        "Analyze the following resume and extract the best job search configuration.\n"
        "Return ONLY valid JSON with these exact keys:\n"
        '- "keywords": array of 3 to 8 concise job titles or primary role+skill search terms (e.g. ["Senior Backend Engineer", "Python Developer"])\n'
        '- "location": string city/region/country or "Remote" if clear from resume, otherwise null\n'
        f'- "experience_levels": array chosen ONLY from {list(VALID_EXPERIENCE_LEVELS)}\n'
        f'- "job_types": array chosen ONLY from {list(VALID_JOB_TYPES)}\n\n'
        f"Resume:\n{snippet}"
    )


def _resolve_provider_candidates(
    llm_settings: Any | None,
    server_gemini_key: str | None,
) -> list[tuple[str, list[str], str]]:
    """Return ordered (provider, keys, model_name) candidates, preferring Gemini."""
    candidates: list[tuple[str, list[str], str]] = []
    user_provider = getattr(llm_settings, "provider", None) if llm_settings else None
    user_model = getattr(llm_settings, "model_name", None) if llm_settings else None
    user_keys = get_api_keys(llm_settings) if llm_settings else []

    if user_provider == "gemini" and user_keys:
        candidates.append((
            "gemini",
            user_keys,
            user_model or PROVIDER_DEFAULT_MODELS["gemini"],
        ))

    fallback_gemini = (settings.gemini_api_key if server_gemini_key is None else server_gemini_key).strip()
    if fallback_gemini:
        candidates.append((
            "gemini",
            [fallback_gemini],
            PROVIDER_DEFAULT_MODELS["gemini"],
        ))

    if user_provider in {"openai", "anthropic"} and user_keys:
        candidates.append((
            user_provider,
            user_keys,
            user_model or PROVIDER_DEFAULT_MODELS[user_provider],
        ))

    return candidates


async def generate_search_config_from_resume(
    resume_text: str,
    llm_settings: Any | None = None,
    server_gemini_key: str | None = None,
) -> GeneratedSearchConfig:
    """Derive a normalized job search config from resume text.

    Priority: user's Gemini key -> server default Gemini key -> user's active
    non-Gemini provider -> deterministic regex/heuristic fallback.
    """
    candidates = _resolve_provider_candidates(llm_settings, server_gemini_key)
    prompt = _build_prompt(resume_text)

    for provider, keys, model_name in candidates:
        try:
            async def _invoke(api_key: str, _p: str = provider, _m: str = model_name):
                llm = get_llm(_p, api_key, _m)
                return await asyncio.wait_for(
                    llm.ainvoke(prompt),
                    timeout=_LLM_TIMEOUT_SECONDS,
                )

            response = await run_with_key_rotation(keys, _invoke)
            content = getattr(response, "content", response)
            return _normalize_llm_payload(content, provider, model_name, resume_text)
        except Exception as exc:
            logger.warning(
                "Resume search-config generation failed with %s (%s): %s",
                provider,
                model_name,
                exc,
            )

    return _fallback_from_resume(resume_text)
