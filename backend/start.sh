#!/bin/sh
set -e

export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
export LOW_MEMORY_MODE="${LOW_MEMORY_MODE:-true}"

python -c '
import asyncio
from sqlalchemy import inspect
from app.database import engine, Base
import app.models

async def init():
    async with engine.begin() as conn:
        has_users = await conn.run_sync(lambda c: inspect(c).has_table("users"))
        if not has_users:
            await conn.run_sync(Base.metadata.create_all)

asyncio.run(init())
'

alembic stamp head || alembic upgrade head

# On single-container free-tier hosts (e.g. Render), run a lightweight threaded
# Celery worker in the background so /jobs/trigger and /jobs/scan-posts execute.
if [ "${DISABLE_EMBEDDED_WORKER:-false}" != "true" ]; then
    celery -A app.worker.celery_app worker -Q discovery,enrichment,ai --pool=threads --concurrency=2 --loglevel=info &
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
