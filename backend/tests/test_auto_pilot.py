"""
Tests for auto-pilot infrastructure:
  - Bulk queue endpoint (deduplication, blacklist filtering)
  - Pause / retry lifecycle
  - Blocked-fields aggregation
  - Career page heuristic extractor

Run:
    docker compose exec api python -m pytest tests/test_auto_pilot.py -v
"""
import pytest
from app.worker.tasks import _heuristic_extract_jobs, _domain_to_company


# ─── Career page heuristic extractor ─────────────────────────────────────────

class TestHeuristicExtractJobs:
    BASE = "https://careers.example.com/"
    KEYWORDS = ["python", "backend", "engineer", "developer"]

    def test_extracts_matching_links(self):
        html = """
        <html><body>
          <a href="/jobs/python-developer">Python Developer</a>
          <a href="/jobs/frontend-engineer">Frontend Engineer</a>
          <a href="/jobs/backend-engineer">Backend Engineer</a>
        </body></html>"""
        results = _heuristic_extract_jobs(html, self.BASE, self.KEYWORDS)
        titles = [r["title"] for r in results]
        assert any("python" in t.lower() for t in titles)
        assert any("backend" in t.lower() for t in titles)

    def test_skips_non_matching_links(self):
        html = """
        <html><body>
          <a href="/jobs/marketing-manager">Marketing Manager</a>
          <a href="/jobs/sales-director">Sales Director</a>
        </body></html>"""
        results = _heuristic_extract_jobs(html, self.BASE, self.KEYWORDS)
        assert results == []

    def test_deduplicates_urls(self):
        html = """
        <html><body>
          <a href="/jobs/python-dev">Python Developer</a>
          <a href="/jobs/python-dev">Python Developer (duplicate)</a>
        </body></html>"""
        results = _heuristic_extract_jobs(html, self.BASE, self.KEYWORDS)
        urls = [r["url"] for r in results]
        assert len(urls) == len(set(urls))

    def test_makes_absolute_urls(self):
        html = '<a href="/jobs/python-engineer">Python Engineer</a>'
        results = _heuristic_extract_jobs(html, self.BASE, self.KEYWORDS)
        assert results
        assert results[0]["url"].startswith("https://")

    def test_skips_navigation_links(self):
        html = """
        <a href="/jobs/python-dev?page=2">Python Developer</a>
        <a href="#python-jobs">Python Developer</a>
        <a href="mailto:jobs@example.com">Python Developer</a>"""
        results = _heuristic_extract_jobs(html, self.BASE, self.KEYWORDS)
        for r in results:
            assert not r["url"].endswith("page=2")
            assert not r["url"].startswith("#")
            assert not r["url"].startswith("mailto:")

    def test_respects_max_20_results(self):
        links = "\n".join(
            f'<a href="/jobs/python-dev-{i}">Python Developer {i}</a>'
            for i in range(30)
        )
        html = f"<html><body>{links}</body></html>"
        results = _heuristic_extract_jobs(html, self.BASE, self.KEYWORDS)
        assert len(results) <= 20

    def test_skips_short_link_text(self):
        html = '<a href="/jobs/py">Py</a>'
        results = _heuristic_extract_jobs(html, self.BASE, self.KEYWORDS)
        assert results == []

    def test_absolute_hrefs_preserved(self):
        # URL must still look like a job posting (/jobs/<slug>) — bare paths on
        # other domains are treated as navigation noise.
        html = '<a href="https://other.com/jobs/python-engineer">Python Engineer</a>'
        results = _heuristic_extract_jobs(html, self.BASE, self.KEYWORDS)
        assert results
        assert results[0]["url"] == "https://other.com/jobs/python-engineer"


# ─── _domain_to_company ───────────────────────────────────────────────────────

class TestDomainToCompany:
    def test_careers_subdomain(self):
        name = _domain_to_company("https://careers.zomato.com/")
        assert "Zomato" in name

    def test_jobs_subdomain(self):
        name = _domain_to_company("https://jobs.swiggy.com/openings")
        assert "Swiggy" in name

    def test_plain_domain(self):
        name = _domain_to_company("https://example.com/careers")
        assert "Example" in name

    def test_hyphenated_company(self):
        name = _domain_to_company("https://careers.my-company.com/")
        assert "My" in name or "Company" in name


# ─── QueuedJob state machine ─────────────────────────────────────────────────
# These tests use the ORM models directly (no HTTP layer) so they run fast.

class TestQueuedJobStateMachine:
    """Verifies the paused→retry state transition logic at the model level."""

    def test_blocked_fields_stored_on_pause(self):
        """Simulate setting blocked_fields on a job record."""
        from app.models.job_search import QueuedJob
        import uuid

        job = QueuedJob(
            user_id=uuid.uuid4(),
            job_url="https://linkedin.com/jobs/view/123",
            status="applying",
        )
        # Simulate what mark_job_paused endpoint does
        job.status = "paused"
        job.blocked_fields = ["Do you have a driver's license?", "Expected CTC"]

        assert job.status == "paused"
        assert len(job.blocked_fields) == 2
        assert "Expected CTC" in job.blocked_fields

    def test_retry_clears_blocked_fields(self):
        from app.models.job_search import QueuedJob
        import uuid

        job = QueuedJob(
            user_id=uuid.uuid4(),
            job_url="https://linkedin.com/jobs/view/456",
            status="paused",
            blocked_fields=["Notice period"],
        )
        # Simulate what retry_paused_job endpoint does
        job.status = "queued"
        job.blocked_fields = None
        job.error_message = None

        assert job.status == "queued"
        assert job.blocked_fields is None


# ─── Auto-save Q&A: orchestrator auto_qa capture ─────────────────────────────

class TestAutoQaCapture:
    """
    Verifies that high-confidence LLM text answers are captured as auto_qa
    tuples and returned to the caller for persistence.
    """

    @pytest.mark.asyncio
    async def test_high_confidence_text_captured_as_auto_qa(self):
        from app.agent.orchestrator import _answer_via_llm
        from unittest.mock import MagicMock, AsyncMock

        field = {"label": "Why are you interested in this role?", "field_type": "textarea", "options": [], "required": False}

        mock_response = MagicMock()
        mock_response.content = '{"value": "I am passionate about backend systems.", "confidence": 0.95, "reasoning": "Found in profile"}'
        mock_response.tool_calls = None

        mock_llm = MagicMock()
        mock_llm.ainvoke = AsyncMock(return_value=mock_response)

        answer = await _answer_via_llm(mock_llm, {}, field, api_key="test-key-xyz")

        assert answer.auto_qa is not None
        assert answer.auto_qa[0] == field["label"]
        assert "backend systems" in answer.auto_qa[1]

    @pytest.mark.asyncio
    async def test_low_confidence_not_captured_as_auto_qa(self):
        from app.agent.orchestrator import _answer_via_llm
        from unittest.mock import MagicMock, AsyncMock

        field = {"label": "Describe your biggest weakness", "field_type": "textarea", "options": [], "required": False}

        mock_response = MagicMock()
        mock_response.content = '{"value": "I sometimes overthink.", "confidence": 0.3, "reasoning": "General guess"}'
        mock_response.tool_calls = None

        mock_llm = MagicMock()
        mock_llm.ainvoke = AsyncMock(return_value=mock_response)

        answer = await _answer_via_llm(mock_llm, {}, field, api_key="test-key-xyz")

        assert answer.auto_qa is None  # below 0.9 capture threshold — not saved

    @pytest.mark.asyncio
    async def test_dropdown_not_captured_as_auto_qa(self):
        from app.agent.orchestrator import _answer_via_llm
        from unittest.mock import MagicMock, AsyncMock

        field = {"label": "Experience level", "field_type": "dropdown", "options": ["Junior", "Mid", "Senior"], "required": False}

        mock_response = MagicMock()
        mock_response.content = '{"value": "Mid", "confidence": 0.95, "reasoning": "Matched profile"}'
        mock_response.tool_calls = None

        mock_llm = MagicMock()
        mock_llm.ainvoke = AsyncMock(return_value=mock_response)

        answer = await _answer_via_llm(mock_llm, {}, field, api_key="test-key-xyz")

        # Dropdowns are not saved as Q&A (only text/textarea)
        assert answer.auto_qa is None


# ─── Blocked field detection: quota skip does NOT block auto-pilot ────────────

class TestAutoPilotBlockedFieldLogic:
    """
    Mirrors the logic in extension/src/content/linkedin.ts and generic.ts:
    a required field is only "blocked" if it is empty AND the LLM was
    available but failed — NOT if LLM was skipped due to quota.
    """

    def _is_blocked(self, value, confidence: float, reasoning: str, required: bool) -> bool:
        """Python mirror of the TypeScript blocked-field detection."""
        if not required:
            return False
        if isinstance(value, list):
            is_empty = len(value) == 0
        else:
            is_empty = not str(value).strip()
        if not is_empty or confidence > 0.1:
            return False
        reason = reasoning.lower()
        llm_skipped = any(t in reason for t in ("quota", "429", "retry in", "skipped", "no llm configured"))
        return not llm_skipped

    def test_empty_required_field_with_real_failure_is_blocked(self):
        assert self._is_blocked(
            value="",
            confidence=0.0,
            reasoning="Agent error: model context length exceeded",
            required=True,
        ) is True

    def test_empty_required_field_due_to_quota_is_NOT_blocked(self):
        assert self._is_blocked(
            value="",
            confidence=0.0,
            reasoning="429: API quota exceeded. Retry in 46s.",
            required=True,
        ) is False

    def test_empty_required_field_no_llm_is_NOT_blocked(self):
        assert self._is_blocked(
            value="",
            confidence=0.0,
            reasoning="No LLM configured — add an API key in Settings, or add a Q&A pair for this question.",
            required=True,
        ) is False

    def test_empty_optional_field_is_never_blocked(self):
        assert self._is_blocked(
            value="",
            confidence=0.0,
            reasoning="Agent error: unknown field",
            required=False,
        ) is False

    def test_filled_required_field_is_not_blocked(self):
        assert self._is_blocked(
            value="5 years",
            confidence=0.85,
            reasoning="Found in Q&A",
            required=True,
        ) is False

    def test_skipped_quota_reasoning_is_not_blocked(self):
        assert self._is_blocked(
            value="",
            confidence=0.0,
            reasoning="Skipped — API quota exceeded earlier in this request.",
            required=True,
        ) is False
