"""
Regression test suite for job eligibility & false-positive prevention.

Seeded with real misclassified jobs (such as Vercel's Security Software Engineer,
Detection & Response) so eligibility regressions are caught deterministically.
"""
from app.services.eligibility_engine import evaluate_job_eligibility


def test_vercel_security_detection_response_is_rejected_for_india_junior_swe():
    vercel_jd = """
    About Vercel:
    Vercel is the agentic infrastructure company.
    Responsibilities:
    Build security telemetry pipelines, SIEM integrations, and cloud security detection rules.
    Required Qualifications:
    - 4+ years of production experience in detection engineering, security infrastructure, or incident response.
    - Experience with SIEM, AWS security, and threat hunting.
    Location:
    This role is open to candidates in the United States, Canada, and United Kingdom.
    """
    res = evaluate_job_eligibility(
        title="Security Software Engineer, Detection & Response",
        location="Remote - United States",
        description=vercel_jd,
        cfg_location="Gurugram",
        cfg_experience_levels=["entry", "junior"],
        cfg_keywords=["Software Developer"],
    )
    assert res.eligibility == "REJECT"
    assert res.india_eligible is False
    assert res.minimum_experience_years == 4
    assert res.audit_checks["location_eligibility"] == "Fail"
    assert res.audit_checks["experience_requirement"] == "Fail"
    assert res.audit_checks["specialization_fit"] == "Fail"
    assert len(res.rejection_reasons) >= 2


def test_india_junior_software_developer_passes_eligibility():
    jd = """
    About the role:
    We are hiring a Software Developer to build Python and FastAPI backend services.
    0-2 years of experience. Fresh graduates welcome!
    Location: Gurugram, India (Hybrid).
    """
    res = evaluate_job_eligibility(
        title="Software Developer",
        location="Gurugram, Haryana, India",
        description=jd,
        cfg_location="Gurugram",
        cfg_experience_levels=["entry", "junior"],
        cfg_keywords=["Software Developer"],
    )
    assert res.eligibility == "ELIGIBLE"
    assert res.india_eligible is True
    assert res.rejection_reasons == []
    assert res.audit_checks["final_decision"] == "Accept"


def test_preferred_experience_does_not_hard_reject_entry_candidate():
    jd = """
    Software Engineer (Entry Level)
    Build web APIs in Python and React.
    3+ years of experience preferred, not mandatory.
    Location: Remote, India.
    """
    res = evaluate_job_eligibility(
        title="Software Engineer",
        location="Remote, India",
        description=jd,
        cfg_location="Gurugram",
        cfg_experience_levels=["entry", "junior"],
        cfg_keywords=["Software Developer"],
    )
    assert res.eligibility == "ELIGIBLE"


def test_senior_title_beats_junior_years_range():
    """Regression: 'Senior Software Engineer … 2-6 years' passed a junior/mid
    search and was labelled Junior, because years were checked before the title."""
    from types import SimpleNamespace
    from app.worker.job_filters import _check_experience_level, resolve_level

    title = "Senior Software Engineer( Senior FDE) - Customer Engineering"
    assert resolve_level(title, "2-6 years") == "senior"
    ok, reason = _check_experience_level("2-6 years", SimpleNamespace(experience_levels=["junior", "mid"]), title)
    assert not ok and "senior" in reason
    assert _check_experience_level("2-6 years", SimpleNamespace(experience_levels=["senior"]), title)[0]
    # No stated level in the title: the years still decide.
    assert resolve_level("Software Engineer", "2-6 years") == "junior"


def test_multiple_configured_locations_match_any_target():
    from app.worker.location_matcher import location_matches_config, split_config_locations

    assert split_config_locations("San Francisco, CA; Bengaluru; Gurugram") == [
        "San Francisco, CA",
        "Bengaluru",
        "Gurugram",
    ]
    assert location_matches_config("Bengaluru, Karnataka", "Gurugram; Bengaluru", allow_network=False)[0]
    assert location_matches_config("Gurugram, India", "Gurugram; Bengaluru", allow_network=False)[0]
    assert not location_matches_config("Austin, Texas", "Gurugram; Bengaluru", allow_network=False)[0]


def test_semantic_question_dedup_location_and_relocation():
    from app.services.qa_dedup import canonical_intent, questions_equivalent

    assert canonical_intent("Where do you live?") == "location"
    assert canonical_intent("Country of residence") == "location"
    assert questions_equivalent("Where do you live?", "Country of residence")
    assert questions_equivalent("Are you willing to relocate?", "Can you relocate?")
    assert not questions_equivalent("Country of residence", "Expected CTC")
