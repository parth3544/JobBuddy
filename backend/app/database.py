import os
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Session

from app.config import settings

_connect_args = (
    {
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
    }
    if ":6543" in settings.database_url
    else {}
)

_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "8"))
_MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "12"))

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_size=_POOL_SIZE,
    max_overflow=_MAX_OVERFLOW,
    pool_timeout=15,
    pool_recycle=180,
    pool_use_lifo=True,
    pool_pre_ping=True,
    connect_args=_connect_args,
)

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


@event.listens_for(Session, "after_begin")
def _apply_rls_user_context(session: Session, transaction, connection) -> None:
    """Re-apply PostgreSQL RLS `app.current_user_id` at the start of every transaction."""
    uid = session.info.get("rls_user_id")
    if uid and connection.dialect.name == "postgresql":
        connection.execute(
            text("SELECT set_config('app.current_user_id', :uid, true)"),
            {"uid": str(uid)},
        )


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
