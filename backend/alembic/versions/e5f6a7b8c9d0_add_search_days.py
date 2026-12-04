"""add_search_days

Adds search_days to job_search_configs so each user can control how far
back each scraper looks for new postings (default: 7 days).

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-06-07
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e5f6a7b8c9d0'
down_revision: Union[str, Sequence[str], None] = 'd4e5f6a7b8c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'job_search_configs',
        sa.Column('search_days', sa.Integer(), nullable=False, server_default='7'),
    )


def downgrade() -> None:
    op.drop_column('job_search_configs', 'search_days')
