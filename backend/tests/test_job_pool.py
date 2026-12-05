"""Tests for the shared internal job pool (PooledJob + SearchCursor) and pagination cursor service."""
import unittest
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.job_search import JobSearchConfig, PooledJob, QueuedJob, SearchCursor
from app.models.user import User
from app.services.job_pool import (
    acquire_scrape_plan,
    advance_search_cursor,
    compute_search_signature,
    match_pool_jobs_for_user,
    sync_enrichment_to_pool,
    upsert_pooled_jobs,
)


def _make_sqlite_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    return Session()


class TestJobPoolService(unittest.TestCase):
    def test_compute_search_signature_is_order_and_case_invariant(self):
        sig1 = compute_search_signature(
            "linkedin",
            ["Python Developer", "Backend Engineer"],
            location="San Francisco, CA",
            remote_only=False,
            search_days=7,
        )
        sig2 = compute_search_signature(
            "LinkedIn",
            ["backend engineer", "  python developer "],
            location="san francisco, ca",
            remote_only=False,
            search_days=7,
        )
        sig3 = compute_search_signature(
            "linkedin",
            ["Python Developer", "Backend Engineer"],
            location="New York, NY",
            remote_only=False,
            search_days=7,
        )
        self.assertEqual(sig1, sig2)
        self.assertNotEqual(sig1, sig3)
        self.assertEqual(len(sig1), 64)

    def test_upsert_pooled_jobs_dedupes_globally_and_preserves_enrichment(self):
        db = _make_sqlite_session()
        listings = [
            SimpleNamespace(
                url="https://example.com/jobs/101?utm_source=linkedin&trk=abc",
                title="Senior Python Engineer",
                company="Acme Corp",
                location="Remote",
                salary="$150k",
                description="Short snippet",
            ),
            # Same job with different tracking params in same batch -> deduped
            SimpleNamespace(
                url="https://example.com/jobs/101?refId=xyz",
                title="Senior Python Engineer",
                company="Acme Corp",
                location="Remote",
                salary="$150k",
                description="Short snippet",
            ),
        ]

        new_count, pooled = upsert_pooled_jobs(db, listings, source="linkedin")
        db.commit()

        self.assertEqual(new_count, 1)
        self.assertEqual(len(pooled), 1)
        self.assertEqual(pooled[0].canonical_url, "https://example.com/jobs/101")
        self.assertFalse(pooled[0].is_enriched)

        # Enrich it once
        sync_enrichment_to_pool(
            db,
            "https://example.com/jobs/101?utm_source=foo",
            {
                "skills": ["Python", "FastAPI"],
                "experience": "4-6 years",
                "job_type": "full-time",
                "description": "Full detailed job description here.",
                "salary": "$155k",
                "location": "Remote",
            },
            is_closed=False,
        )
        db.commit()

        # Re-scraping the same job later reports 0 new jobs and preserves enrichment
        new_count_2, pooled_2 = upsert_pooled_jobs(db, [listings[0]], source="linkedin")
        db.commit()
        self.assertEqual(new_count_2, 0)
        self.assertTrue(pooled_2[0].is_enriched)
        self.assertEqual(pooled_2[0].description, "Full detailed job description here.")
        self.assertEqual(pooled_2[0].skills, ["Python", "FastAPI"])

    def test_match_pool_jobs_serves_multiple_users_only_unseen_unique_jobs(self):
        db = _make_sqlite_session()
        u1 = User(id=uuid.uuid4(), email="u1@example.com", hashed_password="x")
        u2 = User(id=uuid.uuid4(), email="u2@example.com", hashed_password="x")
        db.add_all([u1, u2])
        cfg1 = JobSearchConfig(user_id=u1.id, keywords=["python", "backend"], location="Remote", remote_only=True)
        cfg2 = JobSearchConfig(user_id=u2.id, keywords=["python", "backend"], location="Remote", remote_only=True)
        db.add_all([cfg1, cfg2])
        db.commit()

        # Pool has 2 jobs: one pre-enriched, one unenriched
        j1 = PooledJob(
            canonical_url="https://boards.greenhouse.io/acme/jobs/1",
            job_url="https://boards.greenhouse.io/acme/jobs/1",
            job_fingerprint="fp1",
            job_title="Backend Python Engineer",
            company_name="Acme",
            location="Remote",
            source="linkedin",
            is_enriched=True,
            description="Full description",
            skills=["Python"],
            job_type="full-time",
        )
        j2 = PooledJob(
            canonical_url="https://boards.greenhouse.io/beta/jobs/2",
            job_url="https://boards.greenhouse.io/beta/jobs/2",
            job_fingerprint="fp2",
            job_title="Python Developer",
            company_name="Beta",
            location="Remote",
            source="linkedin",
            is_enriched=False,
        )
        db.add_all([j1, j2])
        db.commit()

        # User 1 gets both: j1 straight to "queued", j2 to "pending_enrichment"
        pending_u1, ready_u1 = match_pool_jobs_for_user(db, str(u1.id), "linkedin", cfg1)
        db.commit()
        self.assertEqual(ready_u1, 1)
        self.assertEqual(len(pending_u1), 1)

        # Calling again for User 1 yields 0 duplicates
        pending_u1_again, ready_u1_again = match_pool_jobs_for_user(db, str(u1.id), "linkedin", cfg1)
        self.assertEqual(ready_u1_again, 0)
        self.assertEqual(len(pending_u1_again), 0)

        # User 2 with the same config gets both from pool without any scraping!
        pending_u2, ready_u2 = match_pool_jobs_for_user(db, str(u2.id), "linkedin", cfg2)
        db.commit()
        self.assertEqual(ready_u2, 1)
        self.assertEqual(len(pending_u2), 1)

        u2_jobs = db.query(QueuedJob).filter(QueuedJob.user_id == u2.id).all()
        self.assertEqual(len(u2_jobs), 2)
        by_url = {j.job_url: j for j in u2_jobs}
        self.assertEqual(by_url[j1.job_url].status, "queued")
        self.assertEqual(by_url[j1.job_url].enrich_status, "done")
        self.assertEqual(by_url[j2.job_url].status, "pending_enrichment")

    def test_search_cursor_skips_fresh_scrape_and_advances_pagination(self):
        db = _make_sqlite_session()
        sig = compute_search_signature("linkedin", ["python"], "Remote", True, 7)

        # First run: should scrape page 1
        should_scrape, page = acquire_scrape_plan(db, sig, "linkedin", freshness_hours=3)
        self.assertTrue(should_scrape)
        self.assertEqual(page, 1)

        advance_search_cursor(db, sig, "linkedin", scraped_count=25, new_pool_count=20, max_pages=4)
        db.commit()

        # Immediately after (another user with same config): fresh in pool -> skip scrape!
        should_scrape_2, page_2 = acquire_scrape_plan(db, sig, "linkedin", freshness_hours=3)
        self.assertFalse(should_scrape_2)
        self.assertEqual(page_2, 2)

        # Once freshness window expires: scrape advances to page 2 (not repeating page 1!)
        cursor = db.query(SearchCursor).filter(SearchCursor.signature == sig).one()
        cursor.last_scraped_at = datetime.utcnow() - timedelta(hours=4)
        db.commit()

        should_scrape_3, page_3 = acquire_scrape_plan(db, sig, "linkedin", freshness_hours=3)
        self.assertTrue(should_scrape_3)
        self.assertEqual(page_3, 2)

        # If a deeper page returns 0 results, cursor wraps back to page 1
        advance_search_cursor(db, sig, "linkedin", scraped_count=0, new_pool_count=0, max_pages=4)
        db.commit()
        cursor.last_scraped_at = datetime.utcnow() - timedelta(hours=4)
        db.commit()

        should_scrape_4, page_4 = acquire_scrape_plan(db, sig, "linkedin", freshness_hours=3)
        self.assertTrue(should_scrape_4)
        self.assertEqual(page_4, 1)


if __name__ == "__main__":
    unittest.main()
