"""
Behavior tests for app/services/ats_scorer.py — deterministic no-login ATS scoring engine.

Run:
    python -m pytest tests/test_ats_scorer.py -v
"""
import pytest

from app.services.ats_scorer import score_resume


STRONG_RESUME = """
Parth Bajaj
parth@example.com | +1 (555) 123-4567 | San Francisco, CA
linkedin.com/in/parthbajaj | github.com/parthbajaj

SUMMARY
Backend engineer with 6+ years of experience building high-throughput APIs and cloud platforms.

SKILLS
Python, FastAPI, PostgreSQL, Docker, Kubernetes, AWS, Redis, TypeScript, React

EXPERIENCE
Senior Software Engineer | Acme Corp | 2021 - 2025
- Architected FastAPI microservices handling 12,000 req/s and reduced p95 latency by 38%
- Automated CI/CD pipelines with Docker and Kubernetes, cutting deploy time from 45m to 8m
- Mentored 4 engineers and drove database query optimization saving $40,000/year in RDS costs

Software Engineer | StartupX | 2019 - 2021
- Built React and TypeScript customer dashboard adopted by 25,000+ monthly active users
- Implemented Redis caching layer that improved API throughput by 2.4x

EDUCATION
B.S. in Computer Science | State University | 2015 - 2019
"""


def test_general_audit_scores_well_structured_resume_high():
    result = score_resume(STRONG_RESUME)

    assert result.mode == "general_audit"
    assert 75 <= result.overall_score <= 100
    assert result.grade in ("Strong", "Good")
    assert len(result.pillars) == 4
    assert sum(p.max_score for p in result.pillars) == 100
    assert result.parsed_summary.email == "parth@example.com"
    assert "experience" in result.parsed_summary.detected_sections
    assert "skills" in result.parsed_summary.detected_sections
    assert "education" in result.parsed_summary.detected_sections


def test_jd_match_normalizes_aliases_and_surfaces_missing_keywords():
    alias_resume = """
    Alex Rivera
    alex@example.com | 555-234-5678
    linkedin.com/in/alexrivera

    SUMMARY
    Software engineer specializing in JS and backend APIs.

    SKILLS
    Py, Postgres, K8s, Docker, FastAPI

    EXPERIENCE
    Backend Engineer | CloudCo | 2020 - 2025
    - Built REST API endpoints handling 5,000 req/s and cut latency by 40%
    - Automated container deployments using K8s and Docker

    EDUCATION
    B.S. Computer Science
    """
    jd = """
    We are hiring a Senior Backend Engineer with 5+ years of experience.
    Required skills: Python, PostgreSQL, Kubernetes, FastAPI, JavaScript, Terraform, GraphQL.
    """

    result = score_resume(alias_resume, jd)

    assert result.mode == "jd_match"
    assert len(result.pillars) == 5
    assert sum(p.max_score for p in result.pillars) == 100
    assert {"Python", "PostgreSQL", "Kubernetes", "FastAPI", "JavaScript"}.issubset(
        set(result.matched_keywords)
    )
    assert "Terraform" in result.missing_keywords
    assert "GraphQL" in result.missing_keywords
    assert any(r.category == "Keywords" for r in result.recommendations)


def test_weak_resume_scores_low_with_high_priority_recommendations():
    weak_resume = (
        "I worked on software projects and was responsible for helping with tasks "
        "in an office environment during last year without clear headings."
    )

    result = score_resume(weak_resume)

    assert result.overall_score < 55
    assert result.grade in ("Needs Work", "At Risk")
    assert any(r.priority == "high" for r in result.recommendations)


def test_formatting_penalizes_excessive_pages_tables_and_pdf_warnings():
    table_heavy_resume = STRONG_RESUME + "\n" + "\n".join(
        f"Skill {i} | Level {i} | Notes {i}" for i in range(6)
    )

    clean_result = score_resume(STRONG_RESUME, page_count=1)
    noisy_result = score_resume(
        table_heavy_resume,
        page_count=5,
        pdf_warnings=["Page(s) 2 yielded little or no selectable text."],
    )

    clean_fmt = next(p for p in clean_result.pillars if p.key == "formatting")
    noisy_fmt = next(p for p in noisy_result.pillars if p.key == "formatting")

    assert noisy_fmt.score < clean_fmt.score
    assert noisy_result.parsed_summary.page_count == 5
    assert any(r.category == "Formatting" for r in noisy_result.recommendations)


def test_experience_alignment_reflects_years_gap():
    jd = "Looking for a Senior Engineer with 6+ years of Python and FastAPI experience."
    junior_resume = (
        STRONG_RESUME
        .replace("Senior Software Engineer", "Junior Software Engineer")
        .replace("2021 - 2025", "2024 - 2025")
        .replace("2019 - 2021", "2024 - 2024")
        .replace("6+ years", "1 year")
    )

    strong_res = score_resume(STRONG_RESUME, jd)
    junior_res = score_resume(junior_resume, jd)

    strong_exp = next(p for p in strong_res.pillars if p.key == "experience")
    junior_exp = next(p for p in junior_res.pillars if p.key == "experience")

    assert strong_res.parsed_summary.years_of_experience == 6
    assert junior_res.parsed_summary.years_of_experience == 1
    assert strong_exp.score > junior_exp.score


def test_result_to_dict_is_json_ready():
    import json
    payload = score_resume(STRONG_RESUME, "Python FastAPI PostgreSQL Kubernetes engineer with 4+ years").to_dict()
    serialized = json.dumps(payload)
    assert '"overall_score"' in serialized
    assert '"pillars"' in serialized


def test_config_get_gemini_api_keys_deduplicates_and_preserves_order():
    from app.config import Settings

    s = Settings(gemini_api_keys=" key-a, key-b , key-a ", gemini_api_key="key-c")
    assert s.get_gemini_api_keys() == ["key-a", "key-b", "key-c"]

    s_empty = Settings(gemini_api_keys="", gemini_api_key="")
    assert s_empty.get_gemini_api_keys() == []


def test_ordered_keys_round_robin_rotates_starting_key():
    from app.services.ats_scorer import _ordered_keys_round_robin

    first = _ordered_keys_round_robin(["k1", "k2", "k3"])
    second = _ordered_keys_round_robin(["k1", "k2", "k3"])
    third = _ordered_keys_round_robin(["k1", "k2", "k3"])

    assert {first[0], second[0], third[0]} == {"k1", "k2", "k3"}


def test_enrich_with_gemini_rotates_on_429_and_preserves_deterministic_score(monkeypatch):
    import asyncio
    import sys
    import types
    from app.config import settings
    from app.services.ats_scorer import enrich_with_gemini

    base = score_resume(STRONG_RESUME, "Python FastAPI engineer")
    orig_score = base.overall_score

    monkeypatch.setattr(settings, "gemini_api_keys", "gemini-k1,gemini-k2")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "gemini_model", "gemini-2.5-flash")

    seen_keys: list[str] = []

    class FakeModels:
        def __init__(self, key: str):
            self.key = key

        def generate_content(self, model: str, contents: str):
            seen_keys.append(self.key)
            if len(seen_keys) == 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded; retry after 30 seconds")
            return types.SimpleNamespace(
                text='[{"priority":"high","category":"AI Coaching","message":"Highlight Kubernetes multi-region failover experience."}]'
            )

    class FakeClient:
        def __init__(self, api_key: str):
            self.models = FakeModels(api_key)

    fake_google = types.ModuleType("google")
    fake_genai = types.ModuleType("google.genai")
    fake_genai.Client = FakeClient
    fake_google.genai = fake_genai

    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)

    enriched = asyncio.run(enrich_with_gemini(base, STRONG_RESUME, "Python FastAPI engineer"))

    assert len(seen_keys) == 2
    assert seen_keys[0] != seen_keys[1]
    assert enriched.overall_score == orig_score
    assert any(
        r.source == "ai" and "Kubernetes multi-region" in r.message
        for r in enriched.recommendations
    )


