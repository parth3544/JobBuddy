"""
Gmail OAuth & HR Email Draft routes.

Connects user's Gmail with `gmail.compose` scope only and saves generated
HR outreach emails directly into their Gmail Drafts folder (never auto-sends).
"""
import json
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from jose import jwt, JWTError
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.config import settings
from app.database import get_db
from app.models.job_search import QueuedJob
from app.models.profile import LLMSettings, UserProfile
from app.models.user import User
from app.services.crypto import decrypt, encrypt
from app.services.gmail_drafts import (
    build_gmail_auth_url,
    create_gmail_draft,
    exchange_code_for_tokens,
    extract_hr_email,
    fetch_google_user_email,
    generate_hr_email_draft,
    is_gmail_oauth_configured,
    refresh_access_token,
)

router = APIRouter()


class GenerateDraftRequest(BaseModel):
    job_id: str | None = None
    job_title: str = ""
    company_name: str = ""
    job_description: str = ""


class SaveDraftRequest(BaseModel):
    to_email: str = ""
    subject: str
    body: str


def _sign_state(user_id: str) -> str:
    return jwt.encode(
        {"sub": user_id, "purpose": "gmail_oauth", "exp": int(time.time()) + 600},
        settings.secret_key,
        algorithm=settings.algorithm,
    )


def _verify_state(state: str) -> str:
    try:
        payload = jwt.decode(state, settings.secret_key, algorithms=[settings.algorithm])
        if payload.get("purpose") != "gmail_oauth":
            raise ValueError("Invalid purpose")
        return str(payload["sub"])
    except (JWTError, ValueError, KeyError):
        raise HTTPException(status_code=400, detail="Invalid or expired Gmail OAuth state")


@router.get("/status")
async def gmail_status(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    llm = res.scalar_one_or_none()
    connected = bool(llm and llm.encrypted_gmail_token)
    return {
        "connected": connected,
        "email": llm.gmail_email if connected and llm else None,
        "oauth_configured": is_gmail_oauth_configured(),
    }


@router.get("/auth-url")
async def gmail_auth_url(current_user: User = Depends(get_current_user)):
    if not is_gmail_oauth_configured():
        raise HTTPException(
            status_code=503,
            detail="Google OAuth is not configured on this server (set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET).",
        )
    state = _sign_state(str(current_user.id))
    return {"auth_url": build_gmail_auth_url(state)}


@router.get("/callback")
async def gmail_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    if not is_gmail_oauth_configured():
        raise HTTPException(status_code=503, detail="Google OAuth not configured")
    user_id = uuid.UUID(_verify_state(state))
    tokens = await exchange_code_for_tokens(code)
    email = await fetch_google_user_email(tokens["access_token"])

    res = await db.execute(select(LLMSettings).where(LLMSettings.user_id == user_id))
    llm = res.scalar_one_or_none()
    enc = encrypt(json.dumps(tokens))
    if llm:
        llm.encrypted_gmail_token = enc
        llm.gmail_email = email
    else:
        llm = LLMSettings(
            user_id=user_id,
            provider="gemini",
            encrypted_api_key="",
            encrypted_gmail_token=enc,
            gmail_email=email,
        )
        db.add(llm)
    await db.commit()
    return RedirectResponse(f"{settings.frontend_url.rstrip('/')}/settings?tab=keys&gmail=connected")


@router.delete("/disconnect")
async def gmail_disconnect(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    llm = res.scalar_one_or_none()
    if llm:
        llm.encrypted_gmail_token = None
        llm.gmail_email = None
        await db.commit()
    return {"disconnected": True}


@router.post("/draft/generate")
async def generate_draft(
    body: GenerateDraftRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    job_title = body.job_title
    company_name = body.company_name
    job_desc = body.job_description

    if body.job_id:
        try:
            jid = uuid.UUID(body.job_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid job ID")
        jres = await db.execute(
            select(QueuedJob).where(QueuedJob.id == jid, QueuedJob.user_id == current_user.id)
        )
        job = jres.scalar_one_or_none()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        job_title = job.job_title or job_title
        company_name = job.company_name or company_name
        job_desc = job.description or job.description_snippet or job_desc

    pres = await db.execute(select(UserProfile).where(UserProfile.user_id == current_user.id))
    profile = pres.scalar_one_or_none()
    skills = (profile.structured_data or {}).get("skills", []) if profile else []
    user_name = (profile.full_name if profile and profile.full_name else current_user.email.split("@")[0])

    subject, email_body = await generate_hr_email_draft(
        job_title=job_title,
        company_name=company_name,
        job_description=job_desc,
        resume_text=profile.resume_text if profile else "",
        user_name=user_name,
        skills=skills if isinstance(skills, list) else [],
    )
    suggested_to = extract_hr_email(job_desc) or ""

    return {
        "to_email": suggested_to,
        "subject": subject,
        "body": email_body,
    }


@router.post("/draft/save")
async def save_draft_to_gmail(
    body: SaveDraftRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    llm = res.scalar_one_or_none()
    if not llm or not llm.encrypted_gmail_token:
        raise HTTPException(status_code=400, detail="Connect your Gmail account in Settings first.")

    tokens = json.loads(decrypt(llm.encrypted_gmail_token))
    access_token = tokens.get("access_token", "")
    import httpx

    try:
        if int(tokens.get("expires_at", 0)) <= int(time.time()):
            refresh_tok = tokens.get("refresh_token", "")
            if not refresh_tok:
                raise HTTPException(status_code=401, detail="Gmail session expired. Please reconnect Gmail in Settings.")
            tokens = await refresh_access_token(refresh_tok)
            access_token = tokens["access_token"]
            llm.encrypted_gmail_token = encrypt(json.dumps(tokens))
            await db.commit()

        created = await create_gmail_draft(
            access_token,
            to_email=body.to_email,
            subject=body.subject,
            body=body.body,
        )
    except httpx.HTTPStatusError as exc:
        detail_msg = ""
        try:
            detail_msg = exc.response.json().get("error", {}).get("message", "")
        except Exception:
            detail_msg = exc.response.text[:200]
        status_code = exc.response.status_code
        if status_code == 403:
            if "not been used in project" in detail_msg or "disabled" in detail_msg.lower():
                raise HTTPException(
                    status_code=403,
                    detail="Gmail API is not enabled in your Google Cloud project. Enable 'Gmail API' in Google Cloud Console → APIs & Services → Library.",
                )
            raise HTTPException(
                status_code=403,
                detail=f"Gmail permission denied: {detail_msg or 'insufficient scope'}. Disconnect & reconnect Gmail in Settings and allow draft access.",
            )
        if status_code == 401:
            raise HTTPException(status_code=401, detail="Gmail authorization expired. Please reconnect Gmail in Settings.")
        raise HTTPException(status_code=502, detail=f"Gmail API error ({status_code}): {detail_msg or 'request failed'}")
    return {
        "draft_id": created.get("id"),
        "gmail_email": llm.gmail_email,
        "message": "Saved to your Gmail Drafts!",
    }
