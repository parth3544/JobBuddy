"""add_career_page_packages

Adds career_page_packages JSON column to job_search_configs so users can
select predefined career-page packages while getting defaults out of the box.

Revision ID: j0e1f2a3b4c5
Revises: i9d0e1f2a3b4
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "j0e1f2a3b4c5"
down_revision: Union[str, Sequence[str], None] = "i9d0e1f2a3b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("job_search_configs", sa.Column("career_page_packages", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("job_search_configs", "career_page_packages")
