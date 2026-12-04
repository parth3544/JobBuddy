"""add_enrichment_fields

Adds ETL enrichment columns to queued_jobs:
  - skills          JSON      (extracted technology / skill keywords)
  - experience_years VARCHAR  ("2-5 years", "3+ years", "Fresher")
  - job_type        VARCHAR   ("full-time" | "part-time" | "contract" | "internship")
  - description     TEXT      (full job description, ≤8000 chars)
  - enrich_status   VARCHAR   ("pending" | "done" | "failed")
  - enriched_at     TIMESTAMP (when enrichment completed)

Also changes the initial status for newly staged jobs:
  pending_enrichment → queued (after ETL filter passes) | skipped (rejected)

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-06-07
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = 'c3d4e5f6a7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('queued_jobs', sa.Column('skills', sa.JSON(), nullable=True))
    op.add_column('queued_jobs', sa.Column('experience_years', sa.String(100), nullable=True))
    op.add_column('queued_jobs', sa.Column('job_type', sa.String(50), nullable=True))
    op.add_column('queued_jobs', sa.Column('description', sa.Text(), nullable=True))
    op.add_column('queued_jobs', sa.Column('enrich_status', sa.String(20), nullable=True))
    op.add_column('queued_jobs', sa.Column('enriched_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('queued_jobs', 'enriched_at')
    op.drop_column('queued_jobs', 'enrich_status')
    op.drop_column('queued_jobs', 'description')
    op.drop_column('queued_jobs', 'job_type')
    op.drop_column('queued_jobs', 'experience_years')
    op.drop_column('queued_jobs', 'skills')
