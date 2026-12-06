#!/bin/sh
set -e

# Oracle VM worker entrypoint: full RAM/Playwright mode (never Render 512MB mode).
export LOW_MEMORY_MODE="${LOW_MEMORY_MODE:-false}"
unset RENDER || true

if [ "${ENABLE_BEAT:-false}" = "true" ]; then
    echo "start-oracle-worker.sh: starting Celery Beat scheduler"
    celery -A app.worker.celery_app beat --loglevel=info &
fi

echo "start-oracle-worker.sh: starting Celery worker queues=${WORKER_QUEUES:-discovery,enrichment,ai} concurrency=${WORKER_CONCURRENCY:-4}"
exec celery -A app.worker.celery_app worker \
    -Q "${WORKER_QUEUES:-discovery,enrichment,ai}" \
    --pool=prefork \
    --concurrency="${WORKER_CONCURRENCY:-4}" \
    --prefetch-multiplier=1 \
    --loglevel=info
