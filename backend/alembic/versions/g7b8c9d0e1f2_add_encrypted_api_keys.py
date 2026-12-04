"""add_encrypted_api_keys

Adds encrypted_api_keys JSON column to llm_settings so users can store
multiple API keys (e.g. multiple Gemini keys) for automatic rotation on
quota / rate-limit errors.

Revision ID: g7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-11-30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'g7b8c9d0e1f2'
down_revision: Union[str, Sequence[str], None] = 'f6a7b8c9d0e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('llm_settings', sa.Column('encrypted_api_keys', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('llm_settings', 'encrypted_api_keys')
