"""
Apply route — receives form fields from the Chrome extension, runs the AI
agent, persists the application record, and returns filled answers.

REQUEST FLOW:
  Chrome Extension
    → POST /apply/ {job_url, form_fields: [{label, field_type, options}]}
    → Tier 1: check structured profile (name, phone, email, …)
    → Tier 2–3: check QA pairs (exact + fuzzy)
    → Tier 4: call LLM with RAG tools (only for fields not covered above)
    → persist Application record
    → auto-save any LLM-generated answers as QA pairs
    → return {application_id, answers, low_confidence_fields}

LLM API key is NOT required if all fields can be answered from profile / QA.
"""
import uuid
from datetime import datetime
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_db
from app.limiter import limiter
from app.api.deps import get_current_user
from app.models.user import User
from app.models.profile import UserProfile, QAPair, LLMSettings, SavedResume
from app.models.application import Application
from app.agent.orchestrator import answer_form_fields
from app.rag import embedder
from app.rag.ingestor import qa_to_chunks
from app.services.qa_dedup import find_matching_qa
from app.services.resume_ranker import rank_resumes_for_job

router = APIRouter()

LOW_CONFIDENCE_THRESHOLD = 0.6


# ─── Schemas ──────────────────────────────────────────────────────────────────

class FormField(BaseModel):
    label: str
    field_type: str
    options: list[str] = []
    required: bool = True


class ApplyRequest(BaseModel):
    job_url: str
    job_title: str | None = None
    job_description: str | None = None
    company_name: str | None = None
    platform: str = "linkedin"
    form_fields: list[FormField]


class FieldAnswerOut(BaseModel):
    label: str
    value: str | list[str]
    confidence: float
    reasoning: str
    source: str = "llm"


class ApplyResponse(BaseModel):
    application_id: str
    answers: list[FieldAnswerOut]
    low_confidence_fields: list[str]
    selected_resume_id: str | None = None
    selected_resume_label: str | None = None
    resume_mode: str = "auto_select"


# ─── Background helpers ────────────────────────────────────────────────────────

def _embed_qa_bg(user_id: str, qa_id: str, question: str, answer: str, provider: str, api_key: str):
    from app.services.crypto import decrypt as _decrypt
    chunks = qa_to_chunks(question, answer)
    embedder.store_chunks(user_id, chunks, f"qa_{qa_id}", provider, api_key)


# ─── Route ────────────────────────────────────────────────────────────────────

@router.post("/", response_model=ApplyResponse)
@limiter.limit("15/minute")
async def trigger_apply(
    request: Request,
    body: ApplyRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Load optional LLM settings (required for Tier 4; Tiers 1-3 work without)
    llm_result = await db.execute(
        select(LLMSettings).where(LLMSettings.user_id == current_user.id)
    )
    llm_settings = llm_result.scalar_one_or_none()

    # Load profile and Q&A pairs
    profile_result = await db.execute(
        select(UserProfile).where(UserProfile.user_id == current_user.id)
    )
    profile = profile_result.scalar_one_or_none()

    # Only use QA pairs the user has approved.
    # Auto-learned pairs (needs_review=True) are saved for user review but
    # excluded here — an unreviewed AI hallucination must not become permanent.
    qa_result = await db.execute(
        select(QAPair).where(
            (QAPair.profile_id == profile.id if profile else QAPair.profile_id.is_(None)),
            QAPair.needs_review == False,  # noqa: E712
        )
    )
    qa_pairs = qa_result.scalars().all()

    # Select the best saved resume for this job (without rewriting per apply)
    effective_profile = profile
    selected_resume_id: str | None = None
    selected_resume_label: str | None = None
    resume_mode = profile.resume_mode if profile else "auto_select"

    if profile:
        saved_res = await db.execute(
            select(SavedResume)
            .where(SavedResume.profile_id == profile.id)
            .order_by(SavedResume.is_default.desc(), SavedResume.created_at.asc())
        )
        saved_resumes = list(saved_res.scalars().all())
        if saved_resumes:
            selection = rank_resumes_for_job(
                saved_resumes,
                job_title=body.job_title,
                job_description=body.job_description,
                mode=profile.resume_mode,
            )
            if selection.selected is not None:
                selected_resume_id = str(selection.selected.id)
                selected_resume_label = selection.selected.label
                effective_profile = SimpleNamespace(
                    full_name=profile.full_name,
                    phone=profile.phone,
                    location=profile.location,
                    linkedin_url=profile.linkedin_url,
                    github_url=profile.github_url,
                    resume_text=selection.selected.resume_text,
                    structured_data=selection.selected.structured_data or profile.structured_data,
                )

    fields_dicts = [f.model_dump() for f in body.form_fields]

    # Run the agent (LLM-last strategy)
    agent_answers, new_qa_pairs = await answer_form_fields(
        user_id=str(current_user.id),
        fields=fields_dicts,
        profile=effective_profile,
        qa_pairs=list(qa_pairs),
        llm_settings=llm_settings,
        user_email=current_user.email,
    )

    # Auto-save new Q&A pairs discovered by the LLM (held for user review;
    # deduplicated by Canonical Field Intent so equivalent phrasings don't repeat).
    if new_qa_pairs and profile:
        all_qa_res = await db.execute(select(QAPair).where(QAPair.profile_id == profile.id))
        existing_qas = list(all_qa_res.scalars().all())
        for question, answer in new_qa_pairs:
            if find_matching_qa(question, existing_qas) is not None:
                continue
            qa_obj = QAPair(
                profile_id=profile.id,
                question=question,
                answer=answer,
                category="auto",
                needs_review=True,
            )
            db.add(qa_obj)
            existing_qas.append(qa_obj)
        await db.commit()

    # Persist application record
    answers_json = {
        a.label: {
            "value": a.value,
            "confidence": a.confidence,
            "reasoning": a.reasoning,
            "source": a.source,
        }
        for a in agent_answers
    }
    avg_confidence = (
        sum(a.confidence for a in agent_answers) / len(agent_answers)
        if agent_answers else 0.0
    )
    application = Application(
        user_id=current_user.id,
        job_url=body.job_url,
        job_title=body.job_title,
        company_name=body.company_name,
        platform=body.platform,
        status="review",
        ai_answers=answers_json,
        avg_confidence=avg_confidence,
    )
    db.add(application)
    await db.commit()
    await db.refresh(application)

    from app.services.cache import invalidate_user_cache
    await invalidate_user_cache(str(current_user.id))

    low_conf = [a.label for a in agent_answers if a.confidence < LOW_CONFIDENCE_THRESHOLD]

    return ApplyResponse(
        application_id=str(application.id),
        answers=[
            FieldAnswerOut(
                label=a.label,
                value=a.value,
                confidence=a.confidence,
                reasoning=a.reasoning,
                source=a.source,
            )
            for a in agent_answers
        ],
        low_confidence_fields=low_conf,
        selected_resume_id=selected_resume_id,
        selected_resume_label=selected_resume_label,
        resume_mode=resume_mode,
    )
