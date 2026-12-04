"""
Unit tests for the Wellfound scraper (no network calls).

Run:
    docker compose exec api python -m pytest tests/test_wellfound_scraper.py -v
"""
import json
from unittest.mock import patch, MagicMock

import pytest

from app.worker.wellfound_scraper import (
    _build_urls,
    _extract_apollo_jobs,
    _extract_html,
    search_jobs,
)


APOLLO_NEXT_DATA = {
    "props": {
        "pageProps": {
            "apolloState": {
                "data": {
                    "JobListing:1": {
                        "__typename": "JobListing",
                        "id": "1",
                        "slug": "backend-engineer",
                        "title": "Backend Engineer",
                        "compensation": "$120k – $150k",
                        "locationNames": ["Delhi"],
                        "remote": False,
                        "startup": {"__ref": "Startup:9"},
                    },
                    "Startup:9": {
                        "__typename": "Startup",
                        "id": "9",
                        "name": "Acme Startup",
                        "slug": "acme-startup",
                    },
                }
            }
        }
    }
}

APOLLO_HTML = (
    '<html><script id="__NEXT_DATA__" type="application/json">'
    + json.dumps(APOLLO_NEXT_DATA)
    + "</script></html>"
)

BS4_CARD_HTML = """
<html><body>
  <div class="ml-4 flex-1">
    <div class="mb-1"><a href="/jobs/123456-backend-engineer">Backend Engineer</a></div>
    <div class="text-sm">
      <span>Acme Startup •</span>
      <span class="text-gray-700">Remote • Delhi • $120k – $150k</span>
    </div>
  </div>
</body></html>
"""


class TestBuildUrls:
    def test_jobs_query_url_is_first(self):
        urls = _build_urls(["software engineer"], "Delhi")
        assert urls[0].startswith("https://wellfound.com/jobs?")

    def test_uses_wellfound_location_slug(self):
        urls = _build_urls(["software engineer"], "Delhi")
        assert "https://wellfound.com/role/l/software-engineer/delhi-in" in urls
        assert "https://wellfound.com/role/l/software-engineer/delhi" not in urls


class TestApolloExtraction:
    def test_resolves_startup_ref(self):
        jobs = _extract_apollo_jobs(APOLLO_NEXT_DATA)
        assert len(jobs) == 1
        assert jobs[0]["title"] == "Backend Engineer"
        assert jobs[0]["company"] == "Acme Startup"
        assert jobs[0]["salary"] == "$120k – $150k"
        assert jobs[0]["url"] == "https://wellfound.com/acme-startup/jobs/backend-engineer"

    def test_extract_html_prefers_apollo_cache(self):
        jobs = _extract_html(APOLLO_HTML)
        assert jobs[0]["company"] == "Acme Startup"

    def test_extract_html_falls_back_to_bs4(self):
        jobs = _extract_html(BS4_CARD_HTML)
        assert len(jobs) == 1
        assert jobs[0]["company"] == "Acme Startup"


def _mock_response(url: str, *, status: int = 200, html: str = APOLLO_HTML) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status
    resp.text = html
    return resp


def _httpx_side_effect(html: str = APOLLO_HTML):
    """Return 403 for /role/l/ pages, 200 with job HTML for /jobs? pages."""
    def _get(url, **kwargs):
        if "/role/l/" in url:
            return _mock_response(url, status=403, html="<html>blocked</html>")
        return _mock_response(url, html=html)
    return _get


class TestSearchJobs:
    def test_continues_after_role_page_403(self):
        with patch(
            "app.worker.wellfound_scraper.httpx.get",
            side_effect=_httpx_side_effect(),
        ) as mock_get:
            results = search_jobs(
                ["software engineer"],
                location="Delhi",
                max_results=5,
                _delay=False,
            )

        assert len(results) == 1
        assert results[0].company == "Acme Startup"
        assert mock_get.call_count >= 1
        assert "/jobs?" in mock_get.call_args_list[0].args[0]

    def test_does_not_crash_when_results_found(self):
        with patch(
            "app.worker.wellfound_scraper.httpx.get",
            side_effect=_httpx_side_effect(),
        ):
            results = search_jobs(["backend"], max_results=5, _delay=False)

        assert len(results) == 1
