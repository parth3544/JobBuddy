"""
Gmail OAuth & HR Email Draft service.

Scope policy:
  Requests ONLY `https://www.googleapis.com/auth/gmail.compose` (+ `openid email`)
  so JobBuddy can save drafts into the user's Gmail Drafts folder without reading
  their inbox or auto-sending emails.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from email.message import EmailMessage
from urllib.parse import urlencode

import httpx

from app.config import settings

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
GMAIL_DRAFTS_URL = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
GMAIL_SCOPES = "https://www.googleapis.com/auth/gmail.compose openid email"

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_HR_PREFIXES = ("hr@", "careers@", "jobs@", "talent@", "recruiting@", "hiring@", "people@")


def is_gmail_oauth_configured() -> bool:
    return bool(settings.google_client_id.strip() and settings.google_client_secret.strip())


def extract_hr_email(text: str | None) -> str | None:
    """Extract the most likely recruiter/HR email from job description text."""
    if not text:
        return None
    candidates = [
        e for e in _EMAIL_RE.findall(text)
        if not any(bad in e.lower() for bad in ("noreply", "no-reply", "donotreply", "example.com", "sentry.io"))
    ]
    if not candidates:
        return None
    for email in candidates:
        if email.lower().startswith(_HR_PREFIXES):
            return email
    return candidates[0]


def build_gmail_auth_url(state: str) -> str:
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": GMAIL_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


async def exchange_code_for_tokens(code: str) -> dict:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        resp.raise_for_status()
        data = resp.json()

    expires_in = int(data.get("expires_in", 3600))
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token", ""),
        "expires_at": int(time.time()) + expires_in - 60,
    }


async def refresh_access_token(refresh_token: str) -> dict:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "grant_type": "refresh_token",
            },
        )
        resp.raise_for_status()
        data = resp.json()

    expires_in = int(data.get("expires_in", 3600))
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token") or refresh_token,
        "expires_at": int(time.time()) + expires_in - 60,
    }


async def fetch_google_user_email(access_token: str) -> str | None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.status_code != 200:
            return None
        return resp.json().get("email")


async def create_gmail_draft(
    access_token: str,
    *,
    to_email: str,
    subject: str,
    body: str,
) -> dict:
    """Create a draft in the user's Gmail Drafts folder (never sends)."""
    msg = EmailMessage()
    if to_email.strip():
        msg["To"] = to_email.strip()
    msg["Subject"] = subject.strip()
    msg.set_content(body.strip())

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GMAIL_DRAFTS_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={"message": {"raw": raw}},
        )
        resp.raise_for_status()
        return resp.json()


def _fallback_hr_draft(
    job_title: str,
    company_name: str,
    user_name: str,
    skills: list[str],
) -> tuple[str, str]:
    role = job_title or "Software Developer"
    company = company_name or "your team"
    name = user_name or "Candidate"
    top_skills = ", ".join(skills[:5]) if skills else "software engineering and backend/frontend development"
    subject = f"Application for {role} at {company} — {name}".strip(" —")
    body = (
        f"Hi {company} Hiring Team,\n\n"
        f"I recently came across the {role} opening at {company} and wanted to reach out directly. "
        f"My background includes hands-on experience with {top_skills}, and I'd love to contribute to your team.\n\n"
        f"I've attached/linked my details below and would welcome a brief conversation if my profile aligns with what you're looking for.\n\n"
        f"Best regards,\n{name}"
    )
    return subject, body


async def generate_hr_email_draft(
    *,
    job_title: str,
    company_name: str,
    job_description: str,
    resume_text: str,
    user_name: str,
    skills: list[str],
) -> tuple[str, str]:
    """
    Generate a concise, tailored HR outreach email subject & body.
    Uses server-side Gemini key rotation if configured; otherwise falls back cleanly
    to a structured deterministic template.
    """
    keys = settings.get_gemini_api_keys()
    if not keys:
        return _fallback_hr_draft(job_title, company_name, user_name, skills)

    from app.agent.llm_client import run_with_key_rotation
    from app.services.ats_scorer import _ordered_keys_round_robin

    prompt = (
        "Write a concise, genuine, high-signal cold outreach email to an HR/recruiter for a job opening.\n"
        "Keep the body under 140 words, specific to the candidate's real skills/experience and the role.\n"
        'Return ONLY JSON: {"subject": "...", "body": "..."}\n\n'
        f"CANDIDATE NAME: {user_name or 'Candidate'}\n"
        f"ROLE: {job_title or 'Software Developer'}\n"
        f"COMPANY: {company_name or 'Company'}\n"
        f"KEY SKILLS: {', '.join(skills[:10])}\n"
        f"RESUME EXCERPT:\n{(resume_text or '')[:3000]}\n\n"
        f"JOB DESCRIPTION:\n{(job_description or '')[:2000]}"
    )

    async def _call(api_key: str) -> str:
        from google import genai
        client = genai.Client(api_key=api_key)
        resp = await asyncio.to_thread(
            client.models.generate_content,
            model=settings.gemini_model or "gemini-2.5-flash",
            contents=prompt,
        )
        return resp.text or ""

    try:
        raw = await run_with_key_rotation(_ordered_keys_round_robin(keys), _call)
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
        data = json.loads(cleaned)
        subj = str(data.get("subject", "")).strip()
        body = str(data.get("body", "")).strip()
        if subj and body:
            return subj, body
    except Exception:
        pass

    return _fallback_hr_draft(job_title, company_name, user_name, skills)
