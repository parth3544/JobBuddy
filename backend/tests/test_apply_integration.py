"""
Integration test for the full apply agent flow using the real Gemini API.

This test skips automatically when GEMINI_API_KEY is not set. Run it to
verify the full agent-tool-calling loop produces sensible answers.

Setup before running:
    export GEMINI_API_KEY=AIzaSy...

Run:
    docker compose exec api pytest tests/test_apply_integration.py -v -s
"""
import os
import asyncio
import pytest
from dataclasses import dataclass


# Skip entire module if no API key
pytestmark = pytest.mark.skipif(
    not os.getenv("GEMINI_API_KEY"),
    reason="GEMINI_API_KEY not set — skipping integration test",
)


@dataclass
class FakeProfile:
    full_name: str = "Parth Bajaj"
    phone: str = "+1-555-0100"
    location: str = "San Francisco, CA"
    linkedin_url: str = "https://linkedin.com/in/parthbajaj"
    github_url: str = "https://github.com/parthbajaj"


@dataclass
class FakeQA:
    question: str
    answer: str


@dataclass
class FakeLLMSettings:
    provider: str = "gemini"
    model_name: str = "gemini-2.0-flash-lite"
    encrypted_api_key: str = ""


QUOTA_MARKERS = ("RESOURCE_EXHAUSTED", "429", "quota", "rate limit")


def skip_if_quota(e: Exception) -> None:
    """Detect quota/rate-limit errors and skip instead of fail."""
    msg = str(e).lower()
    if any(m.lower() in msg for m in QUOTA_MARKERS):
        pytest.skip(f"Gemini API quota exceeded (expected on free tier after many runs): {e}")


@pytest.fixture
def gemini_key():
    return os.environ["GEMINI_API_KEY"]


@pytest.fixture
def llm_settings(gemini_key):
    from app.services.crypto import encrypt
    settings = FakeLLMSettings()
    settings.encrypted_api_key = encrypt(gemini_key)
    return settings


@pytest.fixture
def qa_pairs():
    return [
        FakeQA("What is your notice period?", "I can start in 2 weeks."),
        FakeQA("Are you authorized to work in the US?", "Yes, I am a US citizen."),
        FakeQA("What is your expected salary?", "$90,000 to $110,000 annually."),
        FakeQA("How many years of Python experience do you have?", "4 years of professional Python experience."),
    ]


@pytest.mark.asyncio
async def test_agent_fills_simple_text_field(llm_settings, qa_pairs):
    """Agent should answer a text field about notice period."""
    from app.agent.orchestrator import answer_form_fields

    fields = [{"label": "Notice period", "field_type": "text", "options": [], "required": True}]
    try:
        answers = await answer_form_fields(
            user_id="test-user-integration",
            fields=fields,
            profile=FakeProfile(),
            qa_pairs=qa_pairs,
            llm_settings=llm_settings,
        )
    except Exception as e:
        skip_if_quota(e)
        raise

    assert len(answers) == 1
    ans = answers[0]
    skip_if_quota(Exception(ans.reasoning))  # Agent caught the error internally
    assert ans.label == "Notice period"
    assert isinstance(ans.value, str)
    assert len(ans.value) > 0
    assert ans.confidence > 0.5, f"Expected high confidence, got {ans.confidence}: {ans.reasoning}"
    print(f"\nNotice period answer: '{ans.value}' (confidence={ans.confidence:.2f})")


@pytest.mark.asyncio
async def test_agent_fills_dropdown_field(llm_settings, qa_pairs):
    """Agent should select a valid dropdown option for Python experience."""
    from app.agent.orchestrator import answer_form_fields

    fields = [
        {
            "label": "Years of Python experience",
            "field_type": "dropdown",
            "options": ["0-1", "1-3", "3-5", "5+"],
            "required": True,
        }
    ]
    try:
        answers = await answer_form_fields(
            user_id="test-user-integration",
            fields=fields,
            profile=FakeProfile(),
            qa_pairs=qa_pairs,
            llm_settings=llm_settings,
        )
    except Exception as e:
        skip_if_quota(e)
        raise

    ans = answers[0]
    skip_if_quota(Exception(ans.reasoning))
    assert ans.value in ["0-1", "1-3", "3-5", "5+"], f"Got invalid option: {ans.value}"
    assert ans.confidence >= 0.5
    print(f"\nPython experience: '{ans.value}' (confidence={ans.confidence:.2f})")


@pytest.mark.asyncio
async def test_agent_fills_radio_yes_no(llm_settings, qa_pairs):
    """Agent should answer Yes/No radio for work authorization."""
    from app.agent.orchestrator import answer_form_fields

    fields = [
        {
            "label": "Are you authorized to work in the US?",
            "field_type": "radio",
            "options": ["Yes", "No"],
            "required": True,
        }
    ]
    try:
        answers = await answer_form_fields(
            user_id="test-user-integration",
            fields=fields,
            profile=FakeProfile(),
            qa_pairs=qa_pairs,
            llm_settings=llm_settings,
        )
    except Exception as e:
        skip_if_quota(e)
        raise

    ans = answers[0]
    skip_if_quota(Exception(ans.reasoning))
    assert ans.value in ["Yes", "No"], f"Got invalid option: {ans.value}"
    assert ans.value == "Yes"
    assert ans.confidence >= 0.7
    print(f"\nWork auth: '{ans.value}' (confidence={ans.confidence:.2f})")


@pytest.mark.asyncio
async def test_agent_handles_multiple_fields(llm_settings, qa_pairs):
    """Agent should fill all fields in one call without crashing."""
    from app.agent.orchestrator import answer_form_fields

    fields = [
        {"label": "Full name", "field_type": "text", "options": [], "required": True},
        {"label": "Phone number", "field_type": "text", "options": [], "required": False},
        {"label": "Years of Python experience", "field_type": "dropdown",
         "options": ["0-1", "1-3", "3-5", "5+"], "required": True},
        {"label": "Work authorization", "field_type": "radio",
         "options": ["Yes", "No"], "required": True},
    ]
    try:
        answers = await answer_form_fields(
            user_id="test-user-integration",
            fields=fields,
            profile=FakeProfile(),
            qa_pairs=qa_pairs,
            llm_settings=llm_settings,
        )
    except Exception as e:
        skip_if_quota(e)
        raise

    assert len(answers) == 4
    for a in answers:
        skip_if_quota(Exception(a.reasoning))
    labels = {a.label for a in answers}
    assert "Full name" in labels
    assert "Phone number" in labels

    name_ans = next(a for a in answers if a.label == "Full name")
    assert "Parth" in str(name_ans.value)

    print("\nMulti-field results:")
    for a in answers:
        print(f"  [{a.label}]: '{a.value}' (conf={a.confidence:.2f})")
