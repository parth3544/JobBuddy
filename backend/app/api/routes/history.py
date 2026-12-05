"""
Application history.

PERFORMANCE: `ai_answers` holds every answer sent (often 10-20 long answers per
application), so 100 applications came to ~1 MB. slim=true leaves it out; the UI
loads one application's answers with GET /history/{id} when the user opens it.
"""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from sqlalchemy.orm import defer

from app.database import get_db
from app.api.deps import get_current_user
from app.models.user import User
from app.models.application import Application

router = APIRouter()


def _slim(app: Application) -> dict:
    return {
        "id": str(app.id),
        "job_url": app.job_url,
        "job_title": app.job_title,
        "company_name": app.company_name,
        "platform": app.platform,
        "status": app.status,
        "avg_confidence": app.avg_confidence,
        "error_message": app.error_message,
        "applied_at": app.applied_at.isoformat() if app.applied_at else None,
        "created_at": app.created_at.isoformat() if app.created_at else None,
        "ai_answers": None,
    }


@router.get("")
@router.get("/")
async def get_history(
    limit: int = 20,
    offset: int = 0,
    slim: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.cache import user_cache_get, user_cache_set
    limit = max(1, min(limit, 500))
    uid = str(current_user.id)
    subkey = f"{limit}:{offset}:{slim}"
    if slim:
        cached = await user_cache_get(uid, "history", subkey)
        if cached is not None:
            return cached

    q = (
        select(Application)
        .where(Application.user_id == current_user.id)
        .order_by(desc(Application.created_at))
        .limit(limit)
        .offset(max(0, offset))
    )
    if slim:
        q = q.options(defer(Application.ai_answers))
    apps = (await db.execute(q)).scalars().all()
    if slim:
        out = [_slim(a) for a in apps]
        await user_cache_set(uid, "history", out, ttl_sec=60, subkey=subkey)
        return out
    return apps


@router.get("/{application_id}")
async def get_application(
    application_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """One application with the answers that were sent."""
    try:
        app_id = uuid.UUID(application_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid application ID")
    app = (
        await db.execute(
            select(Application).where(Application.id == app_id, Application.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    return app
