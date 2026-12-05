"""add_internal_job_pool

Adds shared pooled_jobs and search_cursors tables so multiple users share a
central job pool and search pagination advances across runs instead of repeating
the exact same page-1 scrapes.

Revision ID: n4b5c6d7e8f9
Revises: m3a4b5c6d7e8
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "n4b5c6d7e8f9"
down_revision: Union[str, Sequence[str], None] = "m3a4b5c6d7e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "pooled_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("canonical_url", sa.String(length=1000), nullable=False),
        sa.Column("job_url", sa.String(length=1000), nullable=False),
        sa.Column("job_fingerprint", sa.String(length=16), nullable=True),
        sa.Column("job_title", sa.Text(), nullable=True),
        sa.Column("company_name", sa.Text(), nullable=True),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("salary_text", sa.String(length=255), nullable=True),
        sa.Column("description_snippet", sa.Text(), nullable=True),
        sa.Column("easy_apply", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column("skills", sa.JSON(), nullable=True),
        sa.Column("experience_years", sa.String(length=100), nullable=True),
        sa.Column("job_level", sa.String(length=30), nullable=True),
        sa.Column("job_type", sa.String(length=50), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_enriched", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_closed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("enriched_at", sa.DateTime(), nullable=True),
        sa.Column("posted_at", sa.DateTime(), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("canonical_url", name="uq_pooled_jobs_canonical_url"),
    )
    op.create_index(
        "ix_pooled_jobs_source_last_seen",
        "pooled_jobs",
        ["source", sa.text("last_seen_at DESC")],
    )
    op.create_index("ix_pooled_jobs_fingerprint", "pooled_jobs", ["job_fingerprint"])

    op.create_table(
        "search_cursors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("signature", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("next_page", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_scraped_at", sa.DateTime(), nullable=True),
        sa.Column("last_new_jobs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_scraped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("signature", name="uq_search_cursors_signature"),
    )
    op.create_index("ix_search_cursors_source", "search_cursors", ["source"])


def downgrade() -> None:
    op.drop_index("ix_search_cursors_source", table_name="search_cursors")
    op.drop_table("search_cursors")
    op.drop_index("ix_pooled_jobs_fingerprint", table_name="pooled_jobs")
    op.drop_index("ix_pooled_jobs_source_last_seen", table_name="pooled_jobs")
    op.drop_table("pooled_jobs")
