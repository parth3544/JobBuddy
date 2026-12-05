"""
Profile routes — manage resume, structured profile data, Q&A pairs, and RAG embeddings.
"""
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, BackgroundTasks, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from app.database import get_db
from app.api.deps import get_current_user
from app.models.user import User
from app.models.job_search import JobSearchConfig
from app.models.profile import UserProfile, QAPair, LLMSettings, SavedResume
from app.services.auth import verify_password
from app.services.crypto import decrypt
from app.services.qa_dedup import find_matching_qa
from app.services.resume_ranker import rank_resumes_for_job
from app.services.search_config_generator import generate_search_config_from_resume
from app.rag.ingestor import extract_text_from_pdf, chunk_text, qa_to_chunks
from app.rag.resume_parser import parse_resume
from app.rag import embedder, retriever

router = APIRouter()


# ─── Helpers ──────────────────────────────────────────────────────────────────

async def _get_profile_or_404(user_id, db: AsyncSession) -> UserProfile:
    result = await db.execute(select(UserProfile).where(UserProfile.user_id == user_id))
    profile = result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


async def _get_llm_settings(user_id, db: AsyncSession) -> LLMSettings | None:
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == user_id))
    return result.scalar_one_or_none()


def _resolve_embedding_creds(llm: LLMSettings | None) -> tuple[str, str] | None:
    """Return (provider, api_key) from user LLMSettings or server Gemini fallback."""
    if llm and llm.provider in {"gemini", "openai"} and llm.encrypted_api_key:
        return llm.provider, decrypt(llm.encrypted_api_key)
    from app.config import settings
    server_keys = settings.get_gemini_api_keys()
    if server_keys:
        return "gemini", server_keys[0]
    return None


def _embed_resume_bg(user_id: str, chunks: list[str], provider: str, api_key: str):
    embedder.delete_source(user_id, "resume")
    return embedder.store_chunks(user_id, chunks, "resume", provider, api_key)


def _embed_qa_bg(user_id: str, qa_id: str, question: str, answer: str, provider: str, api_key: str):
    chunks = qa_to_chunks(question, answer)
    embedder.store_chunks(user_id, chunks, f"qa_{qa_id}", provider, api_key)


def _embed_profile_bg(user_id: str, profile_facts: list[str], provider: str, api_key: str):
    embedder.delete_source(user_id, "profile")
    if profile_facts:
        embedder.store_chunks(user_id, ["\n".join(profile_facts)], "profile", provider, api_key)


# ─── Profile CRUD ─────────────────────────────────────────────────────────────

class ProfileUpdate(BaseModel):
    full_name: str | None = None
    phone: str | None = None
    location: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    resume_mode: Literal["auto_select", "fixed"] | None = None


@router.get("/")
async def get_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _get_profile_or_404(current_user.id, db)


@router.patch("/")
async def update_profile(
    body: ProfileUpdate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await _get_profile_or_404(current_user.id, db)
    for f, v in body.model_dump(exclude_none=True).items():
        setattr(profile, f, v)
    await db.commit()

    llm = await _get_llm_settings(current_user.id, db)
    creds = _resolve_embedding_creds(llm)
    if creds:
        facts = [
            f"Full Name: {profile.full_name}" if profile.full_name else "",
            f"Email: {current_user.email}" if current_user.email else "",
            f"Phone: {profile.phone}" if profile.phone else "",
            f"Location / City / Country of Residence: {profile.location}" if profile.location else "",
            f"LinkedIn: {profile.linkedin_url}" if profile.linkedin_url else "",
            f"GitHub: {profile.github_url}" if profile.github_url else "",
        ]
        facts = [x for x in facts if x]
        if facts:
            background_tasks.add_task(_embed_profile_bg, str(current_user.id), facts, creds[0], creds[1])
    return profile


# ─── Resume Upload ─────────────────────────────────────────────────────────────

@router.post("/resume")
async def upload_resume(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Upload a PDF resume.
    - Extracts plain text and saves to PostgreSQL immediately.
    - Parses structured fields (name, phone, location, skills, …) with regex.
    - Embeds chunks into ChromaDB in the background (requires LLM API key).
    Returns parsed_fields so the frontend can suggest auto-filling the profile.
    """
    if not (file.filename or "").endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Resume must be under 5 MB")

    try:
        raw_text = extract_text_from_pdf(content)
    except Exception:
        raise HTTPException(
            status_code=422,
            detail="Could not parse this PDF. Make sure it is a text-based PDF, not a scanned image.",
        )
    if len(raw_text) < 50:
        raise HTTPException(
            status_code=422,
            detail="Could not extract readable text from this PDF",
        )

    profile = await _get_profile_or_404(current_user.id, db)
    profile.resume_text = raw_text

    # Persist the original uploaded PDF so the user can view/download it anytime
    from pathlib import Path as _Path
    pdf_dir = _Path("uploads/resumes")
    pdf_dir.mkdir(parents=True, exist_ok=True)
    (pdf_dir / f"{current_user.id}.pdf").write_bytes(content)

    # Keep a default SavedResume entry in sync for ranking/multi-resume workflows
    existing_default_res = await db.execute(
        select(SavedResume).where(
            SavedResume.profile_id == profile.id,
            SavedResume.is_default == True,  # noqa: E712
        )
    )
    default_resume = existing_default_res.scalar_one_or_none()
    if default_resume is None:
        any_res = await db.execute(
            select(SavedResume).where(SavedResume.profile_id == profile.id).limit(1)
        )
        if any_res.scalar_one_or_none() is None:
            db.add(
                SavedResume(
                    profile_id=profile.id,
                    label="Default Resume",
                    target_role=None,
                    resume_text=raw_text,
                    is_default=True,
                )
            )
    else:
        default_resume.resume_text = raw_text

    await db.commit()

    # Structured parse (no LLM, instant)
    parsed = parse_resume(raw_text)
    suggestions: dict = {}
    if parsed.name and not profile.full_name:
        suggestions["full_name"] = parsed.name
    if parsed.phone and not profile.phone:
        suggestions["phone"] = parsed.phone
    if parsed.location and not profile.location:
        suggestions["location"] = parsed.location
    if parsed.linkedin_url and not profile.linkedin_url:
        suggestions["linkedin_url"] = parsed.linkedin_url
    if parsed.github_url and not profile.github_url:
        suggestions["github_url"] = parsed.github_url

    # Embed resume chunks (with server Gemini fallback if user key not set yet)
    import asyncio as _asyncio
    llm = await _get_llm_settings(current_user.id, db)
    embedding_status = "skipped — configure a LLM API key in Settings first"
    creds = _resolve_embedding_creds(llm)
    if creds:
        provider, api_key = creds
        chunks = chunk_text(raw_text)
        try:
            stored = await _asyncio.to_thread(
                _embed_resume_bg, str(current_user.id), chunks, provider, api_key
            )
            embedding_status = f"indexed ({stored} chunks via {provider})"
        except Exception as exc:
            embedding_status = f"failed ({type(exc).__name__}) — click Refresh resume index to retry"

    # Auto-set search config from resume (Gemini -> server fallback -> deterministic)
    generated_cfg = await generate_search_config_from_resume(raw_text, llm_settings=llm)
    cfg_result = await db.execute(
        select(JobSearchConfig).where(JobSearchConfig.user_id == current_user.id)
    )
    existing_cfg = cfg_result.scalar_one_or_none()
    if existing_cfg is None:
        existing_cfg = JobSearchConfig(
            user_id=current_user.id,
            keywords=generated_cfg.keywords,
            location=generated_cfg.location,
            experience_levels=generated_cfg.experience_levels,
            job_types=generated_cfg.job_types,
            enabled=False,
            auto_pilot_enabled=False,
            platforms=["linkedin"],
        )
        db.add(existing_cfg)
    else:
        existing_cfg.keywords = generated_cfg.keywords
        existing_cfg.location = generated_cfg.location
        existing_cfg.experience_levels = generated_cfg.experience_levels
        existing_cfg.job_types = generated_cfg.job_types
    await db.commit()

    return {
        "message": "Resume uploaded successfully",
        "characters_extracted": len(raw_text),
        "embedding_status": embedding_status,
        "parsed_fields": {
            "name": parsed.name,
            "email": parsed.email,
            "phone": parsed.phone,
            "location": parsed.location,
            "linkedin_url": parsed.linkedin_url,
            "github_url": parsed.github_url,
            "skills": parsed.skills,
            "years_of_experience": parsed.years_of_experience,
            "summary": parsed.summary,
        },
        "profile_suggestions": suggestions,
        "search_config": {
            "keywords": generated_cfg.keywords,
            "location": generated_cfg.location,
            "experience_levels": generated_cfg.experience_levels,
            "job_types": generated_cfg.job_types,
            "source": generated_cfg.source,
            "model_used": generated_cfg.model_used,
        },
    }


@router.get("/resume-pdf")
async def get_resume_pdf(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the user's uploaded PDF resume (or render a PDF from saved resume text)."""
    from pathlib import Path as _Path

    pdf_path = _Path("uploads/resumes") / f"{current_user.id}.pdf"
    if pdf_path.exists():
        return Response(
            content=pdf_path.read_bytes(),
            media_type="application/pdf",
            headers={"Content-Disposition": 'inline; filename="resume.pdf"'},
        )

    profile = await _get_profile_or_404(current_user.id, db)
    if not (profile.resume_text or "").strip():
        raise HTTPException(status_code=404, detail="No resume uploaded yet.")

    from app.worker.tasks import _text_to_pdf_bytes
    return Response(
        content=_text_to_pdf_bytes(profile.resume_text),
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="resume.pdf"'},
    )


@router.get("/overleaf-template")
async def get_overleaf_template(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the user's uploaded Overleaf .tex template metadata and source."""
    profile = await _get_profile_or_404(current_user.id, db)
    data = profile.structured_data or {}
    tex = data.get("overleaf_template") or ""
    return {
        "has_template": bool(tex.strip()),
        "filename": data.get("overleaf_filename") or None,
        "tex_source": tex,
    }


@router.post("/overleaf-template")
async def upload_overleaf_template(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Upload an Overleaf .tex resume template to preserve layout during tailoring."""
    from app.services.tex_pdf import tex_to_plain_text

    filename = file.filename or "resume.tex"
    if not filename.lower().endswith(".tex"):
        raise HTTPException(status_code=400, detail="Only .tex Overleaf template files are supported")

    raw_bytes = await file.read()
    if len(raw_bytes) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Template must be under 2 MB")

    try:
        tex_source = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        tex_source = raw_bytes.decode("latin-1", errors="replace")

    if "\\begin{document}" not in tex_source or "\\end{document}" not in tex_source:
        raise HTTPException(
            status_code=422,
            detail="Invalid LaTeX file: missing \\begin{document} ... \\end{document}",
        )

    plain = tex_to_plain_text(tex_source)
    if len(plain) < 50:
        raise HTTPException(status_code=422, detail="Could not extract readable resume text from .tex file")

    profile = await _get_profile_or_404(current_user.id, db)
    structured = dict(profile.structured_data or {})
    structured["overleaf_template"] = tex_source
    structured["overleaf_filename"] = filename
    profile.structured_data = structured
    if not (profile.resume_text or "").strip():
        profile.resume_text = plain
    await db.commit()

    return {
        "message": "Overleaf template uploaded",
        "filename": filename,
        "characters": len(tex_source),
        "plain_characters": len(plain),
    }


@router.delete("/overleaf-template", status_code=204)
async def delete_overleaf_template(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Remove the stored Overleaf .tex template."""
    profile = await _get_profile_or_404(current_user.id, db)
    structured = dict(profile.structured_data or {})
    structured.pop("overleaf_template", None)
    structured.pop("overleaf_filename", None)
    profile.structured_data = structured
    await db.commit()


@router.post("/resume/reindex")
async def reindex_resume(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Re-embed the already-uploaded resume text. Useful after changing LLM provider."""
    import asyncio as _asyncio
    profile = await _get_profile_or_404(current_user.id, db)
    if not profile.resume_text:
        raise HTTPException(status_code=400, detail="No resume uploaded yet")
    llm = await _get_llm_settings(current_user.id, db)
    creds = _resolve_embedding_creds(llm)
    if not creds:
        raise HTTPException(status_code=400, detail="Configure a LLM API key in Settings first")
    provider, api_key = creds
    chunks = chunk_text(profile.resume_text)
    stored = await _asyncio.to_thread(
        _embed_resume_bg, str(current_user.id), chunks, provider, api_key
    )
    return {"message": f"Indexed {stored} chunks via {provider}"}


# ─── Q&A Pairs ────────────────────────────────────────────────────────────────

class QAPairCreate(BaseModel):
    question: str
    answer: str
    category: str | None = None


class QAPairResponse(BaseModel):
    id: uuid.UUID
    question: str
    answer: str
    category: str | None
    needs_review: bool = False

    model_config = {"from_attributes": True}


@router.get("/qa", response_model=list[QAPairResponse])
async def list_qa_pairs(
    needs_review: bool | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await _get_profile_or_404(current_user.id, db)
    q = select(QAPair).where(QAPair.profile_id == profile.id)
    if needs_review is not None:
        q = q.where(QAPair.needs_review == needs_review)
    result = await db.execute(q)
    return result.scalars().all()


def _parse_uuid(raw_id: str, label: str = "ID") -> uuid.UUID:
    try:
        return uuid.UUID(raw_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid {label}")


async def _get_user_qa_or_404(qa_id: str, user_id: uuid.UUID, db: AsyncSession) -> QAPair:
    parsed_id = _parse_uuid(qa_id, "Q&A ID")
    profile = await _get_profile_or_404(user_id, db)
    result = await db.execute(
        select(QAPair).where(QAPair.id == parsed_id, QAPair.profile_id == profile.id)
    )
    qa = result.scalar_one_or_none()
    if not qa:
        raise HTTPException(status_code=404, detail="Q&A pair not found")
    return qa


@router.post("/qa/{qa_id}/approve", response_model=QAPairResponse)
async def approve_qa_pair(
    qa_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark an AI-generated QA pair as reviewed and trusted."""
    qa = await _get_user_qa_or_404(qa_id, current_user.id, db)
    qa.needs_review = False
    await db.commit()
    await db.refresh(qa)

    llm = await _get_llm_settings(current_user.id, db)
    if llm and llm.provider in {"gemini", "openai"} and llm.encrypted_api_key:
        api_key = decrypt(llm.encrypted_api_key)
        background_tasks.add_task(
            _embed_qa_bg,
            str(current_user.id), str(qa.id),
            qa.question, qa.answer,
            llm.provider, api_key,
        )
    return qa


def _normalize(text: str) -> str:
    """Lowercase and strip punctuation/extra spaces for comparison."""
    import re
    return re.sub(r"[^a-z0-9\s]", "", text.lower()).strip()


def _fuzzy_similarity(a: str, b: str) -> float:
    """SequenceMatcher ratio between two normalized strings (0–1)."""
    from difflib import SequenceMatcher
    return SequenceMatcher(None, _normalize(a), _normalize(b)).ratio()


async def _find_duplicate_qa(
    profile_id, question: str, db: AsyncSession, exclude_id: str | None = None
) -> "QAPair | None":
    """
    Return an existing QA pair that means the same thing as `question`, using
    Canonical Field Intent + semantic token overlap + string similarity.
    """
    result = await db.execute(select(QAPair).where(QAPair.profile_id == profile_id))
    existing = [p for p in result.scalars().all() if not (exclude_id and str(p.id) == exclude_id)]

    matched = find_matching_qa(question, existing)
    if matched is not None:
        return matched

    best_score = 0.0
    best_pair: QAPair | None = None
    for pair in existing:
        score = _fuzzy_similarity(question, pair.question)
        if score > best_score:
            best_score = score
            best_pair = pair

    if best_score >= 0.82:
        return best_pair
    return None


@router.post("/qa", response_model=QAPairResponse, status_code=201)
async def add_qa_pair(
    body: QAPairCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await _get_profile_or_404(current_user.id, db)

    # Duplicate check — update the existing pair instead of creating a new one
    duplicate = await _find_duplicate_qa(profile.id, body.question, db)
    if duplicate:
        duplicate.answer = body.answer
        if body.category:
            duplicate.category = body.category
        duplicate.needs_review = False
        await db.commit()
        await db.refresh(duplicate)

        llm = await _get_llm_settings(current_user.id, db)
        creds = _resolve_embedding_creds(llm)
        if creds:
            background_tasks.add_task(
                _embed_qa_bg,
                str(current_user.id), str(duplicate.id),
                duplicate.question, duplicate.answer,
                creds[0], creds[1],
            )
        # Return 200 with a hint header so the frontend knows it was merged
        from fastapi.responses import JSONResponse
        return JSONResponse(
            status_code=200,
            content={
                "id": str(duplicate.id),
                "question": duplicate.question,
                "answer": duplicate.answer,
                "category": duplicate.category,
                "needs_review": duplicate.needs_review,
                "_merged": True,
            },
        )

    qa = QAPair(
        profile_id=profile.id,
        question=body.question,
        answer=body.answer,
        category=body.category,
    )
    db.add(qa)
    await db.commit()
    await db.refresh(qa)

    llm = await _get_llm_settings(current_user.id, db)
    creds = _resolve_embedding_creds(llm)
    if creds:
        background_tasks.add_task(
            _embed_qa_bg,
            str(current_user.id), str(qa.id),
            body.question, body.answer,
            creds[0], creds[1],
        )
    return qa


class QAPairUpdate(BaseModel):
    question: str | None = None
    answer: str | None = None
    category: str | None = None


@router.patch("/qa/{qa_id}", response_model=QAPairResponse)
async def update_qa_pair(
    qa_id: str,
    body: QAPairUpdate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    qa = await _get_user_qa_or_404(qa_id, current_user.id, db)
    if body.question is not None:
        qa.question = body.question
    if body.answer is not None:
        qa.answer = body.answer
    if body.category is not None:
        qa.category = body.category
    await db.commit()
    await db.refresh(qa)

    # Re-embed with updated content if LLM is configured
    llm = await _get_llm_settings(current_user.id, db)
    if llm and llm.provider in {"gemini", "openai"} and llm.encrypted_api_key:
        api_key = decrypt(llm.encrypted_api_key)
        embedder.delete_source(str(current_user.id), f"qa_{qa_id}")
        background_tasks.add_task(
            _embed_qa_bg,
            str(current_user.id), str(qa.id),
            qa.question, qa.answer,
            llm.provider, api_key,
        )
    return qa


@router.delete("/qa/{qa_id}", status_code=204)
async def delete_qa_pair(
    qa_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    qa = await _get_user_qa_or_404(qa_id, current_user.id, db)
    await db.delete(qa)
    await db.commit()
    embedder.delete_source(str(current_user.id), f"qa_{qa_id}")


# ─── RAG source management ────────────────────────────────────────────────────

@router.get("/rag/sources")
async def list_rag_sources(
    current_user: User = Depends(get_current_user),
):
    """Return {source_name: chunk_count} for everything in the user's knowledge base."""
    sources = embedder.list_sources(str(current_user.id))
    total = sum(sources.values())
    return {"sources": sources, "total_chunks": total}


@router.delete("/rag/sources/{source_name}", status_code=204)
async def delete_rag_source(
    source_name: str,
    current_user: User = Depends(get_current_user),
):
    """Delete all chunks for a specific source (e.g. 'resume' or 'qa_<id>')."""
    embedder.delete_source(str(current_user.id), source_name)


class DeleteAllRAGRequest(BaseModel):
    password: str


@router.delete("/rag", status_code=204)
async def delete_all_rag(
    body: DeleteAllRAGRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Delete ALL embeddings for this user.
    Requires the user's current password to prevent accidental or malicious wipes.
    This only removes vectors from ChromaDB — PostgreSQL data (resume text, Q&A) is untouched.
    """
    if not verify_password(body.password, current_user.hashed_password):
        raise HTTPException(status_code=403, detail="Incorrect password")
    embedder.delete_all(str(current_user.id))


# ─── RAG search / stats ───────────────────────────────────────────────────────

@router.get("/rag/search")
async def search_rag(
    q: str,
    top_k: int = 5,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Debug: query the knowledge base and see which chunks match."""
    llm = await _get_llm_settings(current_user.id, db)
    if not llm or llm.provider not in {"gemini", "openai"}:
        raise HTTPException(
            status_code=400,
            detail="Configure a Gemini or OpenAI API key in Settings first",
        )
    api_key = decrypt(llm.encrypted_api_key)
    stats = embedder.get_collection_stats(str(current_user.id))
    if stats["total_chunks"] == 0:
        return {"query": q, "results": [], "note": "Knowledge base is empty — upload your resume first"}

    results = retriever.retrieve(
        user_id=str(current_user.id),
        query=q,
        provider=llm.provider,
        api_key=api_key,
        top_k=top_k,
    )
    return {"query": q, "total_chunks_in_kb": stats["total_chunks"], "results": results}


@router.get("/rag/stats")
async def rag_stats(current_user: User = Depends(get_current_user)):
    return embedder.get_collection_stats(str(current_user.id))


# ─── Saved Resumes (role-specific resume library + internal ranking) ──────────

class SavedResumeCreate(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    target_role: str | None = Field(default=None, max_length=120)
    resume_text: str = Field(min_length=50)
    is_default: bool = False


class SavedResumeUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=120)
    target_role: str | None = Field(default=None, max_length=120)
    resume_text: str | None = Field(default=None, min_length=50)
    is_default: bool | None = None


class SavedResumeOut(BaseModel):
    id: str
    label: str
    target_role: str | None
    resume_text: str
    is_default: bool
    char_count: int


class RankPreviewRequest(BaseModel):
    job_title: str | None = None
    job_description: str | None = None


def _to_saved_resume_out(r: SavedResume) -> SavedResumeOut:
    return SavedResumeOut(
        id=str(r.id),
        label=r.label,
        target_role=r.target_role,
        resume_text=r.resume_text,
        is_default=r.is_default,
        char_count=len(r.resume_text or ""),
    )


async def _clear_other_defaults(profile_id: uuid.UUID, db: AsyncSession) -> None:
    await db.execute(
        update(SavedResume)
        .where(SavedResume.profile_id == profile_id)
        .values(is_default=False)
    )


@router.get("/resumes", response_model=list[SavedResumeOut])
async def list_saved_resumes(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await _get_profile_or_404(current_user.id, db)
    res = await db.execute(
        select(SavedResume)
        .where(SavedResume.profile_id == profile.id)
        .order_by(SavedResume.is_default.desc(), SavedResume.created_at.asc())
    )
    return [_to_saved_resume_out(r) for r in res.scalars().all()]


@router.post("/resumes", response_model=SavedResumeOut, status_code=201)
async def create_saved_resume(
    body: SavedResumeCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await _get_profile_or_404(current_user.id, db)
    existing_res = await db.execute(
        select(SavedResume).where(SavedResume.profile_id == profile.id).limit(1)
    )
    make_default = body.is_default or existing_res.scalar_one_or_none() is None
    if make_default:
        await _clear_other_defaults(profile.id, db)
        profile.resume_text = body.resume_text.strip()

    item = SavedResume(
        profile_id=profile.id,
        label=body.label.strip(),
        target_role=body.target_role.strip() if body.target_role else None,
        resume_text=body.resume_text.strip(),
        is_default=make_default,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)

    from pathlib import Path as _Path
    pdf_dir = _Path("uploads/resumes")
    pdf_dir.mkdir(parents=True, exist_ok=True)
    (pdf_dir / f"saved_{item.id}.pdf").write_bytes(content)

    return _to_saved_resume_out(item)


@router.get("/resumes/{resume_id}/pdf")
async def get_saved_resume_pdf(
    resume_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the PDF for a specific SavedResume (or render from its text)."""
    from pathlib import Path as _Path

    try:
        rid = uuid.UUID(resume_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid resume ID")

    profile = await _get_profile_or_404(current_user.id, db)
    res = await db.execute(
        select(SavedResume).where(SavedResume.id == rid, SavedResume.profile_id == profile.id)
    )
    item = res.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Saved resume not found")

    pdf_path = _Path("uploads/resumes") / f"saved_{item.id}.pdf"
    if pdf_path.exists():
        return Response(
            content=pdf_path.read_bytes(),
            media_type="application/pdf",
            headers={"Content-Disposition": 'inline; filename="resume.pdf"'},
        )

    from app.worker.tasks import _text_to_pdf_bytes
    return Response(
        content=_text_to_pdf_bytes(item.resume_text or ""),
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="resume.pdf"'},
    )


@router.post("/resumes/upload", response_model=SavedResumeOut, status_code=201)
async def upload_saved_resume_pdf(
    label: str = Form(...),
    target_role: str | None = Form(default=None),
    is_default: bool = Form(default=False),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Resume must be under 5 MB")

    try:
        raw_text = extract_text_from_pdf(content)
    except Exception:
        raise HTTPException(
            status_code=422,
            detail="Could not parse this PDF. Make sure it is a text-based PDF, not a scanned image.",
        )
    if len(raw_text) < 50:
        raise HTTPException(status_code=422, detail="Could not extract readable text from this PDF")

    profile = await _get_profile_or_404(current_user.id, db)
    existing_res = await db.execute(
        select(SavedResume).where(SavedResume.profile_id == profile.id).limit(1)
    )
    make_default = is_default or existing_res.scalar_one_or_none() is None
    if make_default:
        await _clear_other_defaults(profile.id, db)
        profile.resume_text = raw_text

    item = SavedResume(
        profile_id=profile.id,
        label=label.strip(),
        target_role=target_role.strip() if target_role else None,
        resume_text=raw_text,
        is_default=make_default,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)

    from pathlib import Path as _Path
    pdf_dir = _Path("uploads/resumes")
    pdf_dir.mkdir(parents=True, exist_ok=True)
    (pdf_dir / f"saved_{item.id}.pdf").write_bytes(content)

    return _to_saved_resume_out(item)


@router.get("/resumes/{resume_id}/pdf")
async def get_saved_resume_pdf(
    resume_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the PDF for a specific SavedResume (or render from its text)."""
    from pathlib import Path as _Path

    try:
        rid = uuid.UUID(resume_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid resume ID")

    profile = await _get_profile_or_404(current_user.id, db)
    res = await db.execute(
        select(SavedResume).where(SavedResume.id == rid, SavedResume.profile_id == profile.id)
    )
    item = res.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Saved resume not found")

    pdf_path = _Path("uploads/resumes") / f"saved_{item.id}.pdf"
    if pdf_path.exists():
        return Response(
            content=pdf_path.read_bytes(),
            media_type="application/pdf",
            headers={"Content-Disposition": 'inline; filename="resume.pdf"'},
        )

    from app.worker.tasks import _text_to_pdf_bytes
    return Response(
        content=_text_to_pdf_bytes(item.resume_text or ""),
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="resume.pdf"'},
    )


@router.patch("/resumes/{resume_id}", response_model=SavedResumeOut)
async def update_saved_resume(
    resume_id: uuid.UUID,
    body: SavedResumeUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await _get_profile_or_404(current_user.id, db)
    res = await db.execute(
        select(SavedResume).where(SavedResume.id == resume_id, SavedResume.profile_id == profile.id)
    )
    item = res.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Saved resume not found")

    if body.is_default is True:
        await _clear_other_defaults(profile.id, db)
        item.is_default = True
    elif body.is_default is False:
        item.is_default = False

    if body.label is not None:
        item.label = body.label.strip()
    if body.target_role is not None:
        item.target_role = body.target_role.strip() or None
    if body.resume_text is not None:
        item.resume_text = body.resume_text.strip()

    if item.is_default:
        profile.resume_text = item.resume_text

    await db.commit()
    await db.refresh(item)
    return _to_saved_resume_out(item)


@router.delete("/resumes/{resume_id}", status_code=204)
async def delete_saved_resume(
    resume_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await _get_profile_or_404(current_user.id, db)
    res = await db.execute(
        select(SavedResume).where(SavedResume.id == resume_id, SavedResume.profile_id == profile.id)
    )
    item = res.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Saved resume not found")

    was_default = item.is_default
    await db.delete(item)
    await db.flush()

    if was_default:
        next_res = await db.execute(
            select(SavedResume)
            .where(SavedResume.profile_id == profile.id)
            .order_by(SavedResume.created_at.asc())
            .limit(1)
        )
        next_item = next_res.scalar_one_or_none()
        if next_item:
            next_item.is_default = True
            profile.resume_text = next_item.resume_text

    await db.commit()


@router.post("/resumes/rank")
async def preview_resume_ranking(
    body: RankPreviewRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Preview which saved resume is selected for a given job title/description."""
    profile = await _get_profile_or_404(current_user.id, db)
    res = await db.execute(
        select(SavedResume)
        .where(SavedResume.profile_id == profile.id)
        .order_by(SavedResume.is_default.desc(), SavedResume.created_at.asc())
    )
    saved = list(res.scalars().all())
    selection = rank_resumes_for_job(
        saved,
        job_title=body.job_title,
        job_description=body.job_description,
        mode=profile.resume_mode,
    )
    return {
        "mode": selection.mode,
        "selected_resume_id": str(selection.selected.id) if selection.selected else None,
        "selected_resume_label": selection.selected.label if selection.selected else None,
        "reason": selection.reason,
        "ranked": [
            {
                "id": str(item.resume.id),
                "label": item.resume.label,
                "target_role": item.resume.target_role,
                "is_default": item.resume.is_default,
                "score": item.score,
                "ats_score": item.ats_score,
                "role_bonus": item.role_bonus,
                "matched_keywords": item.matched_keywords,
                "reason": item.reason,
            }
            for item in selection.ranked
        ],
    }
