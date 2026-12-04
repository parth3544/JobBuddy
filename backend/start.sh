#!/bin/sh
set -e

export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
export LOW_MEMORY_MODE="${LOW_MEMORY_MODE:-true}"

# Fresh database: the Alembic history does not create the base tables (the
# initial revision assumes they exist), so build them with create_all and then
# STAMP head. Existing database: run the real migrations with UPGRADE head.
# The old `alembic stamp head || alembic upgrade head` always took the stamp
# branch, so new migrations were marked as applied without being run.
DB_STATE=$(python -c '
import asyncio
from sqlalchemy import inspect
from app.database import engine, Base
import app.models

async def init():
    async with engine.begin() as conn:
        has_users = await conn.run_sync(lambda c: inspect(c).has_table("users"))
        if not has_users:
            await conn.run_sync(Base.metadata.create_all)
            return "fresh"
        return "existing"

print(asyncio.run(init()))
' | tail -n 1)

if [ "$DB_STATE" = "fresh" ]; then
    echo "start.sh: new database - tables created, stamping Alembic head"
    alembic stamp head
else
    echo "start.sh: existing database - applying Alembic migrations"
    alembic upgrade head
fi

# On single-container free-tier hosts (e.g. Render), run a lightweight threaded
# Celery worker in the background so /jobs/trigger and /jobs/scan-posts execute.
if [ "${DISABLE_EMBEDDED_WORKER:-false}" != "true" ]; then
    celery -A app.worker.celery_app worker -Q discovery,enrichment,ai --pool=threads --concurrency=2 --loglevel=info &
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
