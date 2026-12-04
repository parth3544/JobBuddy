"""add_queued_job_posted_at

Adds queued_jobs.posted_at: when the employer published the job, read from the
ATS API (Greenhouse first_published, Lever createdAt, Ashby publishedAt,
SmartRecruiters releasedDate, Workday postedOn). Used to rank fresh jobs first.

Revision ID: m3a4b5c6d7e8
Revises: l2a3b4c5d6e7
Create Date: 2026-12-04
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "m3a4b5c6d7e8"
down_revision: Union[str, Sequence[str], None] = "l2a3b4c5d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("queued_jobs", sa.Column("posted_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("queued_jobs", "posted_at")
