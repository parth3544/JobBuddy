"""Tests for internal saved-resume ranking and fixed vs auto_select modes."""
from dataclasses import dataclass

from app.services.resume_ranker import rank_resumes_for_job


@dataclass
class FakeSavedResume:
    id: str
    label: str
    target_role: str | None
    resume_text: str
    is_default: bool = False


PYTHON_RESUME = FakeSavedResume(
    id="r-py",
    label="Python Developer",
    target_role="Python Backend Engineer",
    resume_text=(
        "SUMMARY\nSenior Python Developer with 5 years of experience.\n"
        "SKILLS\nPython, FastAPI, Django, PostgreSQL, Redis, Docker, Celery, pytest.\n"
        "EXPERIENCE\nBackend Engineer 2021-2025: Built FastAPI microservices and PostgreSQL pipelines."
    ),
    is_default=True,
)

FRONTEND_RESUME = FakeSavedResume(
    id="r-fe",
    label="Frontend Developer",
    target_role="React TypeScript Engineer",
    resume_text=(
        "SUMMARY\nFrontend Engineer with 5 years of experience.\n"
        "SKILLS\nReact, TypeScript, Next.js, Tailwind CSS, GraphQL, Vitest.\n"
        "EXPERIENCE\nUI Engineer 2021-2025: Built Next.js dashboards and design systems."
    ),
    is_default=False,
)


def test_auto_select_picks_python_resume_for_python_jd():
    res = rank_resumes_for_job(
        [PYTHON_RESUME, FRONTEND_RESUME],
        job_title="Senior Python Developer",
        job_description="Looking for a Python Developer experienced with FastAPI, PostgreSQL, Celery, and Docker.",
        mode="auto_select",
    )
    assert res.mode == "auto_select"
    assert res.selected is PYTHON_RESUME
    assert res.ranked[0].resume is PYTHON_RESUME
    assert res.ranked[0].score > res.ranked[1].score


def test_auto_select_picks_frontend_resume_for_react_jd():
    res = rank_resumes_for_job(
        [PYTHON_RESUME, FRONTEND_RESUME],
        job_title="Frontend Engineer (React)",
        job_description="Build web apps with React, TypeScript, Next.js, Tailwind CSS, and GraphQL.",
        mode="auto_select",
    )
    assert res.mode == "auto_select"
    assert res.selected is FRONTEND_RESUME
    assert res.ranked[0].resume is FRONTEND_RESUME
    assert res.ranked[0].score > res.ranked[1].score


def test_fixed_mode_always_uses_default_resume():
    res = rank_resumes_for_job(
        [PYTHON_RESUME, FRONTEND_RESUME],
        job_title="Frontend Engineer (React)",
        job_description="Build web apps with React, TypeScript, Next.js, Tailwind CSS, and GraphQL.",
        mode="fixed",
    )
    assert res.mode == "fixed"
    assert res.selected is PYTHON_RESUME
