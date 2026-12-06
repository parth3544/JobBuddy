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

# Child tables owned via profile_id -> user_profiles.id (no direct user_id column)
_PROFILE_OWNED_TABLES = (
    "saved_resumes",
    "qa_pairs",
)

_ALL_RLS_TABLES = _DIRECT_USER_TABLES + _PROFILE_OWNED_TABLES

_NO_USER_CONTEXT = "NULLIF(current_setting('app.current_user_id', true), '') IS NULL"
_CURRENT_USER_UUID = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"


def _policy_predicate(table: str) -> str:
    if table in _PROFILE_OWNED_TABLES:
        return (
            f"{_NO_USER_CONTEXT}\n"
            f"                OR EXISTS (\n"
            f"                    SELECT 1 FROM user_profiles\n"
            f"                    WHERE user_profiles.id = {table}.profile_id\n"
            f"                      AND user_profiles.user_id = {_CURRENT_USER_UUID}\n"
            f"                )"
        )
    return f"{_NO_USER_CONTEXT}\n                OR user_id = {_CURRENT_USER_UUID}"


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in _ALL_RLS_TABLES:
        predicate = _policy_predicate(table)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY {table}_user_isolation ON {table}
            USING (
                {predicate}
            )
            WITH CHECK (
                {predicate}
            );
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in _ALL_RLS_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_user_isolation ON {table};")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
