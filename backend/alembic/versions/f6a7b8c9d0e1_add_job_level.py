"""add_job_level

Adds job_level to queued_jobs — a normalized seniority label derived from
experience_years during enrichment (e.g. "junior", "mid", "senior").
Stored separately so the UI and filters can sort/group without re-parsing.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-06-07
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f6a7b8c9d0e1'
down_revision: Union[str, Sequence[str], None] = 'e5f6a7b8c9d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('queued_jobs', sa.Column('job_level', sa.String(30), nullable=True))


def downgrade() -> None:
    op.drop_column('queued_jobs', 'job_level')
