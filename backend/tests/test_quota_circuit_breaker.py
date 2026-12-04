"""
Tests for the LLM quota circuit breaker in orchestrator.py.

Verifies that once a 429 is received:
  - The quota key is blocked for the retry window
  - Subsequent fields in the same request are skipped without calling the LLM
  - After the cooldown window, the quota is available again

Run:
    docker compose exec api python -m pytest tests/test_quota_circuit_breaker.py -v
"""
import time
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import app.agent.orchestrator as orch
from app.agent.orchestrator import (
    _is_quota_available,
    _block_quota,
    _extract_retry_seconds,
    _quota_key,
)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def clear_quota_state():
    orch._quota_blocked.clear()


# ─── _extract_retry_seconds ───────────────────────────────────────────────────

class TestExtractRetrySeconds:
    def test_gemini_proto_format(self):
        err = "RESOURCE_EXHAUSTED: retry_delay { seconds: 46 }"
        assert _extract_retry_seconds(err) == 46

    def test_please_retry_in_format(self):
        err = "Please retry in 30.5s. Rate limit exceeded."
        assert _extract_retry_seconds(err) == 30

    def test_retry_after_format(self):
        err = "429 Too Many Requests. Retry after 60 seconds."
        assert _extract_retry_seconds(err) == 60

    def test_bare_seconds_fallback(self):
        err = "Please wait 120 seconds before retrying."
        assert _extract_retry_seconds(err) == 120

    def test_no_seconds_defaults_to_60(self):
        err = "Quota exceeded. Please try again later."
        assert _extract_retry_seconds(err) == 60


# ─── _block_quota / _is_quota_available ──────────────────────────────────────

class TestQuotaCircuitBreaker:
    def setup_method(self):
        clear_quota_state()

    def test_initially_available(self):
        assert _is_quota_available("test-api-key-12345") is True

    def test_blocked_after_block_call(self):
        _block_quota("test-api-key-12345", retry_seconds=60)
        assert _is_quota_available("test-api-key-12345") is False

    def test_available_after_cooldown_expires(self):
        # Manually set a timestamp in the past to simulate an expired block
        key = _quota_key("test-api-key-12345")
        orch._quota_blocked[key] = time.time() - 1  # already expired
        assert _is_quota_available("test-api-key-12345") is True

    def test_different_keys_are_independent(self):
        _block_quota("key-aaaa-1111", retry_seconds=60)
        assert _is_quota_available("key-bbbb-2222") is True

    def test_same_key_prefix_different_keys_are_independent(self):
        # Two different full keys sharing an 8-char prefix (e.g. "sk-proj-") must not block each other
        _block_quota("sk-proj-user-a-1111", retry_seconds=60)
        assert _is_quota_available("sk-proj-user-a-1111") is False
        assert _is_quota_available("sk-proj-user-b-2222") is True

    def test_minimum_cooldown_of_10s(self):
        _block_quota("my-key-xyz", retry_seconds=0)
        blocked_until = orch._quota_blocked.get(_quota_key("my-key-xyz"), 0)
        assert blocked_until >= time.time() + 9  # at least 10s minimum


# ─── answer_form_fields: quota skip behavior ──────────────────────────────────

class TestAnswerFormFieldsQuotaSkip:
    """
    Verifies that when a 429 fires on field 1, fields 2+ are skipped
    without calling the LLM, and all return a quota-related reasoning string.
    """

    def setup_method(self):
        clear_quota_state()

    @pytest.mark.asyncio
    async def test_quota_hit_skips_remaining_fields(self):
        """After a 429 on the first field, subsequent fields skip the LLM."""
        from dataclasses import dataclass

        @dataclass
        class FakeProfile:
            full_name: str | None = None
            phone: str | None = None
            location: str | None = None
            linkedin_url: str | None = None
            github_url: str | None = None

        @dataclass
        class FakeLLMSettings:
            encrypted_api_key: bytes = b"fake"
            provider: str = "gemini"
            model_name: str = "gemini-pro"

        fields = [
            {"label": "Notice period",        "field_type": "text",     "options": [], "required": False},
            {"label": "Expected salary",       "field_type": "text",     "options": [], "required": False},
            {"label": "Years of experience",   "field_type": "dropdown", "options": ["0-1","1-3","3-5"], "required": False},
        ]

        llm_call_count = 0

        async def fake_llm_invoke(messages):
            nonlocal llm_call_count
            llm_call_count += 1
            if llm_call_count == 1:
                raise Exception("429: RESOURCE_EXHAUSTED retry_delay { seconds: 30 }")
            return MagicMock(content='{"value": "5 years", "confidence": 0.9, "reasoning": "found"}', tool_calls=None)

        mock_llm_with_tools = MagicMock()
        mock_llm_with_tools.ainvoke = fake_llm_invoke

        with (
            patch("app.services.crypto.decrypt", return_value="fake-api-key-12345"),
            patch("app.agent.orchestrator.create_user_tools", return_value=[]),
            patch("app.agent.orchestrator.get_llm", return_value=MagicMock(bind_tools=lambda _: mock_llm_with_tools)),
        ):
            answers, _ = await orch.answer_form_fields(
                user_id="user-1",
                fields=fields,
                profile=FakeProfile(),
                qa_pairs=[],
                llm_settings=FakeLLMSettings(),
                user_email="test@test.com",
            )

        # LLM called exactly once — the first call raised 429, rest were skipped
        assert llm_call_count == 1
        assert len(answers) == 3

        # All answers after the first should have quota-related reasoning
        for ans in answers:
            assert ans.confidence == 0.0
            reason_lower = (ans.reasoning or "").lower()
            assert any(t in reason_lower for t in ("429", "quota", "skipped")), \
                f"Expected quota reasoning in: {ans.reasoning!r}"

    @pytest.mark.asyncio
    async def test_circuit_breaker_blocks_entire_request(self):
        """If quota was blocked BEFORE this request, all fields are skipped immediately."""
        from dataclasses import dataclass

        @dataclass
        class FakeProfile:
            full_name: str | None = None
            phone: str | None = None
            location: str | None = None
            linkedin_url: str | None = None
            github_url: str | None = None

        @dataclass
        class FakeLLMSettings:
            encrypted_api_key: bytes = b"fake"
            provider: str = "gemini"
            model_name: str = "gemini-pro"

        # Pre-block the quota before any request
        _block_quota("fake-api-key-12345", retry_seconds=300)

        llm_call_count = 0

        async def fake_llm_invoke(messages):
            nonlocal llm_call_count
            llm_call_count += 1
            return MagicMock(content='{"value":"x","confidence":0.9,"reasoning":"ok"}', tool_calls=None)

        mock_llm = MagicMock(bind_tools=lambda _: MagicMock(ainvoke=fake_llm_invoke))

        with (
            patch("app.services.crypto.decrypt", return_value="fake-api-key-12345"),
            patch("app.agent.orchestrator.create_user_tools", return_value=[]),
            patch("app.agent.orchestrator.get_llm", return_value=mock_llm),
        ):
            answers, _ = await orch.answer_form_fields(
                user_id="user-1",
                fields=[
                    {"label": "Cover letter", "field_type": "textarea", "options": [], "required": False},
                    {"label": "Why this role?", "field_type": "textarea", "options": [], "required": False},
                ],
                profile=FakeProfile(),
                qa_pairs=[],
                llm_settings=FakeLLMSettings(),
                user_email="test@test.com",
            )

        # LLM never called — circuit breaker blocked it before setup
        assert llm_call_count == 0
        for ans in answers:
            assert ans.confidence == 0.0
            assert "quota" in (ans.reasoning or "").lower() or "429" in (ans.reasoning or "")


# ─── Quota skip does NOT affect Q&A or profile tier ──────────────────────────

class TestQuotaDoesNotBlockQATier:
    """Q&A and profile answers must work even when LLM quota is blocked."""

    def setup_method(self):
        clear_quota_state()

    @pytest.mark.asyncio
    async def test_qa_answered_despite_quota_block(self):
        from dataclasses import dataclass

        @dataclass
        class FakeProfile:
            full_name: str | None = "Jane Doe"
            phone: str | None = "+1 555 9999"
            location: str | None = "Austin, TX"
            linkedin_url: str | None = None
            github_url: str | None = None

        @dataclass
        class FakeQA:
            question: str
            answer: str

        @dataclass
        class FakeLLMSettings:
            encrypted_api_key: bytes = b"fake"
            provider: str = "gemini"
            model_name: str = "gemini-pro"

        # Block quota before the request
        _block_quota("fake-api-key-12345", retry_seconds=300)

        fields = [
            {"label": "Full Name",           "field_type": "text", "options": [], "required": True},
            {"label": "Phone Number",         "field_type": "text", "options": [], "required": True},
            {"label": "Notice Period",        "field_type": "text", "options": [], "required": False},
        ]
        qa = [FakeQA("Notice Period", "2 weeks")]

        with (
            patch("app.services.crypto.decrypt", return_value="fake-api-key-12345"),
            patch("app.agent.orchestrator.create_user_tools", return_value=[]),
            patch("app.agent.orchestrator.get_llm", return_value=MagicMock()),
        ):
            answers, _ = await orch.answer_form_fields(
                user_id="user-1",
                fields=fields,
                profile=FakeProfile(),
                qa_pairs=qa,
                llm_settings=FakeLLMSettings(),
                user_email="jane@test.com",
            )

        ans_map = {a.label: a for a in answers}

        # Profile fields answered fine
        assert ans_map["Full Name"].value == "Jane Doe"
        assert ans_map["Full Name"].confidence == 1.0
        assert ans_map["Phone Number"].value == "+1 555 9999"

        # Q&A field answered fine
        assert ans_map["Notice Period"].value == "2 weeks"
        assert ans_map["Notice Period"].confidence >= 0.9
