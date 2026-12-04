"""add_acciojobs_token

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-06-04 00:00:00.000000

Adds encrypted_acciojobs_token to llm_settings.
Nullable — existing rows get NULL (no token configured).
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE llm_settings ADD COLUMN IF NOT EXISTS encrypted_acciojobs_token TEXT")


def downgrade() -> None:
    op.drop_column('llm_settings', 'encrypted_acciojobs_token')
