"""
Unit tests for resume_tailor.py — job-specific resume tailoring & smart selection.
"""
import asyncio
import sys
import types
from types import SimpleNamespace

from app.services.resume_tailor import select_best_resume_for_apply, tailor_resume_for_job


BASE_RESUME = """
Parth Bajaj
parth@example.com | +1 555-123-4567

SUMMARY
Software engineer building web APIs and backend services.

SKILLS
JavaScript, React, Python, FastAPI, PostgreSQL, Docker

EXPERIENCE
Software Engineer | Acme | 2022 - 2025
- Built FastAPI microservices and PostgreSQL pipelines handling 5,000 req/s
- Containerized services with Docker

EDUCATION
B.S. Computer Science
"""


def test_tailor_resume_fallback_never_drops_below_base_score(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "gemini_api_keys", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")

    res = asyncio.run(
        tailor_resume_for_job(
            BASE_RESUME,
            job_title="Python FastAPI Engineer",
            company_name="CloudCo",
            job_description="Looking for Python, FastAPI, PostgreSQL, Docker engineer.",
        )
    )
    assert res["after_score"] >= res["before_score"]
    assert "Python" in res["matched_keywords"]
    assert res["tailored_text"]


def test_tailor_resume_uses_gemini_when_configured(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "gemini_api_keys", "gem-key-1")
    monkeypatch.setattr(settings, "gemini_api_key", "")

    tailored_output = BASE_RESUME.replace(
        "Software engineer building web APIs and backend services.",
        "Python & FastAPI Backend Engineer specializing in PostgreSQL and Docker.",
    )

    captured_prompts: list[str] = []

    class FakeModels:
        def generate_content(self, model: str, contents: str):
            captured_prompts.append(contents)
            return types.SimpleNamespace(text=tailored_output)

    class FakeClient:
        def __init__(self, api_key: str):
            self.models = FakeModels()

    fake_google = types.ModuleType("google")
    fake_genai = types.ModuleType("google.genai")
    fake_genai.Client = FakeClient
    fake_google.genai = fake_genai
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)

    res = asyncio.run(
        tailor_resume_for_job(
            BASE_RESUME,
            job_title="Python FastAPI Backend Engineer",
            job_description="Python, FastAPI, PostgreSQL, Docker",
        )
    )
    assert res["used_ai"] is True
    assert "Python & FastAPI Backend Engineer" in res["tailored_text"]
    assert captured_prompts and "PROJECTS SECTION" in captured_prompts[0]
    assert "JD SKILLS TO PRIORITIZE IN SKILLS & PROJECTS" in captured_prompts[0]


def test_select_best_resume_for_apply_works_with_no_saved_resumes(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "gemini_api_keys", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")

    res = asyncio.run(
        select_best_resume_for_apply(
            saved_resumes=[],
            base_resume_text=BASE_RESUME,
            job_title="Python Developer",
            job_description="Python, FastAPI, PostgreSQL",
        )
    )
    assert res["resume_text"]
    assert res["score"] > 0


def test_select_best_resume_for_apply_picks_best_saved_resume(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "gemini_api_keys", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")

    r_py = SimpleNamespace(label="Python Backend", target_role="Backend Engineer", resume_text=BASE_RESUME, is_default=False)
    r_sales = SimpleNamespace(label="Sales", target_role="Account Executive", resume_text="Sales CRM cold calling quota", is_default=True)

    res = asyncio.run(
        select_best_resume_for_apply(
            saved_resumes=[r_sales, r_py],
            base_resume_text="",
            resume_mode="auto_select",
            job_title="Python FastAPI Engineer",
            job_description="Python FastAPI PostgreSQL Docker",
        )
    )
    assert "Python Backend" in res["label"]
