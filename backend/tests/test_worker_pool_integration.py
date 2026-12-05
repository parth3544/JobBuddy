"""Tests for internal job pool + pagination cursor integration in Celery worker tasks."""
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


class TestWorkerPoolIntegration(unittest.TestCase):
    def test_search_platform_task_skips_external_scrape_when_pool_fresh(self):
        import app.worker.tasks as tasks

        user_id = str(uuid.uuid4())
        cfg = SimpleNamespace(
            user_id=user_id,
            keywords=["python", "backend"],
            location="Remote",
            remote_only=True,
            search_days=7,
        )

        db = MagicMock()
        db.execute.return_value.scalar_one_or_none.return_value = cfg
        db.__enter__ = MagicMock(return_value=db)
        db.__exit__ = MagicMock(return_value=False)

        with (
            patch.object(tasks, "_sync_session", return_value=db),
            patch.object(tasks, "decrement_search_active"),
            patch.object(tasks, "enrich_queued_job_task") as enrich_mock,
            patch.object(tasks, "_scrape_platform") as scrape_mock,
            patch("app.services.job_pool.match_pool_jobs_for_user", return_value=(["job-p1"], 2)),
            patch("app.services.job_pool.acquire_scrape_plan", return_value=(False, 2)),
        ):
            res = tasks.search_platform_task(user_id, "linkedin")

        scrape_mock.assert_not_called()
        enrich_mock.delay.assert_called_once_with("job-p1", user_id)
        self.assertEqual(res["platform"], "linkedin")
        self.assertTrue(res["pool_hit"])
        self.assertEqual(res["staged"], 3)

    def test_search_platform_task_scrapes_at_cursor_page_and_updates_pool(self):
        import app.worker.tasks as tasks

        user_id = str(uuid.uuid4())
        cfg = SimpleNamespace(
            user_id=user_id,
            keywords=["python"],
            location="Remote",
            remote_only=True,
            search_days=7,
        )

        db = MagicMock()
        db.execute.return_value.scalar_one_or_none.return_value = cfg
        db.__enter__ = MagicMock(return_value=db)
        db.__exit__ = MagicMock(return_value=False)

        scraped_listings = [
            SimpleNamespace(url="https://linkedin.com/jobs/view/99", title="Python Dev", company="Acme", location="Remote")
        ]

        with (
            patch.object(tasks, "_sync_session", return_value=db),
            patch.object(tasks, "decrement_search_active"),
            patch.object(tasks, "enrich_queued_job_task") as enrich_mock,
            patch.object(tasks, "_scrape_platform", return_value=scraped_listings) as scrape_mock,
            patch.object(tasks, "_queue_listings", return_value=["job-s1"]),
            patch("app.services.job_pool.match_pool_jobs_for_user", return_value=([], 0)),
            patch("app.services.job_pool.acquire_scrape_plan", return_value=(True, 2)),
            patch("app.services.job_pool.upsert_pooled_jobs", return_value=(1, [])) as upsert_mock,
            patch("app.services.job_pool.advance_search_cursor") as advance_mock,
        ):
            res = tasks.search_platform_task(user_id, "linkedin")

        scrape_mock.assert_called_once_with("linkedin", cfg, db, start_page=2)
        upsert_mock.assert_called_once_with(db, scraped_listings, "linkedin")
        advance_mock.assert_called_once()
        enrich_mock.delay.assert_called_once_with("job-s1", user_id)
        self.assertFalse(res["pool_hit"])
        self.assertEqual(res["page"], 2)


if __name__ == "__main__":
    unittest.main()
