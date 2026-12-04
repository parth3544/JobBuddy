"""add_saved_resumes_and_resume_mode

Adds resume_mode to user_profiles and creates saved_resumes table so users can
store multiple role-specific resumes (e.g. 'Python Developer') and rank them
against each job description without rewriting the resume on every apply.

Revision ID: h8c9d0e1f2a3
Revises: g7b8c9d0e1f2
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "h8c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "g7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_profiles",
        sa.Column("resume_mode", sa.String(length=20), server_default="auto_select", nullable=False),
    )
    op.create_table(
        "saved_resumes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("profile_id", sa.UUID(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("target_role", sa.String(length=120), nullable=True),
        sa.Column("resume_text", sa.Text(), nullable=False),
        sa.Column("structured_data", sa.JSON(), nullable=True),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["profile_id"], ["user_profiles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_saved_resumes_profile_id", "saved_resumes", ["profile_id"])


def downgrade() -> None:
    op.drop_index("ix_saved_resumes_profile_id", table_name="saved_resumes")
    op.drop_table("saved_resumes")
    op.drop_column("user_profiles", "resume_mode")
