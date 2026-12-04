"""
Chat Agent — conversational interface over the user's profile and applications.

Capabilities:
  - Answer questions about the user's profile, history, and preferences
  - Detect "learning" statements ("my notice period is 30 days") and surface
    them as new Q&A pairs to be saved by the caller
  - Use RAG (ChromaDB) to answer questions about the resume
  - Handle fallback gracefully when no RAG data exists

The agent runs a single LLM call (no tool loop) for chat to keep latency low.
Profile data + recent QA pairs are injected as context in the system prompt.
"""
from __future__ import annotations

import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.agent.llm_client import get_llm


_CHAT_SYSTEM = """\
You are a smart personal assistant for a job seeker. You have access to the \
user's profile information, Q&A pairs, and resume data shown below.

Your job:
1. Answer questions about the user's profile, skills, experience, and job applications.
2. If the user tells you new information (e.g. "my notice period is 30 days", \
   "I know React and TypeScript"), confirm and detect it as a NEW_QA in your response.
3. Keep answers concise and professional.
4. If you cannot find relevant information, say so honestly.

When you detect a new piece of learnable information, append a special block at \
the very end of your response (after the main answer):

NEW_QA_START
Q: <the question this answers>
A: <the answer>
CATEGORY: <work | personal | skills | availability | compensation | other>
NEW_QA_END

You may include zero or more NEW_QA blocks. Do NOT include NEW_QA blocks for \
information that is already in the Q&A list below.

---
PROFILE:
{profile_context}

Q&A KNOWLEDGE BASE:
{qa_context}
---
"""


async def chat_with_profile(
    user_id: str,
    message: str,
    profile,
    qa_pairs: list,
    provider: str,
    api_key: str,
    model: str,
) -> tuple[str, list[tuple[str, str, str]]]:
    """
    Run a single-turn chat with the user.

    Returns:
        (reply_text, new_qa_pairs)
        new_qa_pairs: list of (question, answer, category) tuples to save
    """
    # Build profile context string
    profile_lines = []
    if profile:
        for attr, label in [
            ("full_name", "Name"), ("phone", "Phone"), ("location", "Location"),
            ("linkedin_url", "LinkedIn"), ("github_url", "GitHub"),
        ]:
            val = getattr(profile, attr, None)
            if val:
                profile_lines.append(f"{label}: {val}")
        if profile.resume_text:
            # Include first 800 chars of resume as context
            snippet = profile.resume_text[:800].replace("\n", " ")
            profile_lines.append(f"Resume snippet: {snippet}…")
    profile_context = "\n".join(profile_lines) or "No profile information available yet."

    # Build Q&A context (all pairs, truncated to keep prompt manageable)
    qa_lines = []
    for qa in qa_pairs[:40]:  # cap at 40 pairs
        qa_lines.append(f"Q: {qa.question}\nA: {qa.answer}")
    qa_context = "\n\n".join(qa_lines) or "No Q&A pairs saved yet."

    # Use plain string replacement instead of .format() so that any { or }
    # inside the user's resume/QA text (e.g. code snippets, JSON) don't
    # trigger a KeyError from Python's str.format() parser.
    system = (
        _CHAT_SYSTEM
        .replace("{profile_context}", profile_context)
        .replace("{qa_context}", qa_context)
    )

    llm = get_llm(provider, api_key, model)
    messages = [
        SystemMessage(content=system),
        HumanMessage(content=message),
    ]
    response = await llm.ainvoke(messages)
    # LangChain may return content as a string or a list of content blocks
    raw = response.content
    if isinstance(raw, list):
        full_text = " ".join(
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in raw
        )
    else:
        full_text = str(raw or "")

    # Parse out NEW_QA blocks
    new_qa_pairs: list[tuple[str, str, str]] = []
    reply = full_text

    for block in re.finditer(
        r"NEW_QA_START\s*\nQ:\s*(.+?)\nA:\s*(.+?)\nCATEGORY:\s*(\w+)\s*\nNEW_QA_END",
        full_text,
        re.DOTALL,
    ):
        q = block.group(1).strip()
        a = block.group(2).strip()
        cat = block.group(3).strip().lower()
        new_qa_pairs.append((q, a, cat))

    # Remove the NEW_QA blocks from the visible reply
    reply = re.sub(r"\nNEW_QA_START.*?NEW_QA_END", "", reply, flags=re.DOTALL).strip()

    return reply, new_qa_pairs
