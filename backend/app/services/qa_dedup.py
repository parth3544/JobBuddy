"""
Dynamic Semantic Q&A Deduplication & Canonical Field Intent Matching.

Prevents duplicate Q&A pairs for equivalent phrasings such as
"What is your notice period?" and "Notice period", and resolves lookups
dynamically across phrasings.
"""
from __future__ import annotations

import re
from typing import Any, Sequence


_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "do", "does", "did",
    "you", "your", "yours", "we", "our", "have", "has", "had", "can", "could",
    "would", "will", "what", "which", "who", "how", "when", "where", "why",
    "in", "on", "at", "to", "for", "of", "with", "from", "by", "about",
    "please", "enter", "provide", "specify", "share", "tell", "us", "me",
    "if", "any", "this", "that", "these", "those", "be", "being", "been",
}

_CANONICAL_INTENTS: dict[str, str] = {
    # Contact & identity
    "e mail": "email",
    "email": "email",
    "email address": "email",
    "confirm email": "email",
    "confirm email address": "email",
    "phone": "phone",
    "phone number": "phone",
    "mobile": "phone",
    "mobile number": "phone",
    "contact number": "phone",
    "telephone": "phone",
    "linkedin": "linkedin",
    "linkedin url": "linkedin",
    "linkedin profile": "linkedin",
    "linkedin profile url": "linkedin",
    "github": "github",
    "github url": "github",
    "github profile": "github",
    "github profile url": "github",
    "full name": "full_name",
    "name": "full_name",
    # Notice period / availability
    "notice period": "notice_period",
    "notice perios": "notice_period",
    "notice period days": "notice_period",
    "notice period in days": "notice_period",
    "how soon can you join": "notice_period",
    "earliest start date": "notice_period",
    "availability to start": "notice_period",
    "when can you start": "notice_period",
    # Compensation
    "expected salary": "expected_salary",
    "salary expectations": "expected_salary",
    "desired salary": "expected_salary",
    "desired compensation": "expected_salary",
    "expected ctc": "expected_salary",
    "current salary": "current_salary",
    "current ctc": "current_salary",
    "current compensation": "current_salary",
    # Location / Residence
    "location": "location",
    "current location": "location",
    "where do you live": "location",
    "live": "location",
    "where are you based": "location",
    "based": "location",
    "reside": "location",
    "residence": "location",
    "country": "location",
    "country of residence": "location",
    "country residence": "location",
    "city": "location",
    "current city": "location",
    "address": "location",
    "current address": "location",
    # Work auth & relocation
    "work authorization": "work_authorization",
    "authorized to work": "work_authorization",
    "legally authorized to work": "work_authorization",
    "visa sponsorship": "visa_sponsorship",
    "require sponsorship": "visa_sponsorship",
    "require visa sponsorship": "visa_sponsorship",
    "willing to relocate": "relocation",
    "willing relocate": "relocation",
    "willingness relocate": "relocation",
    "can relocate": "relocation",
    "able relocate": "relocation",
    "open relocate": "relocation",
    "open to relocation": "relocation",
    "open relocation": "relocation",
    "relocate": "relocation",
    "relocation": "relocation",
    # Experience
    "years of experience": "years_of_experience",
    "total experience": "years_of_experience",
    "relevant experience": "years_of_experience",
}

_FILLER_PREFIXES = (
    "what is your ",
    "what are your ",
    "please enter your ",
    "please provide your ",
    "please specify your ",
    "please share your ",
    "enter your ",
    "provide your ",
    "your ",
)


def normalize_question(text: str) -> str:
    """Lowercase, strip punctuation/extra whitespace, and trim common question prefixes."""
    s = re.sub(r"[^a-z0-9\s]", " ", (text or "").lower())
    s = re.sub(r"\s+", " ", s).strip()
    for prefix in _FILLER_PREFIXES:
        if s.startswith(prefix):
            s = s[len(prefix):].strip()
            break
    return s


def canonical_intent(text: str) -> str:
    """Map a question/label to a canonical intent key when known, else normalized form."""
    norm = normalize_question(text)
    if norm in _CANONICAL_INTENTS:
        return _CANONICAL_INTENTS[norm]
    # Also check content-word signature (stopwords stripped)
    sig = " ".join(w for w in norm.split() if w not in _STOPWORDS)
    return _CANONICAL_INTENTS.get(sig, norm)


def questions_equivalent(a: str, b: str, threshold: float = 0.72) -> bool:
    """Return True if two questions share canonical intent or high token similarity."""
    ca = canonical_intent(a)
    cb = canonical_intent(b)
    if ca and ca == cb:
        return True
    return question_similarity(a, b) >= threshold


def question_similarity(a: str, b: str) -> float:
    """Compute similarity between two questions using canonical intent + token overlap."""
    ca = canonical_intent(a)
    cb = canonical_intent(b)
    if ca and ca == cb:
        return 1.0

    na, nb = normalize_question(a), normalize_question(b)
    words_a = {w for w in na.split() if w not in _STOPWORDS and len(w) > 1}
    words_b = {w for w in nb.split() if w not in _STOPWORDS and len(w) > 1}
    if not words_a or not words_b:
        return 0.0
    common = words_a & words_b
    union = words_a | words_b
    jaccard = len(common) / len(union)
    overlap_coeff = len(common) / min(len(words_a), len(words_b))
    return max(jaccard, overlap_coeff * 0.85)


def find_matching_qa(
    question: str,
    existing_pairs: Sequence[Any],
    threshold: float = 0.72,
) -> Any | None:
    """Return the best existing QAPair that means the same thing as `question`, or None."""
    target_intent = canonical_intent(question)
    best_score = 0.0
    best_qa = None
    for qa in existing_pairs:
        q_text = getattr(qa, "question", "")
        if canonical_intent(q_text) == target_intent and target_intent:
            return qa
        score = question_similarity(question, q_text)
        if score >= threshold and score > best_score:
            best_score = score
            best_qa = qa
    return best_qa
