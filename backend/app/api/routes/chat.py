"""
Chat route — conversational interface over the user's knowledge base.

POST /chat/   { "message": "..." }
              → { "reply": "...", "saved_qa": 2 }

Error handling:
  - API key issues (invalid, expired, quota exceeded) → 400 with user-facing message
  - All other server errors → logged to /app/logs/errors.log, 500 returned without detail
"""
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_db
from app.api.deps import get_current_user
from app.models.user import User
from app.models.profile import UserProfile, QAPair, LLMSettings
from app.services.crypto import decrypt
from app.services.logger import log_error
from app.agent.chat_agent import chat_with_profile
from app.rag import embedder
from app.rag.ingestor import qa_to_chunks

router = APIRouter()

# Substrings that indicate an API key / auth problem — safe to show the user
_AUTH_ERROR_HINTS = (
    "api key", "apikey", "api_key",
    "authentication", "unauthorized", "permission denied",
    "invalid key", "invalid credential",
    "quota", "resource_exhausted",
    "rate limit", "rate_limit",
    "insufficient_quota",
)


def _is_auth_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(hint in msg for hint in _AUTH_ERROR_HINTS)


def _user_friendly_auth_message(exc: Exception) -> str:
    msg = str(exc).lower()
    if "quota" in msg or "resource_exhausted" in msg or "insufficient_quota" in msg:
        return "Your LLM API quota is exhausted. Check your usage limits in the provider dashboard."
    if "rate limit" in msg or "rate_limit" in msg:
        return "LLM rate limit hit. Please wait a moment and try again."
    return "Your LLM API key appears to be invalid or expired. Please update it in Settings."


class ChatRequest(BaseModel):
    message: str


def _embed_qa_bg(user_id: str, qa_id: str, question: str, answer: str, provider: str, api_key: str):
    chunks = qa_to_chunks(question, answer)
    embedder.store_chunks(user_id, chunks, f"qa_{qa_id}", provider, api_key)


@router.post("/")
async def chat(
    body: ChatRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not body.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    # Load LLM settings (required for chat)
    llm_result = await db.execute(
        select(LLMSettings).where(LLMSettings.user_id == current_user.id)
    )
    llm_settings = llm_result.scalar_one_or_none()
    if not llm_settings or not llm_settings.provider or not llm_settings.encrypted_api_key:
        raise HTTPException(
            status_code=400,
            detail="Configure a LLM API key in Settings → LLM Provider to use the chatbot.",
        )

    # Load profile and QA pairs
    profile_result = await db.execute(
        select(UserProfile).where(UserProfile.user_id == current_user.id)
    )
    profile = profile_result.scalar_one_or_none()

    qa_result = await db.execute(
        select(QAPair).where(
            QAPair.profile_id == profile.id if profile else QAPair.profile_id.is_(None)
        )
    )
    qa_pairs = qa_result.scalars().all()

    from app.agent.llm_client import get_api_keys, run_with_key_rotation
    api_keys = get_api_keys(llm_settings)
    if not api_keys:
        raise HTTPException(
            status_code=400,
            detail="Configure a LLM API key in Settings → LLM Provider to use the chatbot.",
        )

    try:
        reply, new_qa = await run_with_key_rotation(
            api_keys,
            lambda key: chat_with_profile(
                user_id=str(current_user.id),
                message=body.message,
                profile=profile,
                qa_pairs=list(qa_pairs),
                provider=llm_settings.provider,
                api_key=key,
                model=llm_settings.model_name,
            ),
        )
    except Exception as exc:
        if _is_auth_error(exc):
            raise HTTPException(status_code=400, detail=_user_friendly_auth_message(exc))
        log_error("chat", exc)
        raise HTTPException(status_code=500, detail="internal_error")

    # Persist new Q&A pairs the agent captured
    saved = 0
    if new_qa and profile:
        for question, answer, category in new_qa:
            qa_obj = QAPair(
                profile_id=profile.id,
                question=question,
                answer=answer,
                category=category,
            )
            db.add(qa_obj)
            saved += 1
        await db.commit()

    return {
        "reply": reply,
        "saved_qa": saved,
    }
