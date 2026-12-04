"""Tests for GET /settings/models and PUT /settings/llm security & model switching."""
import json
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.routes.settings import router as settings_router
from app.database import get_db
from app.models.profile import LLMSettings


def _build_test_app(user_id: uuid.UUID, db_session):
    app = FastAPI()
    app.include_router(settings_router, prefix="/settings")
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=user_id, email="u@example.com")

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    return app


def _make_scalar_result(value):
    res = MagicMock()
    res.scalar_one_or_none.return_value = value
    return res


class TestSettingsModelsAndSecurity(unittest.TestCase):
    def test_get_models_uses_server_gemini_key_fallback_without_exposing_key(self):
        user_id = uuid.uuid4()
        db = MagicMock()
        db.execute = AsyncMock(return_value=_make_scalar_result(None))

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "models": [
                {
                    "name": "models/gemini-2.5-flash",
                    "displayName": "Gemini 2.5 Flash",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-2.5-pro",
                    "displayName": "Gemini 2.5 Pro",
                    "supportedGenerationMethods": ["generateContent"],
                },
            ]
        }

        mock_client = MagicMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.get = AsyncMock(return_value=mock_resp)

        app = _build_test_app(user_id, db)
        client = TestClient(app)

        with (
            patch("app.api.routes.settings.settings") as mock_settings,
            patch("httpx.AsyncClient", return_value=mock_client),
        ):
            mock_settings.gemini_api_key = "AIza-server-secret-key"
            resp = client.get("/settings/models?provider=gemini")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["provider"], "gemini")
        self.assertEqual(body["source"], "live")
        ids = [m["id"] for m in body["models"]]
        self.assertIn("gemini-2.5-flash", ids)
        self.assertIn("gemini-2.5-pro", ids)
        self.assertNotIn("AIza-server-secret-key", json.dumps(body))

    def test_get_models_falls_back_to_curated_when_no_keys(self):
        user_id = uuid.uuid4()
        db = MagicMock()
        db.execute = AsyncMock(return_value=_make_scalar_result(None))

        app = _build_test_app(user_id, db)
        client = TestClient(app)

        with patch("app.api.routes.settings.settings") as mock_settings:
            mock_settings.gemini_api_key = ""
            resp = client.get("/settings/models?provider=gemini")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["source"], "curated")
        self.assertTrue(len(body["models"]) >= 3)

    def test_put_llm_updates_model_only_without_requiring_or_returning_raw_key(self):
        user_id = uuid.uuid4()
        existing = LLMSettings(
            id=uuid.uuid4(),
            user_id=user_id,
            provider="gemini",
            model_name="gemini-2.5-flash",
            encrypted_api_key="enc-existing-key",
            encrypted_api_keys=["enc-existing-key"],
        )
        db = MagicMock()
        db.execute = AsyncMock(return_value=_make_scalar_result(existing))
        db.commit = AsyncMock()

        app = _build_test_app(user_id, db)
        client = TestClient(app)

        with patch("app.agent.llm_client.get_api_keys", return_value=["AIza-existing-1234"]):
            resp = client.put(
                "/settings/llm",
                json={"provider": "gemini", "model_name": "gemini-2.5-pro"},
            )

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(existing.model_name, "gemini-2.5-pro")
        self.assertEqual(body["model_name"], "gemini-2.5-pro")
        self.assertEqual(body["api_key_hint"], "AIza...1234")
        self.assertNotIn("AIza-existing-1234", json.dumps(body))
        self.assertNotIn("enc-existing-key", json.dumps(body))


if __name__ == "__main__":
    unittest.main()
