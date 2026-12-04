"""Tests for dynamic semantic Q&A deduplication and career page categories."""
from dataclasses import dataclass

from app.services.qa_dedup import canonical_intent, find_matching_qa
from app.services.career_pages import (
    normalize_career_pages,
    extract_career_page_urls,
    list_career_categories,
)


@dataclass
class FakeQA:
    id: str
    question: str
    answer: str


def test_canonical_intent_unifies_equivalent_questions():
    assert canonical_intent("What is your notice period?") == "notice_period"
    assert canonical_intent("Notice period") == "notice_period"
    assert canonical_intent("notice perios") == "notice_period"
    assert canonical_intent("How soon can you join?") == "notice_period"


def test_find_matching_qa_prevents_duplicates():
    existing = [FakeQA(id="1", question="What is your notice period?", answer="30 days")]
    match = find_matching_qa("Notice period", existing)
    assert match is not None
    assert match.id == "1"

    typo_match = find_matching_qa("notice perios", existing)
    assert typo_match is not None
    assert typo_match.id == "1"

    unrelated = find_matching_qa("Do you hold a valid US passport?", existing)
    assert unrelated is None


def test_career_page_categories_normalize_and_filter():
    raw = [
        "https://careers.legacy.com",
        {"url": "https://boards.greenhouse.io/anthropic", "category": "AI / ML", "label": "Anthropic"},
        {"url": "https://boards.greenhouse.io/stripe", "category": "FinTech", "label": "Stripe"},
    ]
    pages = normalize_career_pages(raw)
    assert len(pages) == 3
    assert pages[0]["category"] == "General"
    assert list_career_categories(raw) == ["AI / ML", "FinTech", "General"]
    assert extract_career_page_urls(raw, category="AI / ML") == ["https://boards.greenhouse.io/anthropic"]
    assert len(extract_career_page_urls(raw)) == 3
