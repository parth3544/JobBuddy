"""
Tests for app/rag/resume_parser.py — structured extraction from plain resume text.
"""
import pytest
from app.rag.resume_parser import parse_resume, ParsedResume


SAMPLE_RESUME = """
Parth Bajaj
parth@example.com | +1 (555) 123-4567 | San Francisco, CA
linkedin.com/in/parthbajaj | github.com/parthbajaj

SUMMARY
Experienced software engineer with 5+ years building scalable web applications.

SKILLS
Python, FastAPI, React, TypeScript, PostgreSQL, Docker, AWS

EXPERIENCE
Senior Software Engineer | Acme Corp | 2021 – 2024
  - Built microservices with Python and FastAPI
  - Led a team of 4 engineers

Software Engineer | StartupX | 2019 – 2021
  - Built React/TypeScript frontend
"""


def test_extract_email():
    r = parse_resume(SAMPLE_RESUME)
    assert r.email == "parth@example.com"


def test_extract_phone():
    r = parse_resume(SAMPLE_RESUME)
    assert r.phone is not None
    digits = "".join(c for c in r.phone if c.isdigit())
    assert len(digits) >= 10


def test_extract_name():
    r = parse_resume(SAMPLE_RESUME)
    assert r.name == "Parth Bajaj"


def test_extract_location():
    r = parse_resume(SAMPLE_RESUME)
    assert r.location is not None
    assert "San Francisco" in r.location


def test_extract_linkedin():
    r = parse_resume(SAMPLE_RESUME)
    assert r.linkedin_url == "https://linkedin.com/in/parthbajaj"


def test_extract_github():
    r = parse_resume(SAMPLE_RESUME)
    assert r.github_url == "https://github.com/parthbajaj"


def test_extract_skills():
    r = parse_resume(SAMPLE_RESUME)
    assert len(r.skills) > 0
    skill_names = [s.lower() for s in r.skills]
    assert any("python" in s for s in skill_names)
    assert any("react" in s for s in skill_names)


def test_extract_summary():
    r = parse_resume(SAMPLE_RESUME)
    assert r.summary is not None
    assert "software engineer" in r.summary.lower()


def test_years_of_experience():
    r = parse_resume(SAMPLE_RESUME)
    # 2019–2024 = 5 years in the text
    assert r.years_of_experience is not None
    assert r.years_of_experience >= 3


def test_empty_resume_returns_nones():
    r = parse_resume("")
    assert r.name is None
    assert r.email is None
    assert r.skills == []


def test_no_skills_section():
    r = parse_resume("John Doe\njohn@example.com\nI have experience in many things.")
    assert r.skills == []


def test_phone_not_year():
    # A 4-digit year should not be extracted as a phone
    r = parse_resume("Jane Smith\njane@example.com\nWorked at Acme 2020–2023.")
    # Should not pick up "20202023" as a phone
    if r.phone:
        digits = "".join(c for c in r.phone if c.isdigit())
        assert len(digits) >= 10, "Picked up a year as a phone number"


def test_github_no_path_segment():
    # github.com/repos/... should not be extracted as a username
    text = "See https://github.com/issues/123 for details."
    r = parse_resume(text)
    # "issues" is in the exclusion list, so this should be None
    assert r.github_url is None or "issues" not in r.github_url


def test_skill_sub_labels_are_not_part_of_skills():
    """Regression: 'Languages: Java' became a job search keyword."""
    from app.rag.resume_parser import parse_resume

    text = "Jane Doe\njane@example.com\n\nSKILLS\nLanguages: Java, Python\nFrameworks/Libraries: React, Django\n\nEXPERIENCE\nDev at X"
    skills = parse_resume(text).skills
    assert "Java" in skills and "React" in skills
    assert not any(":" in s for s in skills)
