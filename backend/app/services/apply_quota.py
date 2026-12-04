"""
Daily apply quota and job-claim helpers, shared by the API and the Celery worker.

WHY ONE MODULE?
Four code paths claim jobs and spend the daily apply quota: the extension
`/done` route, the cloud auto-apply task, the single/bulk auto-apply routes and
the twice-daily scheduler. Each path had its own read-modify-write copy of the
quota check. Parallel cloud tasks all passed the "count < max" check before any
of them added to the count, so a bulk request of 25 jobs could spend 25 slots
on a 5/day limit.

WHY CORE STATEMENTS?
The helpers return plain SQLAlchemy statements. The async API (asyncpg) and the
sync worker (psycopg2) then run the same SQL, and neither path has its own copy.

RESERVE, THEN RELEASE
A cloud apply reserves a slot with ONE atomic `UPDATE ... WHERE count < max`
before it opens a browser. Postgres locks the user row for the UPDATE, so the
check and the increment are one step: N parallel tasks can never spend more
than `max_daily` slots. If the apply does not submit, the task releases the
slot again.

CLAIM TIMESTAMP
Every claim (status -> "applying") sets `processed_at = now`. The stale-claim
sweeper in `revalidate_queued_jobs_task` uses that timestamp. Without it, the
sweeper fell back to `queued_at`, and a job queued days ago was put back in the
queue while a task was still submitting it (risk of a double apply).
"""
from datetime import datetime, time
from typing import Any

from sqlalchemy import case, false, func, or_, update

from app.models.user import User

DEFAULT_MAX_DAILY = 5


def _day_start(now: datetime) -> datetime:
    return datetime.combine(now.date(), time.min)


def is_new_quota_day(last_reset: datetime | None, now: datetime | None = None) -> bool:
    """True when the stored counter belongs to an earlier UTC day (or was never set)."""
    now = now or datetime.utcnow()
    return last_reset is None or last_reset < _day_start(now)


def remaining_slots(
    daily_count: int | None,
    last_reset: datetime | None,
    max_daily: int | None,
    now: datetime | None = None,
) -> int:
    """Best-effort read of the slots left today. Use it to plan; reserve with `reserve_slot_stmt`."""
    limit = DEFAULT_MAX_DAILY if max_daily is None else max_daily
    if limit <= 0:
        return 0
    if is_new_quota_day(last_reset, now):
        return limit
    return max(0, limit - (daily_count or 0))


def reserve_slot_stmt(user_id: Any, max_daily: int | None, now: datetime | None = None):
    """
    Atomic "take one slot if one is free" UPDATE.

    Returns a statement with RETURNING. Exactly one row comes back when a slot
    was reserved; no row comes back when the quota for today is spent.
    On a new UTC day the counter restarts at 1.
    """
    now = now or datetime.utcnow()
    limit = DEFAULT_MAX_DAILY if max_daily is None else max_daily
    day_start = _day_start(now)
    count = func.coalesce(User.daily_apply_count, 0)
    new_day = or_(User.last_apply_reset.is_(None), User.last_apply_reset < day_start)

    stmt = update(User).where(User.id == user_id)
    if limit <= 0:
        stmt = stmt.where(false())
    else:
        stmt = stmt.where(or_(new_day, count < limit))
    return (
        stmt.values(
            # Postgres evaluates every SET expression against the OLD row, so
            # `new_day` means the same thing in both CASE expressions.
            daily_apply_count=case((new_day, 1), else_=count + 1),
            last_apply_reset=case((new_day, now), else_=User.last_apply_reset),
        )
        .returning(User.daily_apply_count)
        .execution_options(synchronize_session="fetch")
    )


def consume_slot_stmt(user_id: Any, now: datetime | None = None):
    """
    Atomic increment with no limit check.

    Use it to RECORD an apply that already happened (the extension `/done`
    callback). The user submitted the form; refusing to count it would hide it.
    """
    now = now or datetime.utcnow()
    count = func.coalesce(User.daily_apply_count, 0)
    new_day = or_(User.last_apply_reset.is_(None), User.last_apply_reset < _day_start(now))
    return (
        update(User)
        .where(User.id == user_id)
        .values(
            daily_apply_count=case((new_day, 1), else_=count + 1),
            last_apply_reset=case((new_day, now), else_=User.last_apply_reset),
        )
        .execution_options(synchronize_session="fetch")
    )


def release_slot_stmt(user_id: Any):
    """Give back a slot that `reserve_slot_stmt` took, when the apply did not submit."""
    return (
        update(User)
        .where(User.id == user_id)
        .values(daily_apply_count=func.greatest(func.coalesce(User.daily_apply_count, 0) - 1, 0))
        .execution_options(synchronize_session="fetch")
    )


def mark_claimed(job: Any, now: datetime | None = None, task_id: str | None = None) -> None:
    """Move a QueuedJob to 'applying' and stamp the claim time for the stale-claim sweeper."""
    job.status = "applying"
    job.processed_at = now or datetime.utcnow()
    job.error_message = None
    if task_id is not None:
        job.celery_task_id = task_id
