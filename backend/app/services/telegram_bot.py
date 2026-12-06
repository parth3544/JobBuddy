"""
Lightweight, zero-polling Telegram Bot service (pure httpx + Webhooks).

Designed for 512 MB hosts (e.g. Render free tier):
  - No background polling threads or extra worker processes (0 MB idle overhead).
  - Pushes newly queued jobs with inline [Auto-Apply] [Skip] [Open] buttons.
  - Handles interactive chat, /jobs, /status, /search, and button callbacks via webhook.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

_API_BASE = "https://api.telegram.org"


def telegram_webhook_secret(user_id: str) -> str:
    """Deterministic per-user webhook path token derived from SECRET_KEY."""
    return hmac.new(
        settings.secret_key.encode("utf-8"),
        f"tg:{user_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]


def resolve_public_base_url(fallback: str = "") -> str:
    """Return HTTPS public base URL (Render sets RENDER_EXTERNAL_URL automatically)."""
    raw = (
        os.environ.get("PUBLIC_BASE_URL")
        or os.environ.get("RENDER_EXTERNAL_URL")
        or fallback
        or ""
    ).strip().rstrip("/")
    return raw if raw.startswith("https://") else ""


def format_job_card(job) -> tuple[str, dict]:
    """Build concise Telegram message text + inline keyboard for a QueuedJob."""
    title = (getattr(job, "job_title", None) or "Untitled Role").strip()
    company = (getattr(job, "company_name", None) or "Company").strip()
    loc = (getattr(job, "location", None) or "Location not listed").strip()
    src = (getattr(job, "source", None) or "job").strip()
    salary = (getattr(job, "salary_text", None) or "").strip()
    score = getattr(job, "match_score", None)

    lines = [
        f"💼 *{ _esc_md(title) }*",
        f"🏢 { _esc_md(company) } · 📍 { _esc_md(loc) }",
        f"🔎 Source: `{src}`" + (f" · ⭐ Match: {score}/5" if score else ""),
    ]
    if salary:
        lines.append(f"💰 { _esc_md(salary) }")

    buttons = [
        [
            {"text": "🚀 Auto-Apply", "callback_data": f"apply:{job.id}"},
            {"text": "⏭️ Skip", "callback_data": f"skip:{job.id}"},
        ]
    ]
    job_url = getattr(job, "job_url", None) or ""
    if job_url.startswith("http"):
        buttons[0].append({"text": "🔗 Open", "url": job_url})

    return "\n".join(lines), {"inline_keyboard": buttons}


def _esc_md(text: str) -> str:
    """Escape Telegram legacy Markdown special chars."""
    for ch in ("*", "_", "`", "["):
        text = text.replace(ch, f"\\{ch}")
    return text


def send_telegram_message_sync(
    bot_token: str,
    chat_id: str,
    text: str,
    reply_markup: dict | None = None,
    parse_mode: str | None = "Markdown",
) -> bool:
    payload: dict = {"chat_id": chat_id, "text": text[:4000]}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        r = httpx.post(f"{_API_BASE}/bot{bot_token}/sendMessage", json=payload, timeout=6.0)
        return r.status_code == 200
    except Exception as exc:
        logger.debug("Telegram send sync failed: %s", exc)
        return False


async def send_telegram_message_async(
    bot_token: str,
    chat_id: str,
    text: str,
    reply_markup: dict | None = None,
    parse_mode: str | None = "Markdown",
) -> bool:
    payload: dict = {"chat_id": chat_id, "text": text[:4000]}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.post(f"{_API_BASE}/bot{bot_token}/sendMessage", json=payload)
            if r.status_code != 200 and parse_mode:
                # Retry without Markdown in case of unescaped characters in LLM replies
                payload.pop("parse_mode", None)
                r = await client.post(f"{_API_BASE}/bot{bot_token}/sendMessage", json=payload)
            return r.status_code == 200
    except Exception as exc:
        logger.debug("Telegram send async failed: %s", exc)
        return False


async def answer_callback_query_async(bot_token: str, callback_id: str, text: str = "") -> None:
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"{_API_BASE}/bot{bot_token}/answerCallbackQuery",
                json={"callback_query_id": callback_id, "text": text[:180]},
            )
    except Exception:
        pass


async def edit_message_text_async(
    bot_token: str,
    chat_id: str,
    message_id: int,
    text: str,
) -> None:
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"{_API_BASE}/bot{bot_token}/editMessageText",
                json={"chat_id": chat_id, "message_id": message_id, "text": text[:4000]},
            )
    except Exception:
        pass


async def set_telegram_webhook_async(bot_token: str, webhook_url: str) -> tuple[bool, str]:
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.post(
                f"{_API_BASE}/bot{bot_token}/setWebhook",
                json={"url": webhook_url, "allowed_updates": ["message", "callback_query"]},
            )
            data = r.json()
            return bool(data.get("ok")), str(data.get("description") or "")
    except Exception as exc:
        return False, str(exc)


def notify_new_job_sync(db, user_id: str, job) -> None:
    """Best-effort push of a newly queued job to the user's Telegram chat."""
    from sqlalchemy import select
    from app.models.profile import LLMSettings
    from app.services.crypto import decrypt_for_user

    try:
        row = db.execute(
            select(LLMSettings).where(LLMSettings.user_id == user_id)
        ).scalar_one_or_none()
        if not row or not row.encrypted_telegram_bot_token or not row.telegram_chat_id:
            return
        bot_token = decrypt_for_user(row.encrypted_telegram_bot_token, user_id)
        text, markup = format_job_card(job)
        send_telegram_message_sync(bot_token, row.telegram_chat_id, text, reply_markup=markup)
    except Exception as exc:
        logger.debug("notify_new_job_sync skipped: %s", exc)
