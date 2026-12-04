"""add wellfound token

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-06-05
"""
from alembic import op
import sqlalchemy as sa

revision = 'c3d4e5f6a7b8'
down_revision = 'b2c3d4e5f6a7'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "ALTER TABLE llm_settings ADD COLUMN IF NOT EXISTS encrypted_wellfound_token TEXT"
    )


def downgrade():
    op.execute(
        "ALTER TABLE llm_settings DROP COLUMN IF EXISTS encrypted_wellfound_token"
    )
