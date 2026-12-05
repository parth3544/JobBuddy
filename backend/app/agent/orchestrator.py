"""
Agent Orchestrator — processes job application form fields and generates answers.

ANSWER PRIORITY (LLM-last strategy):
  1. Structured profile  — exact lookup (name, phone, email, location …)
  2. QA exact match      — question == field label (after normalization)
  3. QA fuzzy match      — high word-overlap between question and label
  4. LLM tool-calling    — only if the above tiers all miss

Benefits of LLM-last:
  - Zero API cost for common fields (name, phone, email)
  - Instant answers for fields the user has already trained via Q&A
  - LLM is reserved for genuinely unknown fields
  - Auto-QA capture: when the LLM answers a text/textarea with high confidence,
    the answer is saved as a new Q&A pair so the next application is faster

THE LLM LOOP (when it runs):
  1. Compose a prompt with the field label, type, and options
  2. Give the LLM access to tools (search_knowledge_base, get_profile_summary)
  3. The LLM calls tools to gather context
  4. LLM produces a final JSON answer: {value, confidence, reasoning}
  5. We repeat up to MAX_TOOL_CALLS to prevent runaway loops
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage, AIMessage

from app.agent.llm_client import (
    get_llm,
    get_api_keys,
    run_with_key_rotation,
    AllKeysQuotaExhaustedError,
    _quota_blocked,
    _quota_key,
    is_quota_available as _is_quota_available,
    block_quota as _block_quota,
    extract_retry_seconds as _extract_retry_seconds,
)
from app.mcp.tools import create_user_tools
from app.services.qa_dedup import canonical_intent, question_similarity

MAX_TOOL_CALLS = 4

SYSTEM_PROMPT = """\
You are an expert job application assistant. Fill a single form field on behalf \
of the applicant by retrieving relevant information from their knowledge base.

Guidelines:
- Call search_knowledge_base with specific queries to find relevant profile data
- Call get_profile_summary for contact info or pre-saved answers
- Make 1-3 tool calls to gather enough context before answering
- Base answers on retrieved data; use reasonable inference only when data is missing

RESPOND WITH VALID JSON ONLY — no markdown, no explanation outside the JSON:
{"value": "<your answer>", "confidence": <0.0-1.0>, "reasoning": "<brief explanation>"}

Confidence guide:
  1.0 = exact data found in profile
  0.8 = strong inference from profile data
  0.5 = partial match or reasonable guess
  0.2 = no relevant data found, general knowledge only

CRITICAL rules for specific field types:
- dropdown / radio: "value" MUST be one of the provided options (exact string match)
- checkbox (multi-select): "value" MUST be a JSON array of option strings
- text / textarea: write professional, concise text
- date: use YYYY-MM-DD format
"""

# ─── Profile field keywords ────────────────────────────────────────────────────

_PROFILE_MATCHERS: list[tuple[list[str], str]] = [
    # (keywords to look for in label, profile_attribute_name)
    # ORDER MATTERS: first match wins. Email must come before location —
    # "Email Address" contains "address" and was filled with the city.
    (["email", "e-mail"],                                    "_email"),
    (["full name", "your name", "applicant name"],          "full_name"),
    (["first name"],                                         "_first_name"),
    (["last name", "surname", "family name"],                "_last_name"),
    (["phone", "mobile", "telephone", "contact number"],     "phone"),
    (["location", "current location", "city", "current city", "address", "street address", "mailing address", "where are you based", "where do you live", "country of residence", "country", "reside"],
                                                             "location"),
    (["linkedin"],                                           "linkedin_url"),
    (["github", "github profile"],                           "github_url"),
]


@dataclass
class FieldAnswer:
    label: str
    value: str | list[str]
    confidence: float
    reasoning: str
    source: str = "llm"  # "profile" | "qa_exact" | "qa_fuzzy" | "llm" | "no_llm"
    # If set, the orchestrator should persist this as a new QA pair
    auto_qa: tuple[str, str] | None = field(default=None, compare=False)


# ─── Tier 1: Structured profile lookup ────────────────────────────────────────

def _try_profile(field_label: str, profile, user_email: str | None) -> FieldAnswer | None:
    label = field_label.lower().strip()
    for keywords, attr in _PROFILE_MATCHERS:
        if not any(kw in label for kw in keywords):
            continue

        if attr == "_email":
            val = user_email
        elif attr == "_first_name":
            fn = getattr(profile, "full_name", None)
            val = fn.split()[0] if fn else None
        elif attr == "_last_name":
            fn = getattr(profile, "full_name", None)
            val = fn.split()[-1] if fn and len(fn.split()) > 1 else None
        else:
            val = getattr(profile, attr, None) if profile else None

        if val:
            return FieldAnswer(
                label=field_label,
                value=val,
                confidence=1.0,
                reasoning=f"Exact profile field match ({attr})",
                source="profile",
            )
    return None


# ─── Tier 2 & 3: QA pair matching ─────────────────────────────────────────────

_STOPWORDS = frozenset(
    "a an the is are your you what how many do have i my we us our it its "
    "this that these those for of to in with and or but at from".split()
)


def _normalize_label(text: str) -> str:
    """Aggressively normalize a field label or Q&A question for matching.

    Strips required markers, special chars, trailing punctuation and extra
    whitespace so that e.g. "Are you willing to relocate? *" matches
    "Are you willing to relocate".
    """
    # Remove required markers and common noise
    text = re.sub(r"[*†‡§¶#@]", "", text)
    text = re.sub(r"\(required\)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\brequired\b", "", text, flags=re.IGNORECASE)
    # Replace special chars (except word chars and basic punctuation) with space
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.lower().strip()


_CANONICAL_ALIASES: dict[str, str] = {
    "e mail": "email",
    "email address": "email",
    "confirm email": "email",
    "confirm email address": "email",
    "your email": "email",
    "phone number": "phone",
    "mobile": "phone",
    "mobile number": "phone",
    "contact number": "phone",
    "telephone": "phone",
    "linkedin url": "linkedin",
    "linkedin profile": "linkedin",
    "linkedin profile url": "linkedin",
    "github url": "github",
    "github profile": "github",
    "github profile url": "github",
    "full name": "full_name",
    "your name": "full_name",
}


def _canonical_field_key(label: str, field_type: str = "text") -> str:
    """Map equivalent field labels (e.g. 'Email' & 'Confirm Email') to one cache key."""
    norm = _normalize_label(label)
    canon = _CANONICAL_ALIASES.get(norm, norm)
    return f"{field_type}:{canon}"


def _keyword_overlap(a: str, b: str) -> float:
    """Jaccard-like overlap on significant words (stopwords removed)."""
    na, nb = _normalize_label(a), _normalize_label(b)
    words_a = {w for w in na.split() if w not in _STOPWORDS and len(w) > 1}
    words_b = {w for w in nb.split() if w not in _STOPWORDS and len(w) > 1}
    if not words_a or not words_b:
        return 0.0
    common = words_a & words_b
    # Use union-based Jaccard for better precision
    union = words_a | words_b
    jaccard = len(common) / len(union)
    # Also compute overlap coefficient (common / smaller set) — better for
    # short labels that are a subset of longer questions
    overlap_coeff = len(common) / min(len(words_a), len(words_b))
    return max(jaccard, overlap_coeff * 0.85)


def _try_qa(field_label: str, qa_pairs: list) -> FieldAnswer | None:
    label_norm = _normalize_label(field_label)
    label_intent = canonical_intent(field_label)
    best_score = 0.0
    best_qa = None

    for qa in qa_pairs:
        q_norm = _normalize_label(qa.question)

        # Exact match after normalization or canonical intent match (e.g. "Notice period" == "What is your notice period?")
        if q_norm == label_norm or (label_intent and canonical_intent(qa.question) == label_intent):
            return FieldAnswer(
                label=field_label,
                value=qa.answer,
                confidence=0.95,
                reasoning=f"Q&A match: {qa.question!r}",
                source="qa_exact",
            )

        # Semantic / token overlap
        score = max(_keyword_overlap(label_norm, q_norm), question_similarity(field_label, qa.question))
        if score > best_score:
            best_score = score
            best_qa = qa

    if best_qa and best_score >= 0.50:
        confidence = min(0.90, 0.60 + best_score * 0.35)
        return FieldAnswer(
            label=field_label,
            value=best_qa.answer,
            confidence=confidence,
            reasoning=f"Fuzzy Q&A match ({best_score:.0%} overlap): {best_qa.question!r}",
            source="qa_fuzzy",
        )
    return None


# ─── LLM answer helpers ────────────────────────────────────────────────────────

def _format_field_prompt(field: dict) -> str:
    lines = [
        "Fill this form field for a job application:",
        f'  Label: "{field["label"]}"',
        f"  Type: {field['field_type']}",
    ]
    if field.get("options"):
        lines.append(f"  Options: {json.dumps(field['options'])}")
    if field.get("required"):
        lines.append("  Required: yes")
    lines.append("\nUse tools to gather profile info, then return your JSON answer.")
    return "\n".join(lines)


def _parse_answer(content: str, field: dict) -> tuple[str | list[str], float, str]:
    """Parse LLM JSON response. Returns (value, confidence, reasoning)."""
    data: dict = {}
    try:
        data = json.loads(content.strip())
    except json.JSONDecodeError:
        m = re.search(r"\{.*?\"value\".*?\}", content, re.DOTALL)
        if m:
            try:
                data = json.loads(m.group())
            except json.JSONDecodeError:
                pass

    value = data.get("value", "")
    confidence = float(data.get("confidence", 0.1))
    reasoning = str(data.get("reasoning", "Could not parse structured response"))

    # Enforce dropdown/radio options
    if field.get("field_type") in {"dropdown", "radio"} and field.get("options"):
        opts = field["options"]
        if value not in opts:
            lower_map = {o.lower(): o for o in opts}
            value = lower_map.get(str(value).lower(), opts[0])
            confidence = min(confidence, 0.5)

    # Enforce checkbox list format
    if field.get("field_type") == "checkbox":
        if isinstance(value, str):
            value = [value] if value else []

    return value, confidence, reasoning


async def _answer_via_llm(
    llm_with_tools,
    tools_map: dict,
    field: dict,
    api_key: str = "",
) -> FieldAnswer:
    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=_format_field_prompt(field)),
    ]
    last_ai = None

    for _ in range(MAX_TOOL_CALLS):
        try:
            response: AIMessage = await llm_with_tools.ainvoke(messages)
        except Exception as exc:
            err_str = str(exc)
            err_lower = err_str.lower()
            if any(t in err_lower for t in ("429", "quota", "resource_exhausted", "rate limit", "rate_limit")):
                retry_secs = _extract_retry_seconds(err_str)
                if api_key:
                    _block_quota(api_key, retry_secs)
                raise  # re-raise so the caller knows it was quota
            raise
        messages.append(response)
        last_ai = response

        if not getattr(response, "tool_calls", None):
            break

        for tc in response.tool_calls:
            tool_fn = tools_map.get(tc["name"])
            try:
                result = tool_fn.invoke(tc.get("args", {})) if tool_fn else f"Unknown tool: {tc['name']}"
            except Exception as e:
                result = f"Tool error: {e}"
            messages.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))

    raw_content = getattr(last_ai, "content", "") or ""
    if isinstance(raw_content, list):
        content = " ".join(
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in raw_content
        )
    else:
        content = str(raw_content)
    value, confidence, reasoning = _parse_answer(content, field)

    # Auto-QA: only capture at very high confidence to prevent hallucinations
    # from becoming permanent. Saved pairs are marked needs_review=True until
    # the user explicitly approves them in the profile UI.
    auto_qa = None
    if (
        field.get("field_type") in {"text", "textarea"}
        and isinstance(value, str)
        and value.strip()
        and confidence >= 0.9
    ):
        auto_qa = (field["label"], value)

    return FieldAnswer(
        label=field["label"],
        value=value,
        confidence=confidence,
        reasoning=reasoning,
        source="llm",
        auto_qa=auto_qa,
    )


# ─── Public API ────────────────────────────────────────────────────────────────

async def answer_form_fields(
    user_id: str,
    fields: list[dict],
    profile,
    qa_pairs: list,
    llm_settings,       # LLMSettings model | None
    user_email: str | None = None,
) -> tuple[list[FieldAnswer], list[tuple[str, str]]]:
    """
    Main entry point. Returns (answers, new_qa_pairs).
    new_qa_pairs: list of (question, answer) tuples to persist as QA pairs.

    LLM is called only for fields that can't be answered from profile or QA.
    If llm_settings is None, unanswerable fields get confidence=0.
    """
    from app.services.crypto import decrypt

    # Build profile summary and QA text (used by LLM tools when LLM is needed)
    profile_parts = []
    if profile:
        for attr, label in [
            ("full_name", "Name"), ("phone", "Phone"), ("location", "Location"),
            ("linkedin_url", "LinkedIn"), ("github_url", "GitHub"),
        ]:
            val = getattr(profile, attr, None)
            if val:
                profile_parts.append(f"{label}: {val}")
    if user_email:
        profile_parts.append(f"Email: {user_email}")
    profile_text = "\n".join(profile_parts)

    qa_formatted = "\n\n".join(
        f"Q: {qa.question}\nA: {qa.answer}" for qa in qa_pairs
    )

    # Collect all decrypted API keys (primary + rotation pool).
    # Clients are built lazily per key so rotating on 429 is seamless.
    api_keys: list[str] = []
    if llm_settings and getattr(llm_settings, "provider", ""):
        try:
            api_keys = get_api_keys(llm_settings)
        except Exception:
            api_keys = []

    llm_cache: dict[str, tuple] = {}

    def _get_client_for_key(key: str):
        if key not in llm_cache:
            tools = create_user_tools(
                user_id, llm_settings.provider, key, profile_text, qa_formatted
            )
            tools_map = {t.name: t for t in tools}
            llm = get_llm(llm_settings.provider, key, llm_settings.model_name)
            llm_cache[key] = (llm.bind_tools(tools), tools_map)
        return llm_cache[key]

    answers: list[FieldAnswer] = []
    new_qa_pairs: list[tuple[str, str]] = []
    resolved_cache: dict[str, FieldAnswer] = {}
    all_keys_exhausted = False

    for f in fields:
        canon_key = _canonical_field_key(f["label"], f.get("field_type", "text"))
        if canon_key in resolved_cache:
            cached = resolved_cache[canon_key]
            answers.append(FieldAnswer(
                label=f["label"],
                value=cached.value,
                confidence=cached.confidence,
                reasoning=cached.reasoning,
                source=cached.source,
            ))
            continue

        answer: FieldAnswer | None = None

        # Tier 1: structured profile
        answer = _try_profile(f["label"], profile, user_email)

        # Tier 2 & 3: QA pairs
        if answer is None:
            answer = _try_qa(f["label"], qa_pairs)

        # Tier 3b: Semantic RAG embedding lookup over stored Q&A chunks
        if answer is None and api_keys:
            try:
                from app.rag.retriever import retrieve as _rag_retrieve
                embed_provider = getattr(llm_settings, "provider", "") or "gemini"
                if embed_provider not in ("gemini", "openai"):
                    embed_provider = "gemini"
                hits = _rag_retrieve(user_id, f["label"], embed_provider, api_keys[0], top_k=3)
                for h in hits:
                    src = str(h.get("source") or "")
                    dist = float(h.get("distance", 1.0))
                    txt = str(h.get("text") or "")
                    if src.startswith("qa_") and dist <= 0.25 and "A:" in txt:
                        ans_part = txt.split("A:", 1)[1].strip()
                        if ans_part:
                            answer = FieldAnswer(
                                label=f["label"],
                                value=ans_part,
                                confidence=round(max(0.75, 0.95 - dist), 2),
                                reasoning=f"Semantic Q&A embedding match (distance={dist:.2f})",
                                source="qa_rag",
                            )
                            break
            except Exception:
                pass

        # Tier 4: LLM with automatic key rotation on 429/quota
        if answer is None:
            if api_keys and not all_keys_exhausted:
                try:
                    async def _call_with_key(k: str) -> FieldAnswer:
                        llm_with_tools, tools_map = _get_client_for_key(k)
                        return await _answer_via_llm(llm_with_tools, tools_map, f, k)

                    answer = await run_with_key_rotation(api_keys, _call_with_key)
                    if answer.auto_qa:
                        new_qa_pairs.append(answer.auto_qa)
                except AllKeysQuotaExhaustedError as e:
                    all_keys_exhausted = True
                    answer = FieldAnswer(
                        label=f["label"], value="", confidence=0.0,
                        reasoning=f"429: API quota exceeded. Retry in {e.retry_in_seconds}s.",
                        source="no_llm",
                    )
                except Exception as e:
                    answer = FieldAnswer(
                        label=f["label"], value="", confidence=0.0,
                        reasoning=f"Agent error: {e}", source="llm",
                    )
            elif all_keys_exhausted:
                answer = FieldAnswer(
                    label=f["label"], value="", confidence=0.0,
                    reasoning="Skipped — API quota exceeded earlier in this request.",
                    source="no_llm",
                )
            else:
                answer = FieldAnswer(
                    label=f["label"], value="", confidence=0.0,
                    reasoning="No LLM configured — add an API key in Settings, or add a Q&A pair for this question.",
                    source="no_llm",
                )

        resolved_cache[canon_key] = answer
        answers.append(answer)

    return answers, new_qa_pairs
