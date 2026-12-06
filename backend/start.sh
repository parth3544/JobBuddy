#!/bin/sh
set -e

export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
export LOW_MEMORY_MODE="${LOW_MEMORY_MODE:-true}"

# Fresh database: the Alembic history does not create the base tables (the
# initial revision assumes they exist), so build them with create_all and then
# STAMP head. Existing database: run the real migrations with UPGRADE head.
# The old `alembic stamp head || alembic upgrade head` always took the stamp
# branch, so new migrations were marked as applied without being run.
DB_STATE=""
for attempt in 1 2 3 4 5; do
    if DB_STATE=$(python -c '
import asyncio
from sqlalchemy import inspect
from app.database import engine, Base
import app.models

async def init():
    try:
        async with engine.begin() as conn:
            has_users = await conn.run_sync(lambda c: inspect(c).has_table("users"))
            if not has_users:
                await conn.run_sync(Base.metadata.create_all)
                return "fresh"
            return "existing"
    finally:
        await engine.dispose()

print(asyncio.run(init()))
'); then
        DB_STATE=$(printf '%s\n' "$DB_STATE" | tail -n 1)
        break
    fi
    echo "start.sh: DB init attempt $attempt failed, retrying in 3s..." >&2
    sleep 3
done

if [ -z "$DB_STATE" ]; then
    echo "start.sh: DB init failed after 5 attempts" >&2
    exit 1
fi

if [ "$DB_STATE" = "fresh" ]; then
    echo "start.sh: new database - tables created, stamping Alembic head"
    alembic stamp head
else
    echo "start.sh: existing database - applying Alembic migrations"
    for attempt in 1 2 3 4 5; do
        if alembic upgrade head; then
            break
        fi
        if [ "$attempt" -eq 5 ]; then
            echo "start.sh: alembic upgrade head failed after 5 attempts" >&2
            exit 1
        fi
        echo "start.sh: alembic attempt $attempt failed, retrying in 3s..." >&2
        sleep 3
    done
fi

# On single-container free-tier hosts (e.g. Render), run the Celery worker in
# the background so /jobs/trigger and /jobs/scan-posts execute.
#
# 512 MB note: a threaded worker kept every byte a scan allocated (Python does
# not return heap to the OS) and ran a scan and an auto-apply side by side, so
# the instance hit 512 MB and was killed (Render shows a 502 meanwhile).
# Prefork with ONE child runs one task at a time, and --max-memory-per-child
# replaces the child after any task that leaves it above ~200 MB.
if [ "${DISABLE_EMBEDDED_WORKER:-false}" != "true" ]; then
    celery -A app.worker.celery_app worker -Q "${EMBEDDED_WORKER_QUEUES:-discovery,enrichment,ai}" \
        --pool=prefork --concurrency=1 --prefetch-multiplier=1 \
        --max-memory-per-child="${WORKER_MAX_MEMORY_KB:-200000}" \
        --loglevel=info &
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
