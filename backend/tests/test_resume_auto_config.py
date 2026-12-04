"""Tests for POST /profile/resume auto-configuring JobSearchConfig."""
import json
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.routes.profile import router as profile_router
from app.database import get_db
from app.models.job_search import JobSearchConfig
from app.models.profile import LLMSettings, UserProfile
from app.services.search_config_generator import GeneratedSearchConfig


def _build_test_app(user_id: uuid.UUID, db_session):
    app = FastAPI()
    app.include_router(profile_router, prefix="/profile")
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=user_id, email="u@example.com")

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    return app


def _make_scalar_result(value):
    res = MagicMock()
    res.scalar_one_or_none.return_value = value
    return res


class TestResumeAutoConfig(unittest.TestCase):
    def test_upload_resume_creates_search_config_and_returns_summary(self):
        user_id = uuid.uuid4()
        profile = UserProfile(id=uuid.uuid4(), user_id=user_id, full_name="Jane Doe")
        llm_settings = LLMSettings(
            id=uuid.uuid4(),
            user_id=user_id,
            provider="gemini",
            model_name="gemini-2.5-flash",
            encrypted_api_key="fernet-encrypted-secret",
        )

        added_objects = []
        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _make_scalar_result(profile),      # _get_profile_or_404
                _make_scalar_result(llm_settings), # _get_llm_settings
                _make_scalar_result(None),         # existing JobSearchConfig -> None
            ]
        )
        db.add = MagicMock(side_effect=lambda obj: added_objects.append(obj))
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        generated = GeneratedSearchConfig(
            keywords=["Backend Engineer", "Python", "FastAPI"],
            location="San Francisco, CA",
            experience_levels=["senior"],
            job_types=["full-time"],
            source="gemini",
            model_used="gemini-2.5-flash",
        )

        app = _build_test_app(user_id, db)
        client = TestClient(app)

        with (
            patch("app.api.routes.profile.extract_text_from_pdf", return_value="Jane Doe\nSenior Backend Engineer\n" + "x" * 60),
            patch("app.api.routes.profile.decrypt", return_value="AIza-secret-never-return"),
            patch("app.api.routes.profile._embed_resume_bg"),
            patch("app.api.routes.profile.generate_search_config_from_resume", AsyncMock(return_value=generated)),
        ):
            resp = client.post(
                "/profile/resume",
                files={"file": ("resume.pdf", b"%PDF-1.4 dummy", "application/pdf")},
            )

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn("search_config", body)
        self.assertEqual(body["search_config"]["keywords"], ["Backend Engineer", "Python", "FastAPI"])
        self.assertEqual(body["search_config"]["location"], "San Francisco, CA")
        self.assertEqual(body["search_config"]["experience_levels"], ["senior"])
        self.assertEqual(body["search_config"]["job_types"], ["full-time"])
        self.assertEqual(body["search_config"]["source"], "gemini")
        self.assertEqual(body["search_config"]["model_used"], "gemini-2.5-flash")

        created_cfgs = [o for o in added_objects if isinstance(o, JobSearchConfig)]
        self.assertEqual(len(created_cfgs), 1)
        cfg = created_cfgs[0]
        self.assertEqual(cfg.keywords, ["Backend Engineer", "Python", "FastAPI"])
        self.assertFalse(cfg.enabled)
        self.assertFalse(cfg.auto_pilot_enabled)

        raw_json = json.dumps(body)
        self.assertNotIn("AIza-secret-never-return", raw_json)
        self.assertNotIn("fernet-encrypted-secret", raw_json)

    def test_upload_resume_updates_existing_config_without_overwriting_safety_fields(self):
        user_id = uuid.uuid4()
        profile = UserProfile(id=uuid.uuid4(), user_id=user_id, full_name="Jane Doe")
        existing_cfg = JobSearchConfig(
            id=uuid.uuid4(),
            user_id=user_id,
            keywords=["Old Keyword"],
            location="New York, NY",
            experience_levels=["mid"],
            job_types=["contract"],
            enabled=True,
            auto_pilot_enabled=True,
            max_daily_applies=15,
            platforms=["linkedin", "wellfound"],
            company_blacklist=["BadCo"],
        )

        db = MagicMock()
        db.execute = AsyncMock(
            side_effect=[
                _make_scalar_result(profile),      # _get_profile_or_404
                _make_scalar_result(None),         # _get_llm_settings
                _make_scalar_result(existing_cfg), # existing JobSearchConfig
            ]
        )
        db.add = MagicMock()
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        generated = GeneratedSearchConfig(
            keywords=["Staff Python Engineer", "Distributed Systems"],
            location="Remote",
            experience_levels=["senior", "lead"],
            job_types=["full-time"],
            source="fallback",
            model_used=None,
        )

        app = _build_test_app(user_id, db)
        client = TestClient(app)

        with (
            patch("app.api.routes.profile.extract_text_from_pdf", return_value="Jane Doe\nStaff Engineer\n" + "x" * 60),
            patch("app.api.routes.profile.generate_search_config_from_resume", AsyncMock(return_value=generated)),
        ):
            resp = client.post(
                "/profile/resume",
                files={"file": ("resume.pdf", b"%PDF-1.4 dummy", "application/pdf")},
            )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(existing_cfg.keywords, ["Staff Python Engineer", "Distributed Systems"])
        self.assertEqual(existing_cfg.location, "Remote")
        self.assertEqual(existing_cfg.experience_levels, ["senior", "lead"])
        self.assertEqual(existing_cfg.job_types, ["full-time"])
        self.assertTrue(existing_cfg.enabled)
        self.assertTrue(existing_cfg.auto_pilot_enabled)
        self.assertEqual(existing_cfg.max_daily_applies, 15)
        self.assertEqual(existing_cfg.platforms, ["linkedin", "wellfound"])
        self.assertEqual(existing_cfg.company_blacklist, ["BadCo"])


if __name__ == "__main__":
    unittest.main()
