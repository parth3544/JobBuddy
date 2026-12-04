"""
Gemini key / model handling:
- provider errors are classified for the UI (invalid key / model not on plan / quota),
- a 429 with "limit: 0" means "model not on your plan", not a temporary quota,
- retired model ids are mapped to a working default,
- POST /settings/llm/test finds a free-tier model and switches to it.
No real key and no network: HTTP is mocked.
"""
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agent import llm_client
from app.agent.llm_client import (
    classify_llm_error,
    effective_model,
    is_model_unavailable_error,
    is_quota_error,
)
from app.api.deps import get_current_user
from app.api.routes import settings as settings_routes
from app.database import get_db

LIMIT_ZERO_429 = (
    "429 RESOURCE_EXHAUSTED: You exceeded your current quota. Quota exceeded for metric: "
    "generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 0, model: gemini-2.5-pro"
)
NORMAL_429 = "429 RESOURCE_EXHAUSTED: Quota exceeded, limit: 10. Please retry in 37.5s."
NOT_FOUND_404 = "404 NOT_FOUND: models/gemini-1.5-flash is not found for API version v1beta"
BAD_KEY_400 = "400 INVALID_ARGUMENT: API key not valid. Please pass a valid API key. [reason: API_KEY_INVALID]"


# ─── classification ───────────────────────────────────────────────────────────

def test_limit_zero_429_is_model_unavailable_not_quota():
    assert is_model_unavailable_error(LIMIT_ZERO_429)
    assert not is_quota_error(Exception(LIMIT_ZERO_429))
    assert classify_llm_error(LIMIT_ZERO_429)["kind"] == "model_unavailable"


def test_normal_429_is_quota_with_retry_seconds():
    assert is_quota_error(Exception(NORMAL_429))
    c = classify_llm_error(NORMAL_429)
    assert c["kind"] == "quota"
    assert c["retry_after_seconds"] == 37


def test_404_model_and_bad_key():
    assert classify_llm_error(NOT_FOUND_404)["kind"] == "model_unavailable"
    c = classify_llm_error(BAD_KEY_400)
    assert c["kind"] == "invalid_key"
    assert "not valid" in c["message"]


def test_retired_gemini_model_maps_to_default():
    assert effective_model("gemini", "gemini-1.5-flash") == "gemini-2.5-flash"
    assert effective_model("gemini", "models/gemini-2.0-flash") == "gemini-2.0-flash"
    assert effective_model("gemini", None) == "gemini-2.5-flash"
    assert effective_model("openai", "gpt-4o-mini") == "gpt-4o-mini"


def test_rotation_does_not_burn_keys_on_model_not_on_plan():
    import asyncio

    llm_client._quota_blocked.clear()

    async def fn(key):
        raise Exception(LIMIT_ZERO_429)

    with pytest.raises(Exception, match="limit: 0"):
        asyncio.run(llm_client.run_with_key_rotation(["k1", "k2"], fn))
    assert llm_client._quota_blocked == {}  # no key was put in cooldown


# ─── model list ───────────────────────────────────────────────────────────────

def test_gemini_text_models_filters_and_orders_free_tier_first():
    items = [
        {"name": f"models/{m}", "displayName": m, "supportedGenerationMethods": methods}
        for m, methods in [
            ("gemini-2.5-pro", ["generateContent"]),
            ("gemini-2.5-flash-preview-tts", ["generateContent"]),
            ("gemini-embedding-001", ["embedContent"]),
            ("gemini-2.0-flash", ["generateContent"]),
            ("gemini-2.5-flash", ["generateContent"]),
            ("gemini-1.5-flash", ["generateContent"]),
            ("gemini-2.5-flash-lite", ["generateContent"]),
        ]
    ]
    ids = [m["id"] for m in settings_routes.gemini_text_models(items)]
    assert ids == ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash", "gemini-2.5-pro"]


# ─── POST /settings/llm/test ──────────────────────────────────────────────────

def _app(llm_row):
    app = FastAPI()
    app.include_router(settings_routes.router, prefix="/settings")
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid.uuid4(), email="u@example.com")
    db = MagicMock()
    res = MagicMock()
    res.scalar_one_or_none.return_value = llm_row
    db.execute = AsyncMock(return_value=res)
    db.commit = AsyncMock()

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    return app, db


def _resp(status, payload):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = payload
    r.text = str(payload)
    return r


class _FakeGemini:
    """Pretend Gemini API: gemini-2.5-pro is not on the plan, the flash models work."""

    def __init__(self):
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def post(self, url, params=None, json=None):
        model = url.split("/models/")[1].split(":")[0]
        self.calls.append(model)
        if model == "gemini-2.5-pro":
            return _resp(429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": LIMIT_ZERO_429}})
        return _resp(200, {"candidates": []})

    async def get(self, url, params=None):
        return _resp(200, {"models": [
            {"name": "models/gemini-2.5-pro", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
        ]})


def _row(model):
    return SimpleNamespace(provider="gemini", model_name=model, encrypted_api_key="enc", encrypted_api_keys=["enc"])


def test_llm_test_switches_to_working_free_tier_model():
    row = _row("gemini-2.5-pro")
    app, db = _app(row)
    fake = _FakeGemini()
    with patch("app.agent.llm_client.get_api_keys", return_value=["AIzaFAKEKEY000000000000000000000"]), \
         patch("httpx.AsyncClient", return_value=fake):
        body = TestClient(app).post("/settings/llm/test", json={}).json()
    assert body["status"] == "model_unavailable"
    assert body["switched_to"] == "gemini-2.5-flash"
    assert row.model_name == "gemini-2.5-flash"
    db.commit.assert_awaited()
    assert "AIzaFAKEKEY" not in str(body)  # never echo the key


def test_llm_test_ok_and_quota_messages():
    app, _ = _app(_row("gemini-2.5-flash"))
    with patch("app.agent.llm_client.get_api_keys", return_value=["k-ok-000000000"]), \
         patch("httpx.AsyncClient", return_value=_FakeGemini()):
        body = TestClient(app).post("/settings/llm/test").json()
    assert body["status"] == "ok"

    class _Quota(_FakeGemini):
        async def post(self, url, params=None, json=None):
            return _resp(429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": NORMAL_429}})

    with patch("app.agent.llm_client.get_api_keys", return_value=["k-quota-0000000"]), \
         patch("httpx.AsyncClient", return_value=_Quota()):
        body = TestClient(app).post("/settings/llm/test").json()
    assert body["status"] == "quota"
    assert body["retry_after_seconds"] == 37


def test_get_llm_reports_retired_model_warning():
    app, _ = _app(_row("gemini-1.5-pro"))
    with patch("app.agent.llm_client.get_api_keys", return_value=["k-000000000000"]):
        body = TestClient(app).get("/settings/llm").json()
    assert body["model_name"] == "gemini-2.5-flash"
    assert "no longer available" in body["model_warning"]
