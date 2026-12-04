"""
MCP Tools — user-bound LangChain tools that the AI agent calls during an
application session.

WHY A FACTORY FUNCTION?
Each tool needs to know WHICH user's data to query (their ChromaDB collection,
their profile). Rather than a global tool with user state threaded through
global variables, we create a fresh set of tools bound to a specific user
per request. This is clean and thread-safe.

HOW TOOL CALLING WORKS (for the Developer Checkpoint):
1. We define functions with @tool and a docstring.
2. LangChain serialises the function signature + docstring into a JSON schema.
3. That schema is sent to the LLM alongside the prompt.
4. The LLM decides when to call a tool and with what arguments — it outputs
   a structured "tool_call" instead of plain text.
5. We execute the function and send the result back to the LLM as context.
6. The LLM then produces a final answer informed by the tool result.
"""
from __future__ import annotations

from langchain_core.tools import tool as lc_tool

from app.rag import retriever


def create_user_tools(
    user_id: str,
    provider: str,
    api_key: str,
    profile_text: str,
    qa_formatted: str,
) -> list:
    """
    Returns a list of LangChain tools bound to a specific user's context.
    Called once per /apply request — do NOT cache between requests.
    """

    @lc_tool
    def search_knowledge_base(query: str) -> str:
        """
        Search the applicant's resume and Q&A knowledge base for information
        relevant to a specific job application question.
        Use targeted, specific queries for best results.
        Examples: "years Python experience", "education degree university",
        "notice period", "expected salary", "visa work authorization",
        "remote work preference", "programming languages skills".
        Returns the most relevant excerpts from the knowledge base.
        """
        results = retriever.retrieve(
            user_id=user_id,
            query=query,
            provider=provider,
            api_key=api_key,
            top_k=4,
        )
        if not results:
            return "No relevant information found for this query."
        return "\n---\n".join(r["text"] for r in results)

    @lc_tool
    def get_profile_summary() -> str:
        """
        Get the applicant's structured personal information: full name,
        phone number, email, location, LinkedIn URL, GitHub URL, and all
        pre-saved question-answer pairs for common application questions.
        Use this tool for fields like name, contact details, social links,
        or when the applicant has explicitly saved an answer for this type of question.
        """
        parts: list[str] = []
        if profile_text:
            parts.append(f"Profile information:\n{profile_text}")
        if qa_formatted:
            parts.append(f"Pre-saved answers:\n{qa_formatted}")
        return "\n\n".join(parts) if parts else "No profile data available."

    return [search_knowledge_base, get_profile_summary]
