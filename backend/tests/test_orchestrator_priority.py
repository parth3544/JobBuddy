"""
Tests for the LLM-last answer priority tiers in orchestrator.py.
These tests call the private tier functions directly — no LLM or DB needed.
"""
import pytest
from dataclasses import dataclass
from app.agent.orchestrator import _try_profile, _try_qa, _keyword_overlap


# ─── Fixtures ─────────────────────────────────────────────────────────────────

@dataclass
class FakeProfile:
    full_name: str | None = "Parth Bajaj"
    phone: str | None = "+1 555 0100"
    location: str | None = "San Francisco, CA"
    linkedin_url: str | None = "https://linkedin.com/in/parth"
    github_url: str | None = "https://github.com/parth"


@dataclass
class FakeQA:
    question: str
    answer: str
    category: str | None = None


# ─── Tier 1: profile lookup ────────────────────────────────────────────────────

class TestTryProfile:
    def setup_method(self):
        self.profile = FakeProfile()

    def test_full_name_match(self):
        a = _try_profile("Full Name", self.profile, "parth@test.com")
        assert a is not None
        assert a.value == "Parth Bajaj"
        assert a.confidence == 1.0
        assert a.source == "profile"

    def test_first_name_split(self):
        a = _try_profile("First Name", self.profile, None)
        assert a is not None
        assert a.value == "Parth"

    def test_last_name_split(self):
        a = _try_profile("Last Name", self.profile, None)
        assert a is not None
        assert a.value == "Bajaj"

    def test_phone_match(self):
        a = _try_profile("Phone Number", self.profile, None)
        assert a is not None
        assert a.value == "+1 555 0100"

    def test_email_from_user(self):
        a = _try_profile("Email Address", self.profile, "parth@test.com")
        assert a is not None
        assert a.value == "parth@test.com"

    def test_linkedin_match(self):
        a = _try_profile("LinkedIn Profile URL", self.profile, None)
        assert a is not None
        assert "linkedin.com" in a.value

    def test_github_match(self):
        a = _try_profile("GitHub Profile", self.profile, None)
        assert a is not None
        assert "github.com" in a.value

    def test_unrecognized_field_returns_none(self):
        a = _try_profile("Years of Python Experience", self.profile, None)
        assert a is None

    def test_empty_profile_field_skipped(self):
        profile = FakeProfile(phone=None)
        a = _try_profile("Mobile Number", profile, None)
        assert a is None

    def test_location_match(self):
        a = _try_profile("Current Location", self.profile, None)
        assert a is not None
        assert a.value == "San Francisco, CA"


# ─── Tier 2–3: QA matching ────────────────────────────────────────────────────

class TestTryQA:
    def test_exact_match(self):
        qa = [FakeQA("What is your notice period?", "30 days")]
        a = _try_qa("What is your notice period?", qa)
        assert a is not None
        assert a.value == "30 days"
        assert a.confidence >= 0.9
        assert a.source == "qa_exact"

    def test_exact_match_case_insensitive(self):
        qa = [FakeQA("notice period", "2 weeks")]
        a = _try_qa("Notice Period", qa)
        assert a is not None
        assert a.source == "qa_exact"

    def test_fuzzy_match_high_overlap(self):
        qa = [FakeQA("How many years of Python experience do you have?", "4 years")]
        a = _try_qa("Years of Python experience", qa)
        assert a is not None
        assert a.source == "qa_fuzzy"
        assert a.confidence >= 0.6

    def test_no_match_returns_none(self):
        qa = [FakeQA("Do you have a dog?", "Yes")]
        a = _try_qa("Years of Python experience", qa)
        assert a is None

    def test_empty_qa_list(self):
        a = _try_qa("Notice period", [])
        assert a is None

    def test_question_mark_stripped(self):
        qa = [FakeQA("Are you willing to relocate?", "Yes")]
        a = _try_qa("Are you willing to relocate", qa)
        assert a is not None
        assert a.value == "Yes"


# ─── Keyword overlap helper ────────────────────────────────────────────────────

class TestKeywordOverlap:
    def test_identical(self):
        assert _keyword_overlap("python experience years", "python experience years") == 1.0

    def test_no_overlap(self):
        score = _keyword_overlap("notice period availability", "python django flask")
        assert score == 0.0

    def test_partial_overlap(self):
        score = _keyword_overlap("years of python experience", "python programming years")
        assert 0.3 < score < 1.0

    def test_stopwords_removed(self):
        # "what is your" is all stopwords — after removal the real word should match
        score = _keyword_overlap("what is your notice period", "notice period availability")
        assert score > 0.3

    def test_empty_strings(self):
        assert _keyword_overlap("", "something") == 0.0
