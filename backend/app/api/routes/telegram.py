"""
Telegram Webhook & Bot Interaction Routes.

Endpoints:
  POST /telegram/webhook/{secret}    — receives updates (messages, inline button taps) from Telegram
  POST /telegram/register-webhook    — registers this server's HTTPS webhook URL with Telegram
"""
from __future__ import annotations

import hmac
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.chat_agent import chat_with_profile
from app.api.deps import get_current_user
from app.config import settings
from app.database import get_db
from app.models.job_search import JobSearchConfig, QueuedJob
from app.models.profile import LLMSettings, QAPair, UserProfile
from app.models.user import User
from app.services.apply_quota import DEFAULT_MAX_DAILY, mark_claimed, remaining_slots
from app.services.crypto import decrypt
from app.services.search_flags import mark_search_active
from app.services.telegram_bot import (
    answer_callback_query_async,
    edit_message_text_async,
    format_job_card,
    resolve_public_base_url,
    send_telegram_message_async,
    set_telegram_webhook_async,
    telegram_webhook_secret,
)

router = APIRouter()


async def _find_user_by_secret(secret: str, db: AsyncSession) -> LLMSettings | None:
    rows = (
        await db.execute(
            select(LLMSettings).where(LLMSettings.encrypted_telegram_bot_token.isnot(None))
        )
    ).scalars().all()
    for row in rows:
        expected = telegram_webhook_secret(str(row.user_id))
        if hmac.compare_digest(expected, secret):
            return row
    return None


def _send_task(name: str, *args: str) -> None:
    from app.worker.celery_app import celery_app
    celery_app.send_task(f"app.worker.tasks.{name}", args=list(args))


@router.post("/register-webhook")
async def register_telegram_webhook(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Register the HTTPS webhook URL for the current user's Telegram bot."""
    row = (
        await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    ).scalar_one_or_none()
    if not row or not row.encrypted_telegram_bot_token:
        raise HTTPException(status_code=400, detail="Save your Telegram bot token in Settings first.")

    base_url = resolve_public_base_url(str(request.base_url))
    if not base_url:
        raise HTTPException(
            status_code=400,
            detail="Public HTTPS URL required for Telegram webhooks (set PUBLIC_BASE_URL or deploy on Render).",
        )

    bot_token = decrypt(row.encrypted_telegram_bot_token)
    webhook_url = f"{base_url}/telegram/webhook/{telegram_webhook_secret(str(current_user.id))}"
    ok, desc_msg = await set_telegram_webhook_async(bot_token, webhook_url)
    if not ok:
        raise HTTPException(status_code=400, detail=f"Telegram setWebhook failed: {desc_msg}")
    return {"ok": True, "webhook_url": webhook_url, "description": desc_msg}


@router.post("/webhook/{secret}")
async def telegram_webhook(
    secret: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Handle incoming Telegram messages and inline button callbacks."""
    llm_row = await _find_user_by_secret(secret, db)
    if not llm_row or not llm_row.encrypted_telegram_bot_token or not llm_row.telegram_chat_id:
        return {"ok": True}

    try:
        update = await request.json()
    except Exception:
        return {"ok": True}

    bot_token = decrypt(llm_row.encrypted_telegram_bot_token)
    expected_chat = str(llm_row.telegram_chat_id).strip()
    user_id = llm_row.user_id

    # ── 1. Inline button callbacks (apply:<id>, skip:<id>) ────────────────────
    cb = update.get("callback_query")
    if cb:
        cb_id = str(cb.get("id") or "")
        cb_msg = cb.get("message") or {}
        chat_id = str((cb_msg.get("chat") or {}).get("id") or "")
        msg_id = cb_msg.get("message_id")
        data = str(cb.get("data") or "")

        if chat_id != expected_chat:
            await answer_callback_query_async(bot_token, cb_id, "Unauthorized chat.")
            return {"ok": True}

        if ":" in data:
            action, raw_job_id = data.split(":", 1)
            try:
                job_uuid = uuid.UUID(raw_job_id)
            except ValueError:
                await answer_callback_query_async(bot_token, cb_id, "Invalid job ID.")
                return {"ok": True}

            job = (
                await db.execute(
                    select(QueuedJob).where(QueuedJob.id == job_uuid, QueuedJob.user_id == user_id)
                )
            ).scalar_one_or_none()
            if not job:
                await answer_callback_query_async(bot_token, cb_id, "Job not found.")
                return {"ok": True}

            title = job.job_title or "Role"
            company = job.company_name or "Company"

            if action == "skip":
                job.status = "skipped"
                await db.commit()
                await answer_callback_query_async(bot_token, cb_id, "Skipped")
                if msg_id:
                    await edit_message_text_async(bot_token, chat_id, msg_id, f"⏭️ Skipped: {title} @ {company}")
                return {"ok": True}

            if action == "apply":
                stale = (
                    job.status == "applying"
                    and job.processed_at is not None
                    and (datetime.utcnow() - job.processed_at).total_seconds() > 300
                )
                if job.status not in ("queued", "paused", "failed") and not stale:
                    await answer_callback_query_async(bot_token, cb_id, f"Already '{job.status}'")
                    return {"ok": True}

                user = await db.get(User, user_id)
                cfg = (
                    await db.execute(select(JobSearchConfig).where(JobSearchConfig.user_id == user_id))
                ).scalar_one_or_none()
                max_daily = cfg.max_daily_applies if cfg else DEFAULT_MAX_DAILY
                if user and remaining_slots(user.daily_apply_count, user.last_apply_reset, max_daily) <= 0:
                    await answer_callback_query_async(bot_token, cb_id, "Daily apply limit reached.")
                    return {"ok": True}

                mark_claimed(job)
                await db.commit()
                _send_task("cloud_auto_apply_task", str(job.id), str(user_id))
                await answer_callback_query_async(bot_token, cb_id, "Auto-Apply started!")
                if msg_id:
                    await edit_message_text_async(
                        bot_token,
                        chat_id,
                        msg_id,
                        f"🚀 Auto-Apply started: {title} @ {company}\nCheck /status for progress.",
                    )
                return {"ok": True}

        await answer_callback_query_async(bot_token, cb_id)
        return {"ok": True}

    # ── 2. Text messages & commands ───────────────────────────────────────────
    msg = update.get("message") or {}
    chat_id = str((msg.get("chat") or {}).get("id") or "")
    text = (msg.get("text") or "").strip()
    if not text or chat_id != expected_chat:
        return {"ok": True}

    low = text.lower()
    if low in ("/start", "/help"):
        await send_telegram_message_async(
            bot_token,
            chat_id,
            "👋 *JobBuddy Telegram Copilot*\n\n"
            "• `/jobs` — Show latest queued jobs with Auto-Apply buttons\n"
            "• `/search` — Trigger a fresh job search now\n"
            "• `/status` — View queue & daily apply counts\n"
            "• Or just send any message to chat with your JobBuddy AI assistant!",
        )
        return {"ok": True}

    if low == "/status":
        rows = (
            await db.execute(
                select(QueuedJob.status, func.count(QueuedJob.id))
                .where(QueuedJob.user_id == user_id)
                .group_by(QueuedJob.status)
            )
        ).all()
        counts = {s: c for s, c in rows}
        await send_telegram_message_async(
            bot_token,
            chat_id,
            "📊 *JobBuddy Status*\n"
            f"• Queued: *{counts.get('queued', 0)}*\n"
            f"• Applying: *{counts.get('applying', 0)}*\n"
            f"• Needs Answer: *{counts.get('paused', 0)}*\n"
            f"• Applied: *{counts.get('done', 0)}*",
            parse_mode="Markdown",
        )
        return {"ok": True}

    if low == "/search":
        cfg = (
            await db.execute(select(JobSearchConfig).where(JobSearchConfig.user_id == user_id))
        ).scalar_one_or_none()
        if not cfg or not cfg.keywords:
            await send_telegram_message_async(
                bot_token, chat_id, "Add search keywords in Settings first before running /search.", parse_mode=None
            )
            return {"ok": True}
        mark_search_active(str(user_id))
        _send_task("search_all_platforms_task", str(user_id))
        await send_telegram_message_async(
            bot_token, chat_id, "🔍 Job search started! New matching jobs will arrive here automatically.", parse_mode=None
        )
        return {"ok": True}

    if low in ("/jobs", "latest jobs", "jobs"):
        jobs = (
            await db.execute(
                select(QueuedJob)
                .where(QueuedJob.user_id == user_id, QueuedJob.status == "queued")
                .order_by(desc(QueuedJob.priority_score), desc(QueuedJob.queued_at))
                .limit(5)
            )
        ).scalars().all()
        if not jobs:
            await send_telegram_message_async(
                bot_token, chat_id, "No queued jobs right now. Send /search to scan for new roles.", parse_mode=None
            )
            return {"ok": True}
        for job in jobs:
            card_text, markup = format_job_card(job)
            await send_telegram_message_async(bot_token, chat_id, card_text, reply_markup=markup)
        return {"ok": True}

    # ── 3. Free-form AI Chat ──────────────────────────────────────────────────
    provider = llm_row.provider if llm_row.provider in ("gemini", "openai", "anthropic") else ""
    api_key = decrypt(llm_row.encrypted_api_key) if llm_row.encrypted_api_key else ""
    if not api_key:
        server_keys = settings.get_gemini_api_keys()
        if server_keys:
            provider = "gemini"
            api_key = server_keys[0]

    if not provider or not api_key:
        await send_telegram_message_async(
            bot_token,
            chat_id,
            "Configure an LLM API key in Settings to use AI chat here. Commands /jobs, /search, and /status still work!",
            parse_mode=None,
        )
        return {"ok": True}

    profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == user_id))
    ).scalar_one_or_none()
    qa_pairs = (
        (
            await db.execute(
                select(QAPair).where(QAPair.profile_id == profile.id, QAPair.needs_review == False)  # noqa: E712
            )
        ).scalars().all()
        if profile
        else []
    )

    try:
        result = await chat_with_profile(
            message=text,
            user_id=str(user_id),
            provider=provider,
            api_key=api_key,
            model_name=llm_row.model_name,
            profile=profile,
            qa_pairs=qa_pairs,
        )
        reply = result.get("reply") or "Done."
    except Exception:
        reply = "Sorry, I hit an LLM error answering that. Please try again in a moment."

    await send_telegram_message_async(bot_token, chat_id, reply, parse_mode=None)
    return {"ok": True}
