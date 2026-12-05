"""Tests for pagination across career websites, ATS boards, and platform scrapers."""
import unittest
from unittest.mock import MagicMock, patch

from app.worker.ats_board_scrapers import try_fetch_ats_board_jobs
from app.worker.career_search import (
    SearchPlan,
    apply_page_param,
    find_next_page_url,
    search_career_page,
)


class TestCareerPagePagination(unittest.TestCase):
    def test_find_next_page_url_detects_rel_next_and_page_links(self):
        html_rel = '<html><body><a rel="next" href="/careers/jobs?page=2">Next</a></body></html>'
        self.assertEqual(
            find_next_page_url(html_rel, "https://acme.com/careers/jobs", target_page=2),
            "https://acme.com/careers/jobs?page=2",
        )

        html_num = '<html><body><div class="pagination"><a href="/jobs?p=3">3</a></div></body></html>'
        self.assertEqual(
            find_next_page_url(html_num, "https://acme.com/jobs?p=2", target_page=3),
            "https://acme.com/jobs?p=3",
        )

    def test_apply_page_param_updates_or_appends_page(self):
        self.assertEqual(
            apply_page_param("https://acme.com/jobs?q=python", 2),
            "https://acme.com/jobs?q=python&page=2",
        )
        self.assertEqual(
            apply_page_param("https://acme.com/jobs?q=python&page=2", 3),
            "https://acme.com/jobs?q=python&page=3",
        )
        self.assertEqual(
            apply_page_param("https://acme.com/jobs?q=python", 1),
            "https://acme.com/jobs?q=python",
        )

    def test_search_career_page_follows_pagination_from_start_page(self):
        fetched_urls: list[str] = []

        def fake_fetch(url: str):
            fetched_urls.append(url)
            if "page=3" in url:
                return True, "<html><body><a href='/job/3'>Role 3</a></body></html>"
            if "page=2" in url:
                return True, (
                    "<html><body>"
                    "<a href='/job/2'>Role 2</a>"
                    "<a rel='next' href='https://acme.com/careers?q=python&page=3'>Next</a>"
                    "</body></html>"
                )
            return True, "<html><body><a href='/job/1'>Role 1</a></body></html>"

        def fake_extractor(html: str, url: str):
            if "Role 3" in html:
                return [{"title": "Role 3", "url": "https://acme.com/job/3"}]
            if "Role 2" in html:
                return [{"title": "Role 2", "url": "https://acme.com/job/2"}]
            return [{"title": "Role 1", "url": "https://acme.com/job/1"}]

        plan = SearchPlan("form", template="https://acme.com/careers?q={q}", source_url="https://acme.com/careers")
        with patch("app.worker.career_search.resolve_plan", return_value=plan):
            _, jobs = search_career_page(
                "https://acme.com/careers",
                ["python"],
                html_extractor=fake_extractor,
                fetch=fake_fetch,
                start_page=2,
                max_pages=2,
            )

        urls = [j["url"] for j in jobs]
        self.assertEqual(urls, ["https://acme.com/job/2", "https://acme.com/job/3"])
        self.assertIn("https://acme.com/careers?q=python&page=2", fetched_urls)
        self.assertIn("https://acme.com/careers?q=python&page=3", fetched_urls)


class TestATSBoardPagination(unittest.TestCase):
    def test_workday_uses_start_page_offset(self):
        captured_offsets = []

        def fake_post(url, json=None, headers=None, timeout=None):
            captured_offsets.append(json["offset"])
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.json.return_value = {"jobPostings": []}
            return resp

        with patch("app.worker.ats_board_scrapers.httpx.post", side_effect=fake_post):
            try_fetch_ats_board_jobs(
                "https://acme.wd5.myworkdayjobs.com/careers",
                ["python"],
                start_page=2,
            )

        self.assertEqual(captured_offsets, [40])

    def test_smartrecruiters_uses_start_page_offset(self):
        captured_params = []

        def fake_get(url, params=None, timeout=None, follow_redirects=None):
            captured_params.append(dict(params or {}))
            resp = MagicMock()
            resp.raise_for_status = MagicMock()
            resp.json.return_value = {"content": []}
            return resp

        with patch("app.worker.ats_board_scrapers.httpx.get", side_effect=fake_get):
            try_fetch_ats_board_jobs(
                "https://jobs.smartrecruiters.com/Acme",
                ["python"],
                start_page=2,
            )

        self.assertEqual(captured_params[0]["offset"], 100)


class TestPlatformScraperPagination(unittest.TestCase):
    def test_linkedin_starts_at_requested_page_offset(self):
        from app.worker import linkedin_scraper

        seen_starts = []

        def fake_fetch_page(client, query, location, exp_codes, remote_only, start, headers, **kwargs):
            seen_starts.append(start)
            return ""

        with patch("app.worker.linkedin_scraper._fetch_page", side_effect=fake_fetch_page):
            linkedin_scraper.search_jobs(
                ["python"],
                location="Remote",
                max_results=50,
                start_page=3,
                _delay=False,
            )

        # Page 3 = offset 50 (0-based page index 2 * 25)
        self.assertGreaterEqual(len(seen_starts), 1)
        self.assertEqual(seen_starts[0], 50)

    def test_acciojobs_passes_start_page_param(self):
        from app.worker import acciojobs_scraper

        captured_params = []

        def fake_get(url, params=None, headers=None, timeout=None, follow_redirects=None):
            captured_params.append(dict(params or {}))
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"ONGOING": [], "PRE_QUALIFIED": []}
            return resp

        with patch("app.worker.acciojobs_scraper.httpx.get", side_effect=fake_get):
            acciojobs_scraper.search_jobs(
                ["python"],
                session_token="tok",
                start_page=3,
                _delay=False,
            )

        self.assertEqual(captured_params[0]["page"], "3")


if __name__ == "__main__":
    unittest.main()
