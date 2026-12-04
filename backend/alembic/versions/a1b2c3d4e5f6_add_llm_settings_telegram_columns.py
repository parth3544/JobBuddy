"""add_llm_settings_telegram_columns

Revision ID: a1b2c3d4e5f6
Revises: 2225c66590fc
Create Date: 2026-06-04 00:00:00.000000

Adds encrypted_telegram_bot_token and telegram_chat_id to llm_settings.
Both are nullable — existing rows get NULL, which is the correct default
(no Telegram configured).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = '2225c66590fc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # IF NOT EXISTS makes this idempotent — columns may already exist if they
    # were added manually before this migration was written.
    op.execute("ALTER TABLE llm_settings ADD COLUMN IF NOT EXISTS encrypted_telegram_bot_token TEXT")
    op.execute("ALTER TABLE llm_settings ADD COLUMN IF NOT EXISTS telegram_chat_id VARCHAR(100)")


def downgrade() -> None:
    op.drop_column('llm_settings', 'telegram_chat_id')
    op.drop_column('llm_settings', 'encrypted_telegram_bot_token')
