"""Tests for in-form canonical field deduplication in orchestrator.py."""
from types import SimpleNamespace
import pytest

from app.agent.orchestrator import answer_form_fields, _canonical_field_key


def test_canonical_field_key_collapses_common_aliases():
    assert _canonical_field_key("Email") == _canonical_field_key("Confirm Email *")
    assert _canonical_field_key("Phone Number") == _canonical_field_key("Mobile Number")
    assert _canonical_field_key("LinkedIn URL") == _canonical_field_key("LinkedIn Profile")


@pytest.mark.asyncio
async def test_answer_form_fields_deduplicates_equivalent_fields():
    profile = SimpleNamespace(
        full_name="Parth",
        phone="9999999999",
        location="Bengaluru",
        linkedin_url="https://linkedin.com/in/parth",
        github_url=None,
    )
    qa = SimpleNamespace(question="What is your notice period?", answer="30 days")
    fields = [
        {"label": "Email", "field_type": "text"},
        {"label": "Confirm Email *", "field_type": "text"},
        {"label": "What is your notice period?", "field_type": "text"},
        {"label": "What is your notice period? (required)", "field_type": "text"},
    ]

    answers, new_qa = await answer_form_fields(
        user_id="u1",
        fields=fields,
        profile=profile,
        qa_pairs=[qa],
        llm_settings=None,
        user_email="parth@example.com",
    )

    assert len(answers) == 4
    assert answers[0].label == "Email"
    assert answers[0].value == "parth@example.com"
    assert answers[1].label == "Confirm Email *"
    assert answers[1].value == "parth@example.com"
    assert answers[2].value == "30 days"
    assert answers[3].label == "What is your notice period? (required)"
    assert answers[3].value == "30 days"
    assert new_qa == []
