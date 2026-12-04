"""add_gmail_oauth_fields

Adds encrypted_gmail_token and gmail_email to llm_settings so users can connect
their Gmail account (gmail.compose scope only) to save HR email drafts.

Revision ID: i9d0e1f2a3b4
Revises: h8c9d0e1f2a3
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "i9d0e1f2a3b4"
down_revision: Union[str, Sequence[str], None] = "h8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("encrypted_gmail_token", sa.Text(), nullable=True))
    op.add_column("llm_settings", sa.Column("gmail_email", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("llm_settings", "gmail_email")
    op.drop_column("llm_settings", "encrypted_gmail_token")
