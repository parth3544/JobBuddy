"""add_queue_indexes

Indexes for the two hottest dashboard reads:
- queued_jobs by (user_id, status) ordered by priority_score, queued_at
  (GET /jobs/queue, /jobs/queue/page, /jobs/queue/stats, the scheduler)
- applications by (user_id, created_at) (GET /history)

Revision ID: l2a3b4c5d6e7
Revises: k1f2a3b4c5d6
Create Date: 2026-12-04
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "l2a3b4c5d6e7"
down_revision: Union[str, Sequence[str], None] = "k1f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_queued_jobs_user_status_priority",
        "queued_jobs",
        ["user_id", "status", sa.text("priority_score DESC"), sa.text("queued_at DESC")],
        if_not_exists=True,
    )
    op.create_index(
        "ix_applications_user_created",
        "applications",
        ["user_id", sa.text("created_at DESC")],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_applications_user_created", table_name="applications", if_exists=True)
    op.drop_index("ix_queued_jobs_user_status_priority", table_name="queued_jobs", if_exists=True)
