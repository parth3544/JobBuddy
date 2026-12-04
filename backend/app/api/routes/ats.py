"""
Public ATS Score Check routes — stateless, deterministic, and login-free.

Why no authentication?
  - Allows prospective users and visitors to run an ATS Score Check on their
    resume immediately without creating an account or storing personal data.
  - Protected against abuse via slowapi IP rate limiting (20/minute) and strict
    file/text size bounds.
"""
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from app.config import settings
from app.limiter import limiter
from app.services.ats_scorer import enrich_with_gemini, inspect_pdf, score_resume

router = APIRouter()

MAX_PDF_BYTES = 5 * 1024 * 1024
MIN_RESUME_CHARS = 50
MAX_RESUME_CHARS = 50_000
MAX_JD_CHARS = 25_000


class ATSPillarResponse(BaseModel):
    key: str
    label: str
    score: int
    max_score: int
    weight: float
    status: str
    findings: list[str]


class ATSRecommendationResponse(BaseModel):
    priority: str
    category: str
    message: str
    source: str = "rule"


class ATSParsedSummaryResponse(BaseModel):
    name: str | None
    email: str | None
    phone: str | None
    location: str | None
    linkedin_url: str | None
    github_url: str | None
    years_of_experience: int | None
    detected_skills: list[str]
    detected_sections: list[str]
    word_count: int
    page_count: int | None


class ATSCheckResponse(BaseModel):
    overall_score: int
    grade: str
    mode: str
    pillars: list[ATSPillarResponse]
    matched_keywords: list[str]
    missing_keywords: list[str]
    recommendations: list[ATSRecommendationResponse]
    parsed_summary: ATSParsedSummaryResponse


@router.post("/check", response_model=ATSCheckResponse)
@limiter.limit("20/minute")
async def check_ats_score(
    request: Request,
    file: UploadFile | None = File(default=None),
    resume_text: str | None = Form(default=None),
    job_description: str | None = Form(default=None),
):
    """
    Evaluate a resume (PDF upload or pasted plain text) against an optional
    job description. No login required; nothing is persisted.
    """
    page_count: int | None = None
    pdf_warnings: list[str] = []

    if file is not None and (file.filename or "").strip():
        filename = (file.filename or "").lower()
        if not filename.endswith(".pdf"):
            raise HTTPException(status_code=400, detail="Only PDF files are supported")

        content = await file.read()
        if len(content) > MAX_PDF_BYTES:
            raise HTTPException(status_code=400, detail="Resume must be under 5 MB")

        try:
            inspection = inspect_pdf(content)
        except Exception:
            raise HTTPException(
                status_code=422,
                detail="Could not parse this PDF. Make sure it is a text-based PDF, not a scanned image.",
            )

        extracted_text = inspection.text
        page_count = inspection.page_count
        pdf_warnings = inspection.warnings
        if len(extracted_text) < MIN_RESUME_CHARS:
            raise HTTPException(
                status_code=422,
                detail="Could not extract readable text from this PDF",
            )
    elif resume_text is not None and resume_text.strip():
        extracted_text = resume_text.strip()
        if len(extracted_text) < MIN_RESUME_CHARS:
            raise HTTPException(
                status_code=422,
                detail=f"Resume text must be at least {MIN_RESUME_CHARS} characters",
            )
        if len(extracted_text) > MAX_RESUME_CHARS:
            raise HTTPException(
                status_code=400,
                detail=f"Resume text must be under {MAX_RESUME_CHARS:,} characters",
            )
    else:
        raise HTTPException(
            status_code=422,
            detail="Provide a PDF resume or paste your resume text",
        )

    clean_jd = job_description.strip() if job_description else None
    if clean_jd and len(clean_jd) > MAX_JD_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Job description must be under {MAX_JD_CHARS:,} characters",
        )

    result = score_resume(
        extracted_text,
        clean_jd,
        page_count=page_count,
        pdf_warnings=pdf_warnings,
    )
    if settings.get_gemini_api_keys():
        result = await enrich_with_gemini(result, extracted_text, clean_jd or "")
    return ATSCheckResponse(**result.to_dict())
