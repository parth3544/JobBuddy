"""Tests for the smart-autopilot guardrails (app/services/autopilot_policy.py)
and the shared match-rating parser (app/services/job_match.py)."""
from types import SimpleNamespace

import pytest

from app.services.autopilot_policy import (
    AutopilotSettings,
    company_hold_reason,
    match_hold_reason,
    normalize_company,
    scheduler_hold_reason,
    site_hold_reason,
    split_unsafe_answers,
)
from app.services.job_match import MatchScoringError, parse_match_response

DEFAULTS = AutopilotSettings()


def _job(url="https://boards.greenhouse.io/acme/jobs/1", company="Acme", score=None, source="career_page"):
    return SimpleNamespace(job_url=url, company_name=company, match_score=score, source=source)


# ─── settings ─────────────────────────────────────────────────────────────────

def test_defaults_match_the_agreed_policy():
    assert DEFAULTS.min_match_score == 4          # "7/10" on the 1–5 scale
    assert DEFAULTS.allow_ai_answers is False
    assert DEFAULTS.company_cooldown_days == 30


def test_from_config_reads_columns_and_falls_back():
    cfg = SimpleNamespace(autopilot_min_match_score=5, autopilot_allow_ai_answers=True,
                          autopilot_company_cooldown_days=0)
    s = AutopilotSettings.from_config(cfg)
    assert (s.min_match_score, s.allow_ai_answers, s.company_cooldown_days) == (5, True, 0)
    assert AutopilotSettings.from_config(None) == DEFAULTS
    assert AutopilotSettings.from_config(SimpleNamespace()) == DEFAULTS


# ─── rule 1: site ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("url", [
    "https://boards.greenhouse.io/acme/jobs/1",
    "https://jobs.lever.co/acme/123",
    "https://boards.greenhouse.io/embed/job_app?for=acme&token=1",
    "https://docs.google.com/forms/d/e/xyz/viewform",
])
def test_public_forms_are_safe(url):
    assert site_hold_reason(url, "career_page") is None


@pytest.mark.parametrize("url,source", [
    ("https://www.linkedin.com/jobs/view/123", "linkedin"),
    ("https://www.naukri.com/job-listings-x", "naukri"),
    ("https://internshala.com/internship/detail/x", "internshala"),
    ("https://jobs.ashbyhq.com/acme/abc/application", "career_page"),
    ("https://jobs.smartrecruiters.com/Acme/123", "career_page"),
])
def test_login_sites_are_held(url, source):
    reason = site_hold_reason(url, source)
    assert reason and "login" in reason


# ─── rule 2: match ────────────────────────────────────────────────────────────

def test_match_gate():
    assert match_hold_reason(None, DEFAULTS) is None          # unknown → the task rates it
    assert match_hold_reason(4, DEFAULTS) is None
    assert match_hold_reason(5, DEFAULTS) is None
    reason = match_hold_reason(3, DEFAULTS)
    assert reason and "3/5" in reason and "4/5" in reason


# ─── rule 3: company ──────────────────────────────────────────────────────────

def test_normalize_company_strips_suffixes():
    assert normalize_company("Acme Technologies Pvt. Ltd.") == "acme"
    assert normalize_company("ACME, Inc.") == "acme"
    assert normalize_company(None) == ""


def test_company_cooldown_and_blacklist():
    recent = {"acme"}
    assert "last 30 days" in company_hold_reason("Acme Inc", recent, [], DEFAULTS)
    assert company_hold_reason("Globex", recent, [], DEFAULTS) is None
    assert "blacklist" in company_hold_reason("Globex LLC", set(), ["globex"], DEFAULTS)
    off = AutopilotSettings(company_cooldown_days=0)
    assert company_hold_reason("Acme", recent, [], off) is None


def test_scheduler_hold_reason_combines_rules():
    assert scheduler_hold_reason(_job(score=5), DEFAULTS, set()) is None
    assert "login" in scheduler_hold_reason(
        _job(url="https://www.linkedin.com/jobs/view/1", source="linkedin"), DEFAULTS, set())
    assert "applied to" in scheduler_hold_reason(_job(score=5), DEFAULTS, {"acme"})
    assert "below" in scheduler_hold_reason(_job(score=2), DEFAULTS, set())


# ─── rule 4: answers ──────────────────────────────────────────────────────────

def _a(label, value, source, conf=1.0):
    return {"label": label, "value": value, "source": source, "confidence": conf}


def test_profile_and_approved_qa_are_sent():
    answers = [_a("Email", "a@b.c", "profile"), _a("Notice period", "30 days", "qa_exact"),
               _a("Relocate?", "Yes", "qa_fuzzy", 0.7)]
    send, ask = split_unsafe_answers(answers, {"Email": True, "Notice period": True, "Relocate?": True}, DEFAULTS)
    assert send == answers and ask == []


def test_ai_answer_on_required_field_asks_the_user():
    ai = _a("Why do you want to work here?", "Because…", "llm", 0.95)
    send, ask = split_unsafe_answers([ai], {"Why do you want to work here?": True}, DEFAULTS)
    assert send == [] and ask == [ai]


def test_ai_answer_on_optional_field_is_left_blank():
    ai = _a("Cover letter", "Dear…", "llm", 0.95)
    send, ask = split_unsafe_answers([ai], {"Cover letter": False}, DEFAULTS)
    assert send == [] and ask == []


def test_allow_ai_answers_needs_high_confidence():
    allow = AutopilotSettings(allow_ai_answers=True)
    sure, unsure = _a("Q1", "x", "llm", 0.92), _a("Q2", "y", "llm", 0.8)
    send, ask = split_unsafe_answers([sure, unsure], {"Q1": True, "Q2": True}, allow)
    assert send == [sure] and ask == [unsure]


def test_empty_answers_pass_through_to_the_low_confidence_rule():
    empty = _a("Salary", "", "no_llm", 0.0)
    send, ask = split_unsafe_answers([empty], {"Salary": True}, DEFAULTS)
    assert send == [empty] and ask == []


def test_answer_objects_work_like_dicts():
    obj = SimpleNamespace(label="Q", value="v", source="llm", confidence=0.99)
    send, ask = split_unsafe_answers([obj], {"Q": True}, DEFAULTS)
    assert ask == [obj]


# ─── match rating parse ───────────────────────────────────────────────────────

def test_parse_match_response_clamps_and_fills_verdict():
    r = parse_match_response('Sure! {"score": 9, "verdict": "great", "reason": "fits", "missing": ["Go"]}')
    assert (r.score, r.verdict, r.reason, r.missing) == (5, "apply", "fits", ["Go"])
    r = parse_match_response('{"score": 2}')
    assert (r.score, r.verdict) == (2, "skip")


@pytest.mark.parametrize("content", ["no json here", "{not json}", '{"score": "high"}'])
def test_parse_match_response_errors(content):
    with pytest.raises(MatchScoringError):
        parse_match_response(content)
