"""Tests for the /jobs/queue/page helpers (server-side filter and sort for the dashboard)."""
from datetime import datetime
from types import SimpleNamespace

import pytest

jobs_mod = pytest.importorskip("app.api.routes.jobs")


def _job(**kw):
    base = dict(job_level=None, experience_years=None, job_title="", job_type=None,
                posted_at=None, queued_at=datetime(2026, 12, 1))
    base.update(kw)
    return SimpleNamespace(**base)


def test_primary_city():
    assert jobs_mod._primary_city("Noida, Uttar Pradesh") == "Noida"
    assert jobs_mod._primary_city("Remote - India") == "Remote"
    assert jobs_mod._primary_city(None) == ""


def test_salary_num_parses_lpa_and_skips_hidden():
    assert jobs_mod._salary_num("₹18-26 LPA") == 18_000
    assert jobs_mod._salary_num("$120,000") == 120_000
    assert jobs_mod._salary_num("Not disclosed") == -1
    assert jobs_mod._salary_num(None) == -1


def test_job_type_from_title_when_unset():
    assert jobs_mod._job_type(_job(job_title="Backend Intern")) == "internship"
    assert jobs_mod._job_type(_job(job_title="Contract Developer")) == "contract"
    assert jobs_mod._job_type(_job(job_title="SDE", job_type="part-time")) == "part-time"
    assert jobs_mod._job_type(_job(job_title="Software Engineer")) == "full-time"


def test_job_level_title_stated_level_first_then_stored_then_years():
    # A level the title states wins: this exact case was shown as "Junior".
    assert jobs_mod._job_level(_job(experience_years="1-2 years", job_title="Senior Engineer")) == "senior"
    assert jobs_mod._job_level(_job(job_level="junior", job_title="Senior Engineer")) == "senior"
    # No stated level: stored value, then years, then title words.
    assert jobs_mod._job_level(_job(job_level="mid", job_title="Software Engineer")) == "mid"
    assert jobs_mod._job_level(_job(experience_years="1-2 years", job_title="Software Engineer")) == "junior"
    assert jobs_mod._job_level(_job(job_title="Senior Backend Engineer")) == "senior"


def test_freshness_prefers_posted_at():
    posted = datetime(2026, 11, 20)
    assert jobs_mod._freshness(_job(posted_at=posted)) == posted
    assert jobs_mod._freshness(_job()) == datetime(2026, 12, 1)
