"""
Unit tests for gmail_drafts.py (HR email extraction, draft generation fallback, Gmail Drafts API).
"""
import asyncio
import base64
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.gmail_drafts import (
    build_gmail_auth_url,
    create_gmail_draft,
    extract_hr_email,
    generate_hr_email_draft,
)


def test_extract_hr_email_prefers_recruiting_addresses_and_skips_noreply():
    text = "Do not reply to noreply@example.com. Send CV to careers@acmestartup.io or info@acmestartup.io."
    assert extract_hr_email(text) == "careers@acmestartup.io"


def test_build_gmail_auth_url_requests_compose_scope_only():
    url = build_gmail_auth_url("state-123")
    assert "gmail.compose" in url
    assert "gmail.send" not in url
    assert "state=state-123" in url


def test_generate_hr_email_draft_fallback_uses_role_company_and_skills(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "gemini_api_keys", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")

    subject, body = asyncio.run(
        generate_hr_email_draft(
            job_title="Backend Engineer",
            company_name="AcmeAI",
            job_description="Python & FastAPI role",
            resume_text="Experienced Python developer",
            user_name="Parth",
            skills=["Python", "FastAPI", "PostgreSQL"],
        )
    )
    assert "Backend Engineer" in subject
    assert "AcmeAI" in subject
    assert "Python" in body
    assert "Parth" in body


def test_create_gmail_draft_posts_base64_rfc2822_message():
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {"id": "draft-xyz"}

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)

    with patch("app.services.gmail_drafts.httpx.AsyncClient", return_value=mock_client):
        res = asyncio.run(
            create_gmail_draft(
                "tok-123",
                to_email="hr@acme.io",
                subject="Hello HR",
                body="Interested in role.",
            )
        )

    assert res["id"] == "draft-xyz"
    posted_json = mock_client.__aenter__.return_value.post.call_args.kwargs["json"]
    decoded = base64.urlsafe_b64decode(posted_json["message"]["raw"]).decode("utf-8")
    assert "To: hr@acme.io" in decoded
    assert "Subject: Hello HR" in decoded
    assert "Interested in role." in decoded
