"""enable_rls_user_tables

Enable and force PostgreSQL Row-Level Security (RLS) on all user-owned tables
so a database session scoped via `app.current_user_id` can only read or mutate
rows belonging to that user.

Revision ID: o5c6d7e8f9a0
Revises: n4b5c6d7e8f9
Create Date: 2026-12-06
"""
from typing import Sequence, Union

from alembic import op

revision: str = "o5c6d7e8f9a0"
down_revision: Union[str, Sequence[str], None] = "n4b5c6d7e8f9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DIRECT_USER_TABLES = (
    "user_profiles",
    "llm_settings",
    "job_search_configs",
    "queued_jobs",
    "applications",
)

_PROFILE_SCOPED_TABLES = (
    "saved_resumes",
    "qa_pairs",
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in _DIRECT_USER_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        op.execute(f"DROP POLICY IF EXISTS {table}_user_isolation ON {table};")
        op.execute(
            f"""
            CREATE POLICY {table}_user_isolation ON {table}
            USING (
                NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
            )
            WITH CHECK (
                NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
            );
            """
        )

    for table in _PROFILE_SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        op.execute(f"DROP POLICY IF EXISTS {table}_user_isolation ON {table};")
        op.execute(
            f"""
            CREATE POLICY {table}_user_isolation ON {table}
            USING (
                NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR EXISTS (
                    SELECT 1 FROM user_profiles p
                    WHERE p.id = {table}.profile_id
                      AND p.user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
                )
            )
            WITH CHECK (
                NULLIF(current_setting('app.current_user_id', true), '') IS NULL
                OR EXISTS (
                    SELECT 1 FROM user_profiles p
                    WHERE p.id = {table}.profile_id
                      AND p.user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
                )
            );
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in (*_DIRECT_USER_TABLES, *_PROFILE_SCOPED_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_user_isolation ON {table};")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
