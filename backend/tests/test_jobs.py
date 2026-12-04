"""
Unit tests for job search infrastructure.

Tests cover:
  - LinkedIn scraper HTML parsing (no network calls)
  - Rate limiter / error handling in search_jobs
  - Shared dedup helpers (queue_utils)

Run:
    docker compose exec api python -m pytest tests/test_jobs.py -v
"""
import pytest
from unittest.mock import patch, MagicMock
from app.worker.linkedin_scraper import _parse_cards, search_jobs, RateLimitError
from app.worker.queue_utils import SeenState, canonical_url, job_fingerprint


# ─── HTML parser unit tests ───────────────────────────────────────────────────

SAMPLE_HTML = """
<ul class="jobs-search__results-list">
  <li>
    <div class="base-card">
      <a href="https://www.linkedin.com/jobs/view/1234567890?refId=abc" class="base-card__full-link"></a>
      <h3 class="base-search-card__title">  Senior Python Developer  </h3>
      <h4 class="base-search-card__subtitle">Acme Corp</h4>
      <span class="job-search-card__location">San Francisco, CA</span>
    </div>
  </li>
  <li>
    <div class="base-card">
      <a href="https://www.linkedin.com/jobs/view/9876543210?refId=xyz" class="base-card__full-link"></a>
      <h3 class="base-search-card__title">Backend Engineer</h3>
      <h4 class="base-search-card__subtitle">TechStartup Inc</h4>
      <span class="job-search-card__location">Remote</span>
    </div>
  </li>
  <li>
    <!-- Card with no href — should be skipped -->
    <div class="base-card">
      <h3 class="base-search-card__title">Bad Card</h3>
    </div>
  </li>
</ul>
"""

EMPTY_HTML = "<html><body><p>No jobs found.</p></body></html>"


class TestParseCards:
    def test_parses_two_valid_cards(self):
        jobs = _parse_cards(SAMPLE_HTML)
        assert len(jobs) == 2

    def test_extracts_title(self):
        jobs = _parse_cards(SAMPLE_HTML)
        assert jobs[0]["title"] == "Senior Python Developer"

    def test_extracts_company(self):
        jobs = _parse_cards(SAMPLE_HTML)
        assert jobs[0]["company"] == "Acme Corp"

    def test_extracts_location(self):
        jobs = _parse_cards(SAMPLE_HTML)
        assert jobs[0]["location"] == "San Francisco, CA"

    def test_strips_query_params_from_url(self):
        jobs = _parse_cards(SAMPLE_HTML)
        assert "?refId" not in jobs[0]["url"]
        assert jobs[0]["url"] == "https://www.linkedin.com/jobs/view/1234567890"

    def test_skips_card_without_href(self):
        titles = [j["title"] for j in _parse_cards(SAMPLE_HTML)]
        assert "Bad Card" not in titles

    def test_skips_non_linkedin_urls(self):
        html = """
        <li>
          <div class="base-card">
            <a href="https://example.com/jobs/bad-url" class="base-card__full-link"></a>
            <h3 class="base-search-card__title">Fake Job</h3>
          </div>
        </li>"""
        assert _parse_cards(html) == []

    def test_empty_html_returns_no_jobs(self):
        assert _parse_cards(EMPTY_HTML) == []


# ─── search_jobs behaviour (network mocked) ───────────────────────────────────

def _mock_client_returning(response):
    """Patch httpx.Client so every .get() returns the given response."""
    patcher = patch("app.worker.linkedin_scraper.httpx.Client")
    mock_client = patcher.start()
    mock_client.return_value.__enter__.return_value.get.return_value = response
    return patcher


class TestSearchJobs:
    def test_returns_job_listings_on_200(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = SAMPLE_HTML

        patcher = _mock_client_returning(mock_response)
        try:
            results = search_jobs(["python developer"], location="San Francisco", _delay=False)
        finally:
            patcher.stop()

        titles = {r.title for r in results}
        assert titles == {"Senior Python Developer", "Backend Engineer"}
        assert all("linkedin.com/jobs/view" in r.url for r in results)

    def test_raises_rate_limit_error_on_429(self):
        mock_response = MagicMock()
        mock_response.status_code = 429

        patcher = _mock_client_returning(mock_response)
        try:
            with pytest.raises(RateLimitError):
                search_jobs(["python"], _delay=False)
        finally:
            patcher.stop()

    def test_returns_empty_list_on_non_200(self):
        mock_response = MagicMock()
        mock_response.status_code = 503

        patcher = _mock_client_returning(mock_response)
        try:
            results = search_jobs(["python"], _delay=False)
        finally:
            patcher.stop()

        assert results == []

    def test_returns_empty_list_on_network_error(self):
        import httpx
        with patch("app.worker.linkedin_scraper.httpx.Client") as mock_client:
            mock_client.return_value.__enter__.return_value.get.side_effect = (
                httpx.TimeoutException("timeout")
            )
            results = search_jobs(["python"], _delay=False)

        assert results == []

    def test_respects_max_results(self):
        cards = ""
        for i in range(5):
            cards += f"""
            <li>
              <div class="base-card">
                <a href="https://www.linkedin.com/jobs/view/{i}" class="base-card__full-link"></a>
                <h3 class="base-search-card__title">Job {i}</h3>
                <h4 class="base-search-card__subtitle">Company {i}</h4>
              </div>
            </li>"""
        html = f'<ul class="jobs-search__results-list">{cards}</ul>'

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = html

        patcher = _mock_client_returning(mock_response)
        try:
            results = search_jobs(["python"], max_results=3, _delay=False)
        finally:
            patcher.stop()

        assert len(results) <= 3

    def test_empty_keywords_returns_empty(self):
        assert search_jobs([], _delay=False) == []


# ─── Shared dedup helpers ─────────────────────────────────────────────────────

class TestCanonicalUrl:
    def test_strips_tracking_params(self):
        url = "https://example.com/jobs/123?utm_source=li&refId=abc&dept=eng"
        assert canonical_url(url) == "https://example.com/jobs/123?dept=eng"

    def test_strips_trailing_slash_and_lowercases_host(self):
        assert canonical_url("https://Example.COM/jobs/123/") == "https://example.com/jobs/123"

    def test_invalid_url_returned_unchanged(self):
        assert canonical_url("not a url") == canonical_url("not a url")


class TestJobFingerprint:
    def test_same_job_different_punctuation_matches(self):
        a = job_fingerprint("Sr. Python Developer", "Acme Corp", "Delhi")
        b = job_fingerprint("sr python developer", "ACME CORP", "delhi")
        assert a == b

    def test_different_company_differs(self):
        a = job_fingerprint("Python Developer", "Acme", "Delhi")
        b = job_fingerprint("Python Developer", "Globex", "Delhi")
        assert a != b


class TestGenericBypassDomainGate:
    def test_specialized_roles_need_matching_keywords(self):
        from app.worker.job_filters import expand_keywords, title_matches_keywords
        swe_kw = expand_keywords(["software engineer", "backend engineer"])
        # Core SWE titles always pass the generic bypass
        assert title_matches_keywords("Software Engineer", swe_kw)
        assert title_matches_keywords("Backend Engineer", swe_kw)
        # Specialized domains the user never asked for must NOT pass
        assert not title_matches_keywords("QA Engineer", swe_kw)
        assert not title_matches_keywords("DevOps Engineer", swe_kw)
        assert not title_matches_keywords("Security Engineer", swe_kw)
        assert not title_matches_keywords("AI Scientist", swe_kw)
        # …but they pass when the user's keywords cover the domain
        qa_kw = expand_keywords(["qa engineer"])
        assert title_matches_keywords("QA Engineer", qa_kw)
        ai_kw = expand_keywords(["ai engineer"])
        assert title_matches_keywords("Machine Learning Engineer", ai_kw)


class TestLevelFiltering:
    def test_engineering_lead_titles_detected(self):
        from app.worker.job_filters import detect_level
        assert detect_level(
            "Member of Technical Staff, AI Reliability & Monitoring Engineering Lead"
        ) == "lead"
        assert detect_level("AI Agent Development Lead") == "lead"
        # "lead generation" is sales vocabulary, not a seniority level
        assert detect_level("Lead Generation Executive") != "lead"

    def test_mts_numeric_levels(self):
        from app.worker.job_filters import detect_level
        assert detect_level("Member of Technical Staff 3 (Python Automation)") == "senior"
        assert detect_level("Member of Technical Staff 1") == "junior"
        # Bare MTS carries no seniority signal — must not be "principal"
        assert detect_level("Member of Technical Staff") == "other"

    def test_wide_experience_range_falls_back_to_title(self):
        """'4-10 years' is inconclusive, but 'MTS 3' in the title must still reject."""
        from app.worker.job_filters import _check_experience_level

        class Cfg:
            experience_levels = ["entry", "junior"]

        ok, reason = _check_experience_level(
            "4-10 years", Cfg(), job_title="Member of Technical Staff 3 (Python Automation)"
        )
        assert not ok
        assert "senior" in reason

    def test_config_level_names_are_mapped(self):
        """Config name 'entry' must accept detected levels intern AND junior."""
        from app.worker.job_filters import _check_experience_level

        class Cfg:
            experience_levels = ["entry"]

        ok, _ = _check_experience_level("0 years exp", Cfg(), job_title="Software Engineer")
        assert ok
        ok, _ = _check_experience_level("1-2 years", Cfg(), job_title="Software Engineer")
        assert ok
        ok, _ = _check_experience_level("5-8 years", Cfg(), job_title="Software Engineer")
        assert not ok


class TestSeenState:
    def test_url_seen_via_canonical_form(self):
        # Stored URL has tracking params; incoming clean URL must still dedup
        state = SeenState.from_rows(
            queued_urls=["https://example.com/jobs/1?utm_source=linkedin"],
            applied_urls=[],
            fp_rows=[],
        )
        assert state.is_url_seen("https://example.com/jobs/1")
        assert state.is_url_seen("https://example.com/jobs/1?gclid=zzz")

    def test_fingerprint_dedup_across_platforms(self):
        state = SeenState.from_rows(
            queued_urls=[], applied_urls=[], fp_rows=[],
            fp_hashes=[job_fingerprint("Backend Engineer", "Acme", "Delhi")],
        )
        assert state.is_fingerprint_seen("Backend Engineer", "Acme", "Delhi")
        assert not state.is_fingerprint_seen("Backend Engineer", "Globex", "Delhi")

    def test_title_fuzzy_dedup(self):
        state = SeenState.from_rows(
            queued_urls=[], applied_urls=[],
            fp_rows=[("Senior Backend Engineer", "Acme Corp")],
        )
        assert state.is_title_dup("Senior Backend Engineer", "Acme Corp")        # exact
        assert state.is_title_dup("Senior Backend Engineer ", "Acme Corp.")      # fuzzy
        assert not state.is_title_dup("Junior Frontend Designer", "Other Co")

    def test_add_updates_all_layers(self):
        state = SeenState()
        state.add("https://example.com/jobs/9?ref=x", "ML Engineer", "Acme", "Remote")
        assert state.is_url_seen("https://example.com/jobs/9")
        assert state.is_fingerprint_seen("ML Engineer", "Acme", "Remote")
        assert state.is_title_dup("ML Engineer", "Acme")
