"""add_autopilot_guardrails

Adds the smart-autopilot guardrail settings to job_search_configs:
minimum match score, whether AI-generated answers may be sent without
approval, and the per-company cooldown in days.

Revision ID: k1f2a3b4c5d6
Revises: j0e1f2a3b4c5
Create Date: 2026-12-04
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "k1f2a3b4c5d6"
down_revision: Union[str, Sequence[str], None] = "j0e1f2a3b4c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "job_search_configs",
        sa.Column("autopilot_min_match_score", sa.Integer(), nullable=False, server_default="4"),
    )
    op.add_column(
        "job_search_configs",
        sa.Column("autopilot_allow_ai_answers", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "job_search_configs",
        sa.Column("autopilot_company_cooldown_days", sa.Integer(), nullable=False, server_default="30"),
    )


def downgrade() -> None:
    op.drop_column("job_search_configs", "autopilot_company_cooldown_days")
    op.drop_column("job_search_configs", "autopilot_allow_ai_answers")
    op.drop_column("job_search_configs", "autopilot_min_match_score")
